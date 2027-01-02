function tripAudit(p){
 const days=p.days||[],nights=Math.max(0,days.length-1),all=days.flatMap(d=>d.items||[]);
 const lodging=days.slice(0,nights).map((d,i)=>({day:i,items:(d.items||[]).filter(x=>['hotel','accommodation'].includes(x.type))}));
 const dining=days.map((d,i)=>({day:i,items:(d.items||[]).filter(x=>['food','meal','restaurant'].includes(x.type)||!!x.self_arranged_meal)}));
 const longHaul=all.filter(x=>x.long_haul||x.type==='transport'&&/^(去程|返程|回程)：/.test(x.name||''));
 const transit=all.filter(x=>x.type==='transport'&&!longHaul.includes(x));
 const booking=days.flatMap((d,di)=>(d.items||[]).map((x,i)=>({x,di,i})).filter(v=>(v.x.needs_booking||['hotel','accommodation'].includes(v.x.type))&&!v.x.reserved));
 const unknown=days.flatMap((d,di)=>[...(d.items||[]),...(d.extra||[])].map((x,i)=>({x,di,i})).filter(v=>price(v.x)[1]===null));
 const unresolved=[];
 for(const entry of lodging)if(!entry.items.length)unresolved.push('第 '+(entry.day+1)+' 晚缺少具体住宿');
 for(const entry of dining)if(!entry.items.length)unresolved.push('第 '+(entry.day+1)+' 天缺少用餐安排');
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
 const amount=plan.demo&&['food','meal','restaurant'].includes(x.type)?'用餐区域示意 · 未选店':value===null?'费用待核实':value===0?state:money(value)+' · '+state;
 const link=x.price_url||x.venue_url||x.menu_url||x.website||x.menu;
 return '<div class="prep-row"><div class="prep-row-main">'+b('jump:'+di+','+i,'<b>'+safe(x.name)+'</b><small>'+safe(x.start||'时间待定')+' · '+safe(amount)+'</small>'+(x.price_source?'<small>'+safe(x.price_source)+'</small>':'')+(x.hotel_quality?.state!=='unavailable'&&x.hotel_quality?.note?'<small>'+safe(x.hotel_quality.note)+'</small>':''),'prep-place')+'</div><div class="prep-row-links">'+external(link,'查看来源')+(x.hotel_quality?.url&&x.hotel_quality.url!==link?external(x.hotel_quality.url,'住宿公开资料'):'')+(x.price_url&&x.venue_url?external(x.venue_url,x.long_haul?'班次与订票':'查看官网'):'')+' '+(['food','meal','restaurant','hotel','accommodation','attraction'].includes(x.type)?b('mapAt:'+di+','+i,'地图 ↗','prep-link'):'')+'</div></div>'
}
const prepStages=['尽早办理','出发前两天','出发当天'];
function prepPayload(p){
 const fields='name start end type cost cost_basis price_pending price_source price_url schedule_url booking_url booking_note opening_url venue_url menu_url website address note open_time needs_booking booking_required long_haul long_haul_mode transport query_city roadtrip_rental lat lng self_arranged_meal'.split(' ');
 const row=x=>Object.fromEntries(fields.filter(k=>x[k]!=null).map(k=>[k,x[k]]));
 return {context:p.prep_context||{},city:p.city,origin:p.origin,start:p.start,people:p.people,budget:p.budget,
  long_haul_mode:p.long_haul_mode,localEdited:!!p.localEdited,status:p.status,issues:p.issues||[],checked:p.prepChecked||{},
  days:p.days.map(d=>({date:d.date,items:[...(d.items||[]),...(d.extra||[])].map(row)}))};
}
function prepTaskText(p){
 const q=p.preparation;
 if(!q)return ['行前准备：请返回本机规划版生成实际办理清单。'];
 return [q.private_hidden?'办理事项 '+q.total+' 项 · 未附私人状态':'已自行确认 '+q.done+' / '+q.total+' 项（非订单确认）',
  '建议办理日并非官方开售或截止时间。',
  ...(q.blockers||[]).map(x=>'先处理：'+x),
  ...prepStages.flatMap(stage=>[stage,...q.tasks.filter(t=>t.stage===stage).flatMap(t=>[
   (q.private_hidden?'':t.done?'[已自行确认] ':'[ ] ')+t.title+' · '+t.when,
   '建议办理日 '+t.due_label+' · '+t.detail,
   ...t.links.map(link=>link.label+'：'+link.url)])])];
}
function prepTaskPrintLines(p){
 const q=p.preparation;
 if(!q)return ['样册仅供体验，不含真实订单或办理安排。'];
 return [q.private_hidden?'行前清单 · '+q.total+' 项办理事项，未附私人状态。':'行前清单 · 已自行确认 '+q.done+' / '+q.total+' 项。建议办理日不是官方截止时间。',
  ...q.blockers.map(x=>'先处理：'+x),
  ...q.tasks.map(t=>t.stage+' · '+(t.due||'日期确定后')+' · '+t.title+' · '+t.when+(t.booking_window?' · '+t.booking_window.detail:'')+(q.private_hidden?'':t.done?' · 已自行确认':' · 未标记'))];
}
function prepTaskRow(t,n=0){
 const links=t.links.map(link=>external(link.url,safe(link.label))).filter(Boolean).join(' · ');
 const assignment=n?'<label class="prep-assignment">办理负责人 <select data-prep-member="'+safe(t.id)+'">'+[0,-1,...Array.from({length:n},(_,i)=>i+1)].map(v=>'<option value="'+v+'" '+(v===t.assignee?'selected':'')+'>'+safe(v===0?'未分配':v===-1?'共同办理':'同行者 '+v)+'</option>').join('')+'</select></label>':'';
 return '<article class="prep-task-row"><div class="kicker">建议办理日 · '+safe(t.due_label)+'</div><h3>'+safe(t.title)+'</h3><p class="prep-task-when">'+safe(t.when)+'</p><p>'+safe(t.detail)+'</p>'+(links?'<div class="prep-task-links">'+links+'</div>':'')+assignment+
 '<label class="check"><input type="checkbox" data-prep-task-id="'+safe(t.id)+'" '+(t.done?'checked':'')+'>'+safe(t.action)+'</label></article>';
}
function nextPrepText(q){
 const pending=q.tasks.find(t=>!t.done);
 return q.blockers?.length?'先完成下面的规划问题，再按清单办理。':pending?'下一件事 · '+pending.title+'（建议 '+pending.due_label+'）':q.total?'已自行确认全部事项；实际行程仍以订单和公告为准。':'尚无具体办理事项。';
}
function assignmentSummary(q){return (q.assignment_summary||[]).map(v=>safe(v.label)+' '+safe(v.count)+' 项').join(' · ')}
const rightsOptions={student:'学生票资格',family:'儿童与随行票',senior:'长者票及服务'};
const rightsNotice='仅列本行程匹配的官方规则；不用填写姓名、年龄、证件或学校。不判断本人资格、不减预算、不代订；实际资格、日期、库存和席别以官方结果为准。';
const rightsUnknown='本行程尚无足够匹配的官方权益依据；请按实际场馆或承运方入口确认，不推断优惠。';
function rightsMarkup(q){
 if(q.demo)return '';
 return '<details id="prepRights" class="prep-stage"><summary>同行权益 · 学生、儿童、长者</summary><p class="small">'+safe(rightsNotice)+'</p>'+
 '<fieldset style="display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;border:0;padding:0;margin:8px 0"><legend class="small">选择本次要核对的主题</legend>'+
 Object.entries(rightsOptions).map(([key,label])=>'<label class="check"><input type="checkbox" value="'+key+'" data-rights-topic>'+safe(label)+'</label>').join('')+
 '</fieldset><div id="prepRightsResult" aria-live="polite"></div><button id="prepRightsDownload" class="plain" disabled>下载本次权益核对清单</button></details>';
}
function rightsUpdate(q){
 const topics=Array.from(document.querySelectorAll('[data-rights-topic]:checked')).map(x=>x.value).filter(x=>Object.hasOwn(rightsOptions,x));
 const pane=$('#prepRightsResult'),download=$('#prepRightsDownload');if(!pane||!download)return;
 const sections=topics.map(topic=>{const rows=(q.rights||[]).filter(x=>x.topic===topic);return {topic,rows}});
 pane.innerHTML=sections.map(({topic,rows})=>'<h3>'+safe(rightsOptions[topic])+'</h3>'+(rows.length?rows.map(r=>'<article class="prep-task-row"><h3>'+safe(r.title)+'</h3><p class="small">适用行程：'+safe(r.visits.join(' / '))+'</p><p>'+safe(r.action)+'</p>'+external(r.source,'官方规则 · '+safe(r.checked_at)+'查阅')+'</article>').join(''):'<p class="small">'+safe(rightsUnknown)+'</p>')).join('');
 download.disabled=!topics.length;
 download.onclick=()=>{
  if(!topics.length)return;
  const lines=['随风 · 本次同行权益核对',rightsNotice,'分享前请检查以下自行选择的主题。'];
  for(const {topic,rows} of sections){lines.push('',rightsOptions[topic]);if(!rows.length)lines.push(rightsUnknown);for(const r of rows)lines.push(r.title,'适用行程：'+r.visits.join(' / '),r.action,'官方来源（'+r.checked_at+'查阅）：'+r.source)}
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/plain;charset=utf-8'}));a.download='随风-同行权益核对.txt';document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000);
 };
}
function reminderMarkup(q){
 if(!q.tasks.some(t=>t.booking_window&&!t.done)||q.demo||!live||!plan?.source_ref||plan.localEdited)return '';
 return '<div class="prep-task-row"><h3>把预约参考窗口加入自己的日历</h3><p class="small">仅导出尚未确认、参考时刻未过的事项；明确北京时间且尚余15分钟的窗口设一次提前提醒；铁路起售时刻未取得时，仅设北京时间参考日期的全天待办，不代表0点起售。不是已预约或余票保证，不自动导入。请勿重复导入；修订后先删除旧提醒。</p><button id="prepReminderDownload" class="plain">下载预约参考提醒（.ics）</button><p id="prepReminderStatus" class="small" aria-live="polite"></p></div>';
}
async function downloadPrepReminders(){
 const current=plan,bt=$('#prepReminderDownload'),status=$('#prepReminderStatus'),ref=current?.source_ref;
 if(!bt||!status||!ref||current.localEdited)return;
 bt.disabled=true;status.textContent='正在检查有效参考窗口及本机自确认状态…';
 try{
  const url='/api/preparation_calendar?reference='+encodeURIComponent(ref.id)+'&fingerprint='+encodeURIComponent(ref.fingerprint);
  const response=await fetch(url);
  if(!response.ok){let message='预约提醒暂不可导出';try{message=(await response.json()).error||message}catch{}throw Error(message)}
  const content=await response.blob();if(plan!==current||page!=='prep')return;
  const a=document.createElement('a');a.href=URL.createObjectURL(content);a.download='随风-预约参考提醒.ics';document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000);
  status.textContent='文件已下载。请核对并自行导入；无需重复导入。';
 }catch(err){if(status.isConnected)status.textContent=err.message}
 finally{if(bt.isConnected)bt.disabled=false}
}
function readyMarkup(q){
 if(!q)return '';
 const blockers=(q.blockers||[]).map(x=>'<li>'+safe(x)+'</li>').join('');
 const percent=q.total?Math.round(q.done/q.total*100):0;
 const focus=q.tasks.find(t=>!t.done)?.stage||prepStages[0];
 return '<section class="prep-ready"><div class="kicker">READY TO TRAVEL / 你的出发清单</div><div class="between prep-ready-head"><div><h2>出发之前，一件一件准备好</h2><p>建议办理日用于安排准备工作，不代表官方开售或截止时间。完成标记由你自行确认，随风不会代订、查验订单或保证余票。</p></div><div class="prep-ready-count"><strong id="prep-count" aria-live="polite">'+q.done+' / '+q.total+'</strong><span>项已自行确认</span></div></div><div class="prep-progress" aria-hidden="true"><i id="prep-progress" style="width:'+percent+'%"></i></div><p id="prep-next" class="prep-next" aria-live="polite">'+safe(nextPrepText(q))+'</p>'+(q.member_count?'<div class="prep-assignment-overview"><small>本机私人分工 · 匿名编号，不发送邀请、不进入导出</small><p id="assignmentSummary" class="small" aria-live="polite">'+assignmentSummary(q)+'</p></div>':'')+(blockers?'<div class="hint"><b>先处理规划问题</b><ul class="prep-list">'+blockers+'</ul></div>':'')+reminderMarkup(q)+rightsMarkup(q)+
 prepStages.map((stage,i)=>{const tasks=q.tasks.filter(t=>t.stage===stage);return tasks.length?'<details class="prep-stage" '+(stage===focus?'open':'')+'><summary>'+safe(stage)+' <span data-stage-count="'+i+'">'+tasks.filter(t=>t.done).length+' / '+tasks.length+' 项</span></summary>'+tasks.map(t=>prepTaskRow(t,q.member_count||0)).join('')+'</details>':''}).join('')+
 '<p class="prep-footnote">完成标记只记录实际准备情况，不自动锁定或修改行程；固定预约请到对应站点设置。</p><div class="actions">'+b('copyPrep','复制随身清单','plain')+b('export','导出随身行程','cta')+'</div></section>';
}
function updatePrepProgress(q){
 q.done=q.tasks.filter(t=>t.done).length;
 $('#prep-count').textContent=q.done+' / '+q.total;
 $('#prep-next').textContent=nextPrepText(q);
 $('#prep-progress').style.width=(q.total?Math.round(q.done/q.total*100):0)+'%';
 document.querySelectorAll('[data-stage-count]').forEach(el=>{const tasks=q.tasks.filter(t=>t.stage===prepStages[Number(el.dataset.stageCount)]);el.textContent=tasks.filter(t=>t.done).length+' / '+tasks.length+' 项'});
}
function applyPrepState(q){
 plan.preparation=q;plan.prepChecked=Object.fromEntries(q.tasks.filter(t=>t.done).map(t=>[t.id,true]));if(saved.some(x=>x.id===plan.id))save(false);
}
async function prep(){
 if(!plan)return home();const current=plan;
 if(!plan.demo&&live){
  view('prep','<div class="screen">'+nav('')+'<main class="wrap prep"><div class="kicker">BEFORE YOU GO</div><h1>整理你的出发清单</h1><p role="status">正在读取正式原件及本机自确认状态…</p>'+b('trip','返回每天行程 →','plain')+'</main></div>');
  try{
   if(!plan.source_ref||plan.localEdited||!plan.release_checked)throw Error('需要正式原件');
   const legacy=Array.from(new Set([...(plan._legacyPrepPending||[]),...(plan._legacyPrepArchive||[]),...Object.entries(plan.prepChecked||{}).filter(([id,v])=>v===true).map(([id])=>id)]));
   const q=await api('preparation_read',{reference:plan.source_ref});if(plan!==current||page!=='prep')return;
   const active=new Set(q.tasks.filter(t=>!t.done).map(t=>t.id));plan._legacyPrepPending=q.initialized?[]:legacy.filter(id=>active.has(id));if(q.initialized)plan._legacyPrepArchive=legacy.filter(id=>active.has(id));
   applyPrepState(q);
  }catch{if(plan!==current||page!=='prep')return;plan.preparation=null;}
 }
 renderPrep();
}
function renderPrep(){
 if(!plan)return home();
 const a=tripAudit(plan),t=total(plan),summary=budgetSummary(plan,t),q=plan.demo?null:plan.preparation;
 const included=a.lodging.filter(x=>x.items.length).length;
 const eaten=a.dining.filter(x=>x.items.length).length;
 const sample=plan.demo?'<div class="hint">这份是城市样册，地点与时间为设计示意，不提供真实预订清单或价格。</div>':!q?'<div class="hint">当前无法从行程生成最新办理清单。请回到本机规划服务重试，不使用过期清单。</div>':'';
 const hotelRows=a.nights?a.lodging.map(v=>'<div class="prep-group"><h3>第 '+(v.day+1)+' 晚 · '+safe(short(a.days[v.day].date))+'</h3>'+(v.items.length?v.items.map(x=>prepLine(x,v.day,a.days[v.day].items.indexOf(x))).join(''):'<p class="prep-gap">未选到具体酒店，住宿不计入预算。</p>')+'</div>').join(''):'<p class="prep-gap">当天往返，没有过夜住宿。</p>';
 const mealRows=a.dining.map(v=>'<div class="prep-group"><h3>第 '+(v.day+1)+' 天 · '+safe(short(a.days[v.day].date))+'</h3>'+(v.items.length?v.items.map(x=>prepLine(x,v.day,a.days[v.day].items.indexOf(x))).join(''):'<p class="prep-gap">尚未选到具体餐厅。</p>')+'</div>').join('');
 const rideRows=a.days.map((d,di)=>(d.items||[]).map((x,i)=>({x,di,i})).filter(v=>v.x.type==='transport').map(v=>prepLine(v.x,v.di,v.i)).join('')).join('');
 view('prep','<div class="screen">'+nav('')+'<main class="wrap prep"><div class="between prep-head"><div><div class="kicker">BEFORE YOU GO &nbsp; / &nbsp; 行前总览</div><h1>'+safe(plan.city)+'，准备好了吗？</h1><p class="muted">'+safe(plan.days.length)+' 天 · '+safe(plan.people)+' 人 · '+safe(short(plan.start))+' 出发</p></div>'+b('trip','返回每天行程 →','plain')+'</div>'+sample+
 (q?readyMarkup(q)+(plan._legacyPrepPending?.length?'<div class="hint"><p>这台浏览器还有 '+plan._legacyPrepPending.length+' 项旧的自行确认尚未同步。只在本机账本尚未初始化时可明确迁移，不会覆盖其他界面的新确认。</p><button id="prepMigrate" class="plain wide">同步旧浏览器确认</button></div>':'')+(plan._legacyPrepArchive?.length?'<small>旧浏览器确认记录仍保留，但不会覆盖本机共享状态；请逐项重新确认。</small>':'')+'<div id="prepSyncStatus" aria-live="polite" class="small"></div>':'')+'<details class="prep-resources" '+(!q?'open':'')+'><summary>参考信息 · 住宿、餐食、交通与费用</summary>'+
 '<div class="prep-stats"><div><strong>'+included+' / '+a.nights+'</strong><span>晚住宿已列出</span></div><div><strong>'+eaten+' / '+a.days.length+'</strong><span>'+(plan.demo?'天用餐区域示意':plan.self_arranged_meals?'天自主餐食时段':'天餐食已列出')+'</span></div><div><strong>'+a.unknown.length+'</strong><span>项费用待核实</span></div></div>'+
 '<div class="prep-grid"><section class="prep-section"><div class="between"><h2>住在哪里</h2>'+b('hotel','只看住宿','prep-link')+'</div>'+hotelRows+'</section>'+
 '<section class="prep-section"><div class="between"><h2>'+(plan.self_arranged_meals?'自主餐食':'吃什么')+'</h2>'+b('food','只看餐食','prep-link')+'</div>'+mealRows+'</section>'+
 '<section class="prep-section"><h2>怎么走</h2>'+(!rideRows?'<p class="prep-gap">行程没有单列交通条目。步行路线或车费请在每天行程中核实。</p>':rideRows)+'</section>'+
 '<section class="prep-section"><h2>预算参考</h2><p class="red"><b>'+safe(summary.description)+'</b></p><p>'+safe(summary.amount)+'</p>'+b('cost','打开费用明细 →','prep-link')+'</section></div></details></main></div>');
 if($('#prepReminderDownload'))$('#prepReminderDownload').onclick=downloadPrepReminders;
 if(q)document.querySelectorAll('[data-rights-topic]').forEach(input=>input.onchange=()=>rightsUpdate(q));
 if(q)document.querySelectorAll('[data-prep-task-id]').forEach(input=>input.onchange=async()=>{
  const task=q.tasks.find(t=>t.id===input.dataset.prepTaskId),p=plan;if(!task||!p.source_ref||p.localEdited)return;
  input.disabled=true;try{const updated=await api('preparation_mark',{reference:p.source_ref,task:task.id,done:input.checked});if(plan!==p||page!=='prep')return;plan._legacyPrepArchive=Array.from(new Set([...(plan._legacyPrepArchive||[]),...(plan._legacyPrepPending||[])]));plan._legacyPrepPending=[];applyPrepState(updated);renderPrep()}
  catch(err){input.checked=task.done;const status=$('#prepSyncStatus');if(status)status.textContent=err.message}finally{input.disabled=false}
 });
 if(q)document.querySelectorAll('[data-prep-member]').forEach(input=>input.onchange=async()=>{const task=q.tasks.find(t=>t.id===input.dataset.prepMember),p=plan;if(!task||!p.source_ref||p.localEdited)return;const member=Number(input.value);input.disabled=true;try{const updated=await api('preparation_assign',{reference:p.source_ref,task:task.id,member});if(plan!==p||page!=='prep')return;applyPrepState(updated);task.assignee=member;input.value=String(member);if($('#assignmentSummary'))$('#assignmentSummary').innerHTML=assignmentSummary(updated);const status=$('#prepSyncStatus');if(status)status.textContent='分工已保存到本机。'}catch(err){input.value=String(task.assignee||0);const status=$('#prepSyncStatus');if(status)status.textContent=err.message}finally{input.disabled=false}});
 if($('#prepMigrate'))$('#prepMigrate').onclick=async e=>{const p=plan;e.target.disabled=true;try{const updated=await api('preparation_migrate',{reference:p.source_ref,tasks:p._legacyPrepPending,confirm:true});if(plan!==p||page!=='prep')return;p._legacyPrepPending=[];p._legacyPrepArchive=[];applyPrepState(updated);renderPrep()}catch(err){$('#prepSyncStatus').textContent=err.message;e.target.disabled=false}};

}

function food(){
 if(!plan)return;
 const rows=plan.days.map((d,di)=>'<h3>第 '+(di+1)+' 天</h3>'+(d.items||[]).map((x,i)=>(['food','meal','restaurant'].includes(x.type)||x.self_arranged_meal)?prepLine(x,di,i):'').join('')).join('');
 modal(plan.self_arranged_meals?'自主餐食':'吃什么',(plan.self_arranged_meals?'<p>仅保留午晚餐时段和本人确认的预算预留，实际食品、地点及安全由本人落实。</p>':'<p>已安排的餐厅会按天列在这里。点店名可查看位置、菜单和费用来源。</p>')+rows+b('prep','查看行前总览','cta wide'))
}
async function copyPrep(){
 const lines=[plan.city+' · '+plan.days.length+' 天 · 行前清单',...prepTaskText(plan)].filter(Boolean);
 try{await navigator.clipboard.writeText(lines.join('\n'));say('待办已复制')}
 catch{modal('行前待办','<pre class="result-text">'+safe(lines.join('\n'))+'</pre>')}
}



