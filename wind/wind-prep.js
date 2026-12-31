function tripAudit(p){
 const days=p.days||[],nights=Math.max(0,days.length-1),all=days.flatMap(d=>d.items||[]);
 const lodging=days.slice(0,nights).map((d,i)=>({day:i,items:(d.items||[]).filter(x=>['hotel','accommodation'].includes(x.type))}));
 const dining=days.map((d,i)=>({day:i,items:(d.items||[]).filter(x=>['food','meal','restaurant'].includes(x.type))}));
 const longHaul=all.filter(x=>x.long_haul||x.type==='transport'&&/^(去程|返程|回程)：/.test(x.name||''));
 const transit=all.filter(x=>x.type==='transport'&&!longHaul.includes(x));
 const booking=days.flatMap((d,di)=>(d.items||[]).map((x,i)=>({x,di,i})).filter(v=>(v.x.needs_booking||['hotel','accommodation'].includes(v.x.type))&&!v.x.reserved));
 const unknown=days.flatMap((d,di)=>[...(d.items||[]),...(d.extra||[])].map((x,i)=>({x,di,i})).filter(v=>price(v.x)[1]===null));
 const unresolved=[];
 for(const entry of lodging)if(!entry.items.length)unresolved.push('第 '+(entry.day+1)+' 晚缺少具体住宿');
 for(const entry of dining)if(!entry.items.length)unresolved.push('第 '+(entry.day+1)+' 天缺少具体餐厅');
 if(p.origin&&p.origin!==p.city){
  if(!longHaul.some(x=>x.long_haul==='outbound'||/^去程：/.test(x.name||'')))unresolved.push('去程交通尚未列明');
  if(!longHaul.some(x=>x.long_haul==='inbound'||/^(返程|回程)：/.test(x.name||'')))unresolved.push('返程交通尚未列明');
 }
 for(const leg of longHaul)if(!leg.start)unresolved.push(leg.name+' · 需确认当天班次和接驳时间');
 for(const item of booking)unresolved.push('预约「'+item.x.name+'」');
 if(unknown.length)unresolved.push(unknown.length+' 项费用还没有可核实金额');
 for(const issue of p.issues||[])if(issue&&!unresolved.includes(issue))unresolved.push(issue);
 return {days,nights,lodging,dining,longHaul,transit,booking,unknown,unresolved};
}
function prepJump(di,i){
 day=di;active=i;stop(i)
}
function prepLine(x,di,i){
 const [state,value]=price(x);
 const amount=plan.demo&&['food','meal','restaurant'].includes(x.type)?'用餐区域示意 · 未选店':value===null?'费用待核实':value===0?'免费':money(value)+' · '+state;
 const link=x.price_url||x.venue_url||x.menu_url||x.website||x.menu;
 return '<div class="prep-row"><div class="prep-row-main">'+b('jump:'+di+','+i,'<b>'+safe(x.name)+'</b><small>'+safe(x.start||'时间待定')+' · '+safe(amount)+'</small>'+(x.price_source?'<small>'+safe(x.price_source)+'</small>':''),'prep-place')+'</div><div class="prep-row-links">'+external(link,'查看来源')+(x.price_url&&x.venue_url?external(x.venue_url,x.long_haul?'班次与订票':'查看官网'):'')+' '+(['food','meal','restaurant','hotel','accommodation','attraction'].includes(x.type)?b('mapAt:'+di+','+i,'地图 ↗','prep-link'):'')+'</div></div>'
}
function prep(){
 if(!plan)return home();
 const a=tripAudit(plan),t=total(plan),summary=budgetSummary(plan,t);
 const included=a.lodging.filter(x=>x.items.length).length;
 const eaten=a.dining.filter(x=>x.items.length).length;
 const sample=plan.demo?'<div class="hint">这份是城市样册，地点与时间为设计示意，费用均未核价。</div>':(['needs_adjustment','max_iterations'].includes(plan.status)||plan.issues?.length)?'<div class="hint">规划器提示有待调整的条件。请先看页面下方的提醒，再决定是否按这份行程出发。</div>':'';
 const hotelRows=a.nights?a.lodging.map(v=>'<div class="prep-group"><h3>第 '+(v.day+1)+' 晚 · '+safe(short(a.days[v.day].date))+'</h3>'+(v.items.length?v.items.map(x=>prepLine(x,v.day,a.days[v.day].items.indexOf(x))).join(''):'<p class="prep-gap">未选到具体酒店，住宿不计入预算。</p>')+'</div>').join(''):'<p class="prep-gap">当天往返，没有过夜住宿。</p>';
 const mealRows=a.dining.map(v=>'<div class="prep-group"><h3>第 '+(v.day+1)+' 天 · '+safe(short(a.days[v.day].date))+'</h3>'+(v.items.length?v.items.map(x=>prepLine(x,v.day,a.days[v.day].items.indexOf(x))).join(''):'<p class="prep-gap">尚未选到具体餐厅。</p>')+'</div>').join('');
 const rideRows=a.days.map((d,di)=>(d.items||[]).map((x,i)=>({x,di,i})).filter(v=>v.x.type==='transport').map(v=>prepLine(v.x,v.di,v.i)).join('')).join('');
 const bookingRows=a.booking.map(v=>prepLine(v.x,v.di,v.i)).join('')||'<p class="prep-gap">行程中没有标记必须预约的地点。出发前仍建议查看场馆公告。</p>';
 const pendingRows=a.unknown.slice(0,12).map(v=>'<li>'+b((v.i<a.days[v.di].items.length?'jump:':'amount:')+v.di+','+v.i,safe(v.x.name)+' · 第 '+(v.di+1)+' 天','prep-link')+'</li>').join('')+(a.unknown.length>12?'<li>另有 '+(a.unknown.length-12)+' 项，请打开费用明细查看。</li>':'');
 const tasks=[...a.unresolved.filter(s=>!s.includes('费用还没有')),a.unknown.length?'核实 '+a.unknown.length+' 项费用':'',...(!plan.demo?['核对营业时间与交通班次']:[])].filter(Boolean);
 view('prep','<div class="screen">'+nav('')+'<main class="wrap prep"><div class="between prep-head"><div><div class="kicker">BEFORE YOU GO &nbsp; / &nbsp; 行前总览</div><h1>'+safe(plan.city)+'，准备好了吗？</h1><p class="muted">'+safe(plan.days.length)+' 天 · '+safe(plan.people)+' 人 · '+safe(short(plan.start))+' 出发</p></div>'+b('trip','返回每天行程 →','plain')+'</div>'+sample+
 '<div class="prep-stats"><div><strong>'+included+' / '+a.nights+'</strong><span>晚住宿已列出</span></div><div><strong>'+eaten+' / '+a.days.length+'</strong><span>'+(plan.demo?'天用餐区域示意':'天餐食已列出')+'</span></div><div><strong>'+a.unknown.length+'</strong><span>项费用待核实</span></div></div>'+
 '<div class="prep-grid"><section class="prep-section"><div class="between"><h2>住在哪里</h2>'+b('hotel','只看住宿','prep-link')+'</div>'+hotelRows+'</section>'+
 '<section class="prep-section"><div class="between"><h2>吃什么</h2>'+b('food','只看餐食','prep-link')+'</div>'+mealRows+'</section>'+
 '<section class="prep-section"><h2>怎么走</h2>'+(!rideRows?'<p class="prep-gap">行程没有单列交通条目。步行路线或车费请在每天行程中核实。</p>':rideRows)+'</section>'+
 '<section class="prep-section"><h2>预约与费用</h2><h3>需要预约</h3>'+bookingRows+'<h3>预算</h3><p class="red"><b>'+safe(summary.description)+'</b></p><p>'+safe(summary.amount)+'</p><p>来源价格与手动填写 '+money(t.known)+' · 估算 '+money(t.estimate)+' · '+a.unknown.length+' 项未核价</p>'+(a.unknown.length?'<ul class="prep-list">'+pendingRows+'</ul>':'')+b('cost','打开费用明细 →','prep-link')+'</section></div>'+
 '<section class="prep-section prep-tasks"><div class="between"><h2>出发前还要确认</h2>'+b('copyPrep','复制待办','prep-link')+'</div>'+(tasks.length?tasks.map(s=>'<label class="check"><input type="checkbox" data-prep-task="'+safe(s)+'" '+(plan.checked?.[s]?'checked':'')+'>'+safe(s)+'</label>').join(''):'<p class="prep-gap">目前没有待办项。出发前仍请核对营业、预约和班次。</p>')+b('export','导出随身行程','cta')+'</section></main></div>');
 document.querySelectorAll('[data-prep-task]').forEach(input=>input.onchange=()=>{plan.checked ||= {};plan.checked[input.dataset.prepTask]=input.checked;if(saved.some(x=>x.id===plan.id))save(false)});
}
function food(){
 if(!plan)return;
 const rows=plan.days.map((d,di)=>'<h3>第 '+(di+1)+' 天</h3>'+(d.items||[]).map((x,i)=>['food','meal','restaurant'].includes(x.type)?prepLine(x,di,i):'').join('')).join('');
 modal('吃什么','<p>已安排的餐厅会按天列在这里。点店名可查看位置、菜单和费用来源。</p>'+rows+b('prep','查看行前总览','cta wide'))
}
async function copyPrep(){
 const a=tripAudit(plan);
 const lines=[plan.city+' · '+plan.days.length+' 天 · 行前待办',...a.unresolved,'请核对营业时间、预约与交通班次'].filter(Boolean);
 try{await navigator.clipboard.writeText(lines.join('\n'));say('待办已复制')}
 catch{modal('行前待办','<pre class="result-text">'+safe(lines.join('\n'))+'</pre>')}
}



