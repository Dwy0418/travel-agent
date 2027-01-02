'use strict';
const $=q=>document.querySelector(q),root=$('#app'),sheet=$('#sheet');
const localCandidate=location.protocol==='http:'&&location.hostname==='127.0.0.1'&&/^\d+$/.test(location.port);
let live=false,runtimeIssue='';
const safe=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={
 back:'M20 12H4m7-7-7 7 7 7',next:'M4 12h16m-7-7 7 7-7 7',arrow:'M5 19 19 5M6 5h13v13',down:'m5 9 7 7 7-7',
 mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 10v2a7 7 0 0 0 14 0v-2M12 19v3',sliders:'M3 7h9m5 0h4M3 17h4m5 0h9M17 7a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0M12 17a2.5 2.5 0 1 0-5 0 2.5 2.5 0 1 0 5 0',
 compass:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M16 8l-3 5-5 3 3-5z',search:'M18 10.5a7.5 7.5 0 1 0-15 0 7.5 7.5 0 1 0 15 0M16 16l6 6',close:'M5 5l14 14M19 5 5 19',check:'M3 12l6 6L21 5',clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
 book:'M12 6Q8 3 2 5v15q5-2 10 0 5-2 10 0V5q-6-2-10 1v14',hotel:'M2 4v16m0-5h20v5m0-5v-4q0-3-3-3h-8v7M9 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
 cost:'M3 7l15-4v4M4 7h17v13H4q-2 0-2-2V9q0-2 2-2zm17 5h-6v4h6m-4-2h.1',swap:'M3 7h18l-4-4M21 17H3l4 4',save:'M5 3h14v19l-7-5-7 5z',print:'M12 3v12m-5-5 5 5 5-5M3 15v6h18v-6',
 point:'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0',fly:'M2 10 22 2l-8 20-3-9-9-3zM11 13 22 2',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',person:'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 21a9 8 0 0 1 18 0',food:'M5 3v6q0 2 3 2t3-2V3M8 3v18m11 0V3q-5 3-4 11h4',undo:'M3 10h12a6 6 0 0 1 0 12h-5M9 4l-6 6 6 6'};
const icon=(id,n=20)=>'<svg aria-hidden="true" width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[id]+'"/></svg>';
const b=(a,label,cls='',title='')=>`<button type="button" data-a="${safe(a)}" class="${cls}" ${title?'aria-label="'+safe(title)+'" title="'+safe(title)+'"':''}>${label}</button>`;
const ib=(a,id,title)=>b(a,icon(id),'ico',title);
const logo=b('home','<svg viewBox="0 0 54 40" aria-hidden="true" fill="currentColor"><path d="M0 2 33 15 23 23zM26 23 40 7l13 2-6 3-5 12zM23 25l18 1L5 39zM9 10l11 5 1 5z"/></svg>随风','logo');
const stamp=k=>`<svg class="stamp" viewBox="0 0 96 96" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="48" cy="48" r="45"/><circle cx="48" cy="48" r="41"/><path d="M18 61q8-6 15 0t15 0 15 0 15 0M22 68q6-5 13 0t13 0 13 0 13 0M44 16l4 4 4-4M21 34l6 3 4-4M65 30l4 4 7-4"/><path d="${['M45 54Q18 41 33 32Q46 21 61 31Q78 41 51 54zM47 54 36 31m13 23 10-24m-11 24V27','M32 55Q46 41 48 23Q50 41 64 55H54Q48 44 42 55zM37 47h22M42 37h12','M48 22v8m-17 8q9-2 17-9 8 7 17 9zM28 46l12-8h16l12 8zM25 54l13-8h20l13 8z','M22 55l16-20 7 9 10-16 21 27z'][k]||'M22 55l16-20 7 9 10-16 21 27z'}"/></svg>`;
const cities=[
 {name:'珠海',en:'ZHUHAI',title:'沿海骑行',country:'中国',blurb:'骑过海风，再去老街吃晚饭。',tag:'海边',alt:['海天公园','香山湖公园','景山公园'],tip:'海边路线留出避雨时间。出发前先看风力，再决定骑车还是乘车。',area:'香洲 · 情侣路沿线',stay:'想看海就选海滨一带，第二天逛老城也方便。',days:[
 ['情侣路','野狸岛|日月贝|香洲渔港|城市阳台','09:00 10:30 12:00 15:30','骑行',8,'1.6 公里'],
 ['老城慢游','圆明新园|白莲洞公园|夏湾美食街|拱北口岸','09:00 10:45 12:30 15:30']]},
 {name:'巴黎',en:'PARIS',title:'左岸散步',country:'法国',blurb:'从街角的咖啡馆，走到塞纳河边。',tag:'人文',alt:['杜伊勒里花园','罗丹美术馆','橘园美术馆'],tip:'博物馆分时段入场，先确认预约时间。把沿河散步留作机动安排。',area:'巴黎第六区 · 圣日耳曼',stay:'左岸步行方便，先比较附近地铁站和酒店的距离。',days:[
 ['塞纳河畔','夏约宫|埃菲尔铁塔|克莱尔街|战神广场','09:00 10:45 12:30 15:00'],
 ['左岸','卢森堡公园|先贤祠|花神咖啡馆|奥赛博物馆','09:00 10:30 12:00 14:30','步行',10,'700 米'],
 ['艺术漫游','卢浮宫|皇家宫殿花园|蒙托盖街|蓬皮杜中心外广场','09:00 11:30 12:30 15:30'],
 ['蒙马特','圣心大教堂|小丘广场|阿贝斯街|爱墙','09:00 10:30 12:00 14:00']]},
 {name:'京都',en:'KYOTO',title:'雨后漫游',country:'日本',blurb:'穿过木町小巷，听见檐下的雨声。',tag:'人文',alt:['高台寺','八坂神社','圆山公园'],tip:'东山有石阶和坡路，雨后建议穿防滑鞋。寺院与餐厅的开放时间请提前确认。',area:'四条河原町一带',stay:'晚餐与交通方便，怕吵可以优先看背街客房。',days:[
 ['抵达京都','京都站|东本愿寺|京都拉面小路|京都塔','09:00 10:30 12:00 15:00'],
 ['东山','清水寺|二年坂与三年坂|奥丹清水|祇园','09:00 10:45 12:00 14:00','步行',12,'800 米'],
 ['岚山','竹林小径|天龙寺|岚山吉兆|渡月桥','08:30 10:00 12:30 15:00'],
 ['宇治','宇治桥|平等院|中村藤吉本店|宇治川','09:00 10:00 12:00 14:00']]}];
const kinds={food:'餐饮',restaurant:'餐饮',meal:'用餐',hotel:'住宿',accommodation:'住宿',transport:'交通',attraction:'景点',rest:'休息',shopping:'购物',other:'其他'};
const kindLabel=x=>x.self_arranged_meal?'自主用餐':(kinds[x.type]||'行程');
const modes={walking:'步行',driving:'驾车',transit:'公交',bicycle:'骑行',taxi:'打车',auto:'自动选择',flight:'飞机',train:'火车',high_speed:'高铁',self_drive:'自驾',coach:'长途汽车'};
const money=n=>'¥'+Number(n).toLocaleString('zh-CN',{maximumFractionDigits:2});
const pad=n=>String(n).padStart(2,'0'),iso=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()),dateAt=(s,n)=>{let d=new Date(s+'T12:00:00');d.setDate(d.getDate()+n);return iso(d)},tomorrow=()=>dateAt(iso(new Date),1),short=s=>s.slice(5).replace('-','.');
const tm=s=>/^([01]\d|2[0-3]):[0-5]\d$/.test(s)?Number(s.slice(0,2))*60+Number(s.slice(3)):NaN,clock=m=>pad(Math.floor(m/60))+':'+pad(m%60);
let timer;
function say(msg){let el=$('#toast');el.textContent=msg;el.hidden=false;clearTimeout(timer);timer=setTimeout(()=>el.hidden=true,3500)}
function read(k,fallback){try{return JSON.parse(localStorage.getItem('wind4.'+k))??fallback}catch{return fallback}}
function write(k,v){try{localStorage.setItem('wind4.'+k,JSON.stringify(v));return true}catch{say('浏览器空间不足或未开放存储，请导出行程。');return false}}
const habitKeys=['companion','pace','budget_style','hotel_style','food_style','transport_priority','dietary','hotel_requirements','max_walk_km','min_rest_minutes','max_daily_hours','strict_accessibility'];
const oldPrefs=read('prefs',{}),prefs=Object.fromEntries(habitKeys.filter(k=>Object.hasOwn(oldPrefs,k)).map(k=>[k,oldPrefs[k]])),saved=read('saved',[]),copy=v=>JSON.parse(JSON.stringify(v));
if(Object.keys(oldPrefs).some(k=>!habitKeys.includes(k)))write('prefs',prefs);
let paused=read('paused',null);
let form={idea:'',city:localCandidate?'':'珠海',origin:'',local_only:false,start_date:tomorrow(),days:2,people:2,rooms:1,rooms_custom:false,budget:3000,budget_custom:false,per_person_target:null,max_walk_km:0,min_rest_minutes:0,max_daily_hours:0,strict_accessibility:false,confirmed_hotel:false,confirmed_hotel_name:'',confirmed_hotel_address:'',confirmed_hotel_nightly:'',self_arranged_meals:false,self_meal_budget_pp_day:80,flight_reference_only:false,flight_budget_cap:0,transport_mode:'auto',multi:false,variant_count:3,...prefs,...(paused?.form||{})};
function budgetReference(style,people,days){return Math.max(200,(preferenceRates[style]||preferenceRates['均衡性价比']||750)*Math.max(1,Number(people)||1)*Math.max(1,Number(days)||1))}
function applyRoomDefault(){if(!form.rooms_custom)form.rooms=Math.max(1,Math.ceil(form.people/2))}
function applyBudgetDefault(){if(!form.budget_custom)form.budget=budgetReference(form.budget_style,form.people,form.days)}
function needsBrief(){return [form.max_walk_km?'步行≤'+form.max_walk_km+'公里/日':'',form.min_rest_minutes?'午休≥'+form.min_rest_minutes+'分钟':'',form.max_daily_hours?'每日活动≤'+form.max_daily_hours+'小时':'',form.strict_accessibility?'全程无障碍（硬需求）':''].filter(Boolean).join(' · ')}
applyRoomDefault();applyBudgetDefault();
let previousAttachment='';try{previousAttachment=sessionStorage.getItem('wind4.pageAttachment')||''}catch{}
const attachment=crypto.randomUUID?.()||String(Date.now())+'-'+Math.random().toString(36).slice(2);
try{sessionStorage.setItem('wind4.pageAttachment',attachment)}catch{}
const autoReconnect=!!(paused?.client&&(paused.status==='可恢复'||(paused.status==='进行中'&&previousAttachment&&paused.attachment===previousAttachment)));
function ownsTask(token,...expected){const stored=read('paused',null);const key=expected.length?expected[0]:attachment;return !!(stored?.client===token&&stored.attachment===key)}
let page='home',cover=0,active=0,day=0,plan=null,choices=[],past=null,delay=30,query='',filter='全部',limit=12,job='',pdfJob='',variant=0,client='',turn=0,loading=false,prevIdea=form.idea;
if(paused?.status==='进行中'){
 paused={...paused,status:paused.client?'可恢复':'已暂停'};
}
const cityIndex=n=>cities.findIndex(c=>c.name===String(n).replace(/市$/,'')),idx=()=>cityIndex(plan.city),D=()=>plan.days[day],items=()=>D().items,selected=()=>items()[active];
function view(name,html){sheet.close();page=name;root.innerHTML=html;window.scrollTo(0,0)}
function modal(title,body){sheet.innerHTML='<div class="between"><h2 id="sheetTitle">'+safe(title)+'</h2>'+ib('close','close','关闭')+'</div><div class="body">'+body+'</div>';if(!sheet.open)sheet.showModal();sheet.scrollTop=0}
function nav(n){return '<header class="nav">'+logo+b('explore','探索目的地',n==='explore'?'current':'')+b('mine','我的行程',n==='mine'?'current':'')+b('prefs',icon('person')+'<span class="desktop">旅行偏好</span>','inline push','旅行偏好')+'</header>'}
function book(k){const c=cities[k];return b('city:'+k,`<span class="photo"></span><span class="titleprint"><b>${c.name}</b><em>${c.en}</em></span><span class="number">No.0${k+1}</span>${stamp(k)}`,'book c'+k,'翻阅'+c.name+'样册')}
function stack(){return [2,1,0].map(i=>book((cover+i)%3)).join('')}
function pageNames(){return cities.map((c,k)=>b('cover:'+k,c.name,cover===k?'selected':'' )).join('')}
function home(){
 view('home',`<div class="home screen">${nav('home')}<section class="hero"><div class="compose"><div class="kicker inline">${icon('compass',28)} &nbsp; TRAVEL JOURNAL &nbsp; / &nbsp; 随风手册</div><h1>想去哪里，<br>透透气？<i></i></h1>
 <div class="idea"><textarea rows="1" maxlength="500" aria-label="旅行想法" id="idea" placeholder="比如，两个人去珠海玩两天，想看海，别太赶。">${safe(form.idea)}</textarea>${ib('voice','mic','语音输入')}</div>
 <div class="conditions" id="conditions">${conditions()}</div><div class="actions">${b('confirm',(live?'帮我安排':'预览行程')+icon('arrow',24),'cta')}${b('prefs',icon('sliders')+'旅行偏好','inline linkbtn')}</div>
 <div class="samples">${live?'先确认安排，再生成行程':runtimeIssue?safe(runtimeIssue):'样册体验 · 不查询实时价格'}${b('compareSample','试试三套方案')}${plan?b('trip','继续上次行程'):''}</div></div>
 <section class="shelf" aria-label="精选旅行手册"><div class="stack">${stack()}</div><div class="row turn">${ib('prev','back','上一本')}<span id="count">${pageNames()}</span>${ib('next','next','下一本')}</div></section></section></div>`);
 const input=$('#idea');input.oninput=()=>{if(form.idea!==input.value)form.fromRoute=false;form.idea=input.value;input.style.height='auto';input.style.height=Math.min(160,input.scrollHeight+1)+'px'};input.oninput();if(!input.value)input.style.height='';
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();document.querySelector('[data-a=confirm]').click()}};
}
function conditions(){return [form.local_only?'仅当地（不含往返）':form.origin?form.origin+'出发':live?'确认出发地':'当地样册',short(form.start_date)+' – '+short(dateAt(form.start_date,form.days-1)),money(form.budget)+' / '+form.people+'人'].map(t=>b('confirm',safe(t)+icon('down',15))).join('<i></i>')}
async function api(op,data={}){
 let response,obj;
 try{response=await fetch('/api/'+op,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),keepalive:op==='cancel'});if(!response.ok)throw Error('HTTP '+response.status);obj=await response.json()}
 catch{const e=Error('暂时连不上本机规划服务，请重新打开新版。');e.code='NETWORK';throw e}
 if(obj.error){const e=Error(obj.error);e.code=obj.code||'SERVICE';throw e}return obj;
}

function field(name,label,value,type='text',attr=''){return `<label class="field">${label}<input name="${name}" type="${type}" value="${safe(value)}" ${attr}></label>`}
function select(k,label,list){return '<label class="field">'+label+'<select name="'+k+'">'+list.map(v=>'<option value="'+safe(v)+'" '+(form[k]===v?'selected':'')+'>'+safe(modes[v]||v||'按这次需求')+'</option>').join('')+'</select></label>'}
const prefOptions={companion:['同行人','','独自出行','情侣/夫妻','朋友结伴','带小孩','带老人','亲子家庭','公司团建','携带宠物','孕妇','需要无障碍设施'],pace:['旅行节奏','','适中','轻松慢游','多玩几处'],budget_style:['消费偏好','','省钱优先','均衡性价比','舒适优先','品质奢华'],hotel_style:['选住处','','交通方便','省钱实用','安静休息','品质酒店','特色民宿'],food_style:['选餐厅','','本地特色','清淡健康','省钱简餐','精致餐饮'],transport_priority:['市内出行','','少折腾','省钱优先','时间优先','舒适优先']};
function prefsPanel(back=false){
 modal('按你的习惯安排',`<form id="prefs"><div class="pair">${Object.entries(prefOptions).map(([key,[label,...vals]])=>select(key,label,vals)).join('')}</div>
 ${field('dietary','饮食禁忌',form.dietary,'text','maxlength="80" placeholder="例如，海鲜过敏"')}
 ${field('hotel_requirements','住宿要求',form.hotel_requirements,'text','maxlength="120" placeholder="例如，带电梯、双床房"')}
 ${field('must_do','本次一定要安排（不会存为长期偏好）',form.must_do,'text','maxlength="120" placeholder="例如，想在海边看日出"')}
 <div class="needs-panel"><h3>按实际体力与时间</h3><p>只按你明确填写的要求安排，不按身份猜测；填 0 即本次不设置该限制。</p><div class="pair">${field('max_walk_km','每日步行最多（公里）',form.max_walk_km,'number','min="0" max="30" step=".1" required')}${field('min_rest_minutes','午休至少（分钟）',form.min_rest_minutes,'number','min="0" max="180" step="1" required')}${field('max_daily_hours','每日活动最多（小时）',form.max_daily_hours,'number','min="0" max="12" step="any" required')}</div><label class="check"><input type="checkbox" name="strict_accessibility" ${form.strict_accessibility?'checked':''}>全程无台阶／无障碍是硬需求</label><p class="small">目前无法证明整段路线、客房及接驳都满足时会停止正式规划，不猜测可达性。</p></div>
 <div class="habit-save">${Object.keys(prefs).length?'<div id="habitStatus"><small>已保存常用偏好 · 仅此浏览器</small><button type="button" class="linkbtn" id="clearHabits">清除常用偏好</button></div>':''}<label class="check"><input type="checkbox" name="remember">同时更新常用偏好，供下次复用</label><p class="small">不勾选只改本次，不覆盖已有常用偏好；不保存必去地点、日期、人数或总预算。</p></div>
 <button class="cta wide">应用偏好</button></form>`);
 $('#prefs').onsubmit=e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));let remember=d.remember;delete d.remember;for(const k of ['max_walk_km','min_rest_minutes','max_daily_hours'])d[k]=Number(d[k]);d.strict_accessibility=!!d.strict_accessibility;Object.assign(form,d);form.needs_reviewed=true;applyBudgetDefault();if(remember){for(let k in prefs)delete prefs[k];Object.assign(prefs,Object.fromEntries(habitKeys.filter(k=>Object.hasOwn(d,k)).map(k=>[k,d[k]])));write('prefs',prefs)}sheet.close();if(back)confirmPlan();else say('已应用到这趟旅行')};
 if($('#clearHabits'))$('#clearHabits').onclick=()=>{for(const k in prefs)delete prefs[k];if(write('prefs',prefs)){$('#habitStatus').remove();say('已清除常用偏好；本次已填写的要求仍保留')}};
}
async function parse(){
 if(prevIdea===form.idea)return;
 let text=form.idea, found={};
 if(live){found=await api('parse',{idea:text});if(form.idea!==text||page!=='home')return false}
 let names=[...new Set([...cities.map(c=>c.name),...routes.map(r=>r.city)])].sort((a,b)=>text.lastIndexOf(b)-text.lastIndexOf(a));
 if(!found.city)found.city=names.find(n=>text.includes(n)&&n!==String(found.origin||'').replace(/市$/,''))||'';
 if(!live){
  let num=s=>Number(s)||'零一二三四五六七八九十'.indexOf(s.replace('两','二'));
  for(const [k,re] of [['days',/(\d+|[一二两三四五六七八九十])天/],['people',/(\d+|[一二两三四五六七八九十])个?人/],['budget',/预算\s*(\d+)/]]){let m=text.match(re);if(m)found[k]=num(m[1])}
 }
 for(const k of ['days','people','origin','city','start_date','transport_mode'])if(found[k]||k==='city')form[k]=found[k];
 if(found.budget){form.budget=found.budget;form.budget_custom=true;form.per_person_target=null}
 for(const k of ['max_walk_km','min_rest_minutes','max_daily_hours','strict_accessibility'])if(Object.hasOwn(found,k))form[k]=found[k];
 form.needs_reviewed=false;
 if(found.hotel_requirements)form.hotel_requirements=found.hotel_requirements;
 if(found.origin)form.local_only=false;
 if(found.local_only===true)form.local_only=true;
 form.transport_conflict=found.transport_conflict||[];form.local_self_drive=!!found.local_self_drive;
 form.destination_note=found.destination_note||'';
 if(found.dietary)form.dietary=found.dietary;
 if(found.per_person){form.per_person_target=found.per_person;form.budget=Math.round(found.per_person*form.people);form.budget_custom=true}
 for(const k of Object.keys(prefOptions))if(found[k])form[k]=found[k];
 applyRoomDefault();applyBudgetDefault();
 if(found.city&&cityIndex(found.city)>=0)cover=cityIndex(found.city);
 prevIdea=text;
}
function confirmPlan(){
 modal(live?'确认这趟旅行':'试读城市样册',`<form id="confirm">
 ${form.idea?'<label class="field">补充想法（以下方填写的条件为准）<textarea name="idea" rows="3" maxlength="500">'+safe(form.idea)+'</textarea></label>':''}
 <div class="pair">${field('origin','出发地',form.origin,'text','placeholder="填写出发城市" maxlength="36"')}${field('city','目的地',form.city,'text','required maxlength="36" list="cities"')}
 ${field('start_date','出发日期',form.start_date,'date','required min="'+iso(new Date)+'"')}${field('days','旅行天数',form.days,'number','min="1" max="10" required')}
 ${field('people','出行人数',form.people,'number','min="1" max="50" required')}${field('rooms','房间数',form.rooms,'number','min="1" max="50" required')}
 ${field('budget','总预算（元）',form.budget,'number','required min="1" max="100000000"')}${select('transport_mode','往返交通',['auto','high_speed','flight','train','coach','self_drive'])}</div>
 ${live?'<label class="check scope-check"><input type="checkbox" name="local_only" '+(form.local_only?'checked':'')+'>已在当地，仅规划当地段 <small>不含往返大交通</small></label>':''}
 ${form.local_self_drive?'<p class="scope-review">当地租车／自驾 · 与往返大交通分别安排</p>':''}
 ${form.destination_note?'<p class="hint small">'+safe(form.destination_note)+'</p>':''}
 <datalist id="cities">${[...new Set([...cities.map(x=>x.name),...routes.map(r=>r.city)])].map(x=>'<option value="'+safe(x)+'"></option>').join('')}</datalist>
 <div class="between">${b('moreprefs',icon('sliders')+' '+safe([form.companion,form.pace,form.budget_style].filter(Boolean).join(' · ')||'住宿、饮食和其他偏好'),'inline linkbtn')}<small id="per"></small></div>
 <div class="matrix-review"><b>本次需求</b><span>${safe([needsBrief()||'未设置活动硬限制（可选）',form.hotel_requirements?'住宿：'+form.hotel_requirements:''].filter(Boolean).join(' · '))}</span>${form.strict_accessibility?b('accessGuide','查看官方无障碍核对表 ↗','red linkbtn'):''}${/过敏|乳糜泻|医学无麸质/.test([form.dietary,form.idea].filter(Boolean).join(' '))?b('foodSafetyGuide','查看饮食安全核对表 ↗','red linkbtn'):''}</div>
 ${live?'<div id="flightReferenceFields"><label class="check"><input type="checkbox" name="flight_reference_only" '+(form.flight_reference_only?'checked':'')+'>接受公开航班时刻参考（未确认目标日期或出票）</label><label class="field" id="flightBudgetField">全团往返机票参考预算上限（元）<input type="number" name="flight_budget_cap" min="1" max="1000000" step="1" required value="'+safe(form.flight_budget_cap||'')+'"><small>仅支持深圳往返乌鲁木齐；你确认的机票税费预算，实际航班及价格未锁定，地面接驳另计。</small></label></div>':''}
 ${live?'<label class="check"><input type="checkbox" name="confirmed_hotel" '+(form.confirmed_hotel?'checked':'')+'>我已确认同城全程住宿及房费</label><div id="confirmedHotelFields"><label class="field">酒店准确门店名称<input name="confirmed_hotel_name" maxlength="100" value="'+safe(form.confirmed_hotel_name||'')+'" required></label><label class="field">酒店详细地址<input name="confirmed_hotel_address" maxlength="160" value="'+safe(form.confirmed_hotel_address||'')+'" required></label><label class="field">每晚全部房间合计（元）<input name="confirmed_hotel_nightly" type="number" min="1" max="100000" step="0.1" required value="'+safe(form.confirmed_hotel_nightly||'')+'"><small>仅同城完整多日非自驾，不提交订单、住客姓名或凭证。价格由本人确认，非供应商报价。</small></label></div>':''}
 ${live?'<label class="check"><input type="checkbox" name="self_arranged_meals" '+(form.self_arranged_meals?'checked':'')+'>本次自行安排餐食（不推荐餐厅）</label><label class="field" id="selfMealBudgetField">日人均自主餐食预算（元）<input type="number" name="self_meal_budget_pp_day" min="1" max="10000" step="1" required value="'+safe(form.self_meal_budget_pp_day||80)+'"><small>这是用户确认的餐食预算预留，不是实际价格或安全认证。仅同城全日非自驾。</small></label>':''}
 <label class="check"><input type="checkbox" name="multi" ${form.multi?'checked':''}>${live?'生成多套正式方案对比':'比较三套样册'} ${live?'<small>会增加模型和地图调用</small>':''}</label>
 ${live?'<label class="field" id="variantCountField">候选方案数量<select name="variant_count">'+[2,3,4].map(n=>'<option value="'+n+'" '+(Number(form.variant_count||3)===n?'selected':'')+'>'+n+' 套</option>').join('')+'</select><small>只运行所选次数；不合格或重复候选不凑数，不自动追加调用。</small></label>':''}
 ${live?'':'<p class="hint small">离线样册提供珠海、巴黎和京都的示范路线。可改日期、天数、人数和预算，实际按偏好选店和查价需打开本机规划版。</p>'}
 <p id="confirmHint" class="scope-hint" role="status" hidden></p><button class="cta wide">${live?'开始规划':'打开样册'} ↗</button></form>`);
 const f=$('#confirm'),hint=$('#confirmHint'),showHint=message=>{hint.textContent=message;hint.hidden=!message;if(message)requestAnimationFrame(()=>f.querySelector('button.cta.wide')?.scrollIntoView({block:'nearest'}))};
 f.oninput=e=>{showHint('');if(e?.target?.name==='rooms')form.rooms_custom=true;if(e?.target?.name==='budget'){form.budget_custom=true;form.per_person_target=null}if(e?.target?.name==='people'&&!form.rooms_custom)f.rooms.value=Math.max(1,Math.ceil(Number(f.people.value||1)/2));if(form.per_person_target&&e?.target?.name==='people')f.budget.value=Math.round(form.per_person_target*Math.max(1,Number(f.people.value||1)));else if(!form.budget_custom&&['people','days'].includes(e?.target?.name))f.budget.value=budgetReference(form.budget_style,f.people.value,f.days.value);$('#per').textContent=(form.per_person_target?'按人均约定':form.budget_custom?'你的预算':'参考预算')+' · 人均 '+money(Math.round(f.budget.value/Math.max(1,f.people.value)));if(live){const local=f.elements.local_only.checked;f.elements.origin.disabled=local;f.elements.transport_mode.disabled=local;if(f.elements.variant_count){f.elements.variant_count.disabled=!f.elements.multi.checked;$('#variantCountField').hidden=!f.elements.multi.checked}if(f.elements.flight_reference_only){const flight=!local&&f.elements.transport_mode.value==='flight';f.elements.flight_reference_only.disabled=!flight;$('#flightReferenceFields').hidden=!flight;f.elements.flight_budget_cap.disabled=!flight||!f.elements.flight_reference_only.checked;$('#flightBudgetField').hidden=!flight||!f.elements.flight_reference_only.checked}if(f.elements.confirmed_hotel){const enabled=f.elements.confirmed_hotel.checked;$('#confirmedHotelFields').hidden=!enabled;for(const k of ['confirmed_hotel_name','confirmed_hotel_address','confirmed_hotel_nightly'])f.elements[k].disabled=!enabled}if(f.elements.self_meal_budget_pp_day){f.elements.self_meal_budget_pp_day.disabled=!f.elements.self_arranged_meals.checked;$('#selfMealBudgetField').hidden=!f.elements.self_arranged_meals.checked}}};f.oninput();
 f.onsubmit=async e=>{e.preventDefault();readFields();if(!form.city||form.rooms>form.people){f.elements[!form.city?'city':'rooms'].focus();showHint(!form.city?'请填写目的地':'房间数不能多于人数');return}
 if(!live){let k=cityIndex(form.city);if(k<0||form.days>cities[k].days.length){showHint(k<0?'请选择珠海、巴黎或京都':'此样册最多 '+cities[k].days.length+' 天');return}sheet.close();examples(k,form.multi,true);return}
 if(!form.origin&&!form.local_only){showHint('还差出发地。已在当地？请明确勾选仅规划当地。');f.elements.origin.focus();return}
 const go=f.querySelector('button.cta.wide');go.disabled=true;
 try{await api('validate',form);if(!f.isConnected)return;sheet.close();generate()}catch(err){if(f.isConnected)showHint(err.message)}finally{go.disabled=false}};
}
function readFields(){const f=$('#confirm'),vals=Object.fromEntries(new FormData(f));if(vals.idea!==undefined&&vals.idea!==form.idea)form.needs_reviewed=false;if(vals.idea&&form.city&&form.city.replace(/市$/,'')!==vals.city.trim().replace(/市$/,'')&&vals.idea===form.idea&&form.fromRoute)vals.idea='';for(let k of ['days','people','rooms','budget','variant_count','self_meal_budget_pp_day','flight_budget_cap','confirmed_hotel_nightly'])if(vals[k]!=null)vals[k]=Number(vals[k]);Object.assign(form,vals,{city:vals.city.trim(),origin:(vals.origin??form.origin??'').trim(),local_only:!!vals.local_only,multi:!!vals.multi,confirmed_hotel:!!vals.confirmed_hotel,confirmed_hotel_name:vals.confirmed_hotel?vals.confirmed_hotel_name:'',confirmed_hotel_address:vals.confirmed_hotel?vals.confirmed_hotel_address:'',confirmed_hotel_nightly:vals.confirmed_hotel?vals.confirmed_hotel_nightly:null,self_arranged_meals:!!vals.self_arranged_meals,flight_reference_only:!!vals.flight_reference_only});prevIdea=form.idea;if($('#idea'))$('#idea').value=form.idea;if($('#conditions'))$('#conditions').innerHTML=conditions()}
function voice(){
 const Rec=window.SpeechRecognition||window.webkitSpeechRecognition;
 if(!Rec)return say('浏览器不支持语音输入，可以使用键盘听写。');
 const r=new Rec();r.lang='zh-CN';r.onresult=e=>{form.idea=e.results[0][0].transcript;form.fromRoute=false;home();say('已填入，请核对地名和日期')};
 r.onerror=()=>say('没有听清，请检查麦克风权限或改用文字。');r.start();say('正在听，说说你的旅行想法…')
}
function explore(reset=false){
 if(reset){query='';filter='全部';limit=12}
 view('explore',`<div class="screen">${nav('explore')}<section class="wrap"><div class="between"><div><div class="kicker">THE COLLECTION &nbsp; / &nbsp; 目的地</div><h1>这次，想怎么过？</h1></div><label class="search">${icon('search')}<input id="search" type="search" placeholder="搜城市、景点或玩法" value="${safe(query)}"></label></div><div class="filters" id="filters"></div><div id="results"></div></section></div>`);$('#search').oninput=e=>{query=e.target.value.trim();limit=12;discover()};discover()
}
function discover(){
 const filters={'全部':/./,'去看海':/看海|海边|沙滩|海岸|沿海|滨海|海岛|海滨|海湾/,'逛老街':/古|街|历史|人文|老城|文化/,'吃当地':/美食|餐|小吃|早茶/,'带家人':/亲子|小孩|老人|家庭/,'慢慢走':/慢|少走|休闲|轻松/};
 $('#filters').innerHTML=Object.keys(filters).map(k=>b('filter:'+k,k,'chip '+(k===filter?'on':''))).join('');
 function match(t){return t.toLowerCase().includes(query.toLowerCase())&&filters[filter].test(t)}
 const picked=cities.map((c,k)=>match([c.name,c.en,c.title,c.country,c.blurb,c.tag,c.days.map(a=>a[1])].join(' '))?`<article>${book(k)}<h3>${c.name} · ${c.days.length} 日</h3><small>${c.blurb}</small></article>`:'').join('');
 const list=routes.map((r,i)=>({...r,i})).filter(r=>match([r.city,r.title,r.desc,r.tags,r.stops,r.request].join(' ')));
 $('#results').innerHTML=(picked?'<div class="library">'+picked+'</div>':'')+`<div class="rule between"><h2>旅行路线</h2><small>${list.length} 条</small></div><div class="routes">${list.slice(0,limit).map(r=>b('route:'+r.i,`<span>${safe(r.city)}<br><small>${r.days} 天</small></span><span><b>${safe(r.title)}</b><small>${safe(r.desc)}</small></span>${icon('arrow')}`,'route')).join('')}</div>`+(list.length>limit?b('more','再看 12 条 ↓','plain wide'):'')+(!list.length?'<div class="rule">暂时没有匹配的路线。'+b('custom',live?'为我定制 ↗':'查看全部路线 →','red linkbtn')+'</div>':'')
}
function details(v){
 const magazine=typeof v==='number',k=magazine?v:cityIndex(v.city),c=cities[k],name=magazine?c.name:v.city;
 const title=magazine?c.title:v.title,stops=magazine?c.days.map(t=>[t[0],t[1].split('|').join(' → ')]):[['沿途看点',v.stops.join(' → ')||v.desc],['适合的玩法',[v.tags].flat().join(' · ')||v.request]];
 view('details',`<section class="detail screen">${poster(k,name,title,v.photo)}<div class="paper"><div class="between bar">${b('explore',icon('back')+'目的地','inline')}${b('mine','我的行程','linkbtn')}</div><div class="head"><div class="kicker">${safe(name)} &nbsp; / &nbsp; ${magazine?'城市样册':'路线灵感'} &nbsp; · &nbsp; ${magazine?c.days.length:v.days} 天</div><h1>${safe(title)}</h1><p>${safe(magazine?c.blurb:v.desc)}</p></div><div class="line"></div>${stops.map(([heading,line],i)=>`<div class="rule"><h3>${magazine?'<span class="red">'+pad(i+1)+'</span>　':''}${safe(heading)}</h3><p class="muted">${safe(line)}</p></div>`).join('')}
 ${magazine?'<div class="hint">'+c.tip+'</div>':''}<div class="actions" style="margin-top:30px">${magazine?b('sample:'+k,'翻开样册 '+icon('arrow'),'cta')+b('three:'+k,'比较三条路线','plain'):''}${b('use',live?'用这条路线规划':'带回首页修改',magazine?'linkbtn':'cta')}</div></div></section>`);
 $('[data-a=use]').onclick=()=>{form.city=name;form.fromRoute=true;form.days=magazine?c.days.length:v.days;form.idea=magazine?'去'+name+'，'+title+'。想去'+c.days.map(d=>d[1].split('|')[0]).join('、')+'。':'去'+name+'，'+v.request+'。'+v.desc;prevIdea=form.idea;cover=k<0?cover:k;home();if(live)confirmPlan()}
}
function poster(k,name,title,photo){const c=cities[k];const image=live&&!c&&(photo||routes.find(r=>r.photo&&r.city===String(name).replace(/市$/,''))?.photo);return `<aside class="poster c${k} ${c?'':'unknown'}"><span class="photo">${image?'<img alt="" src="/cover/'+safe(image)+'">':''}</span><div>${logo}</div><div class="between"><div><h2>${safe(title?.startsWith(name)?title:(name+(title?'，'+title:'')))}</h2><span class="roman">${c?.en||'TRAVEL JOURNAL'} &nbsp; / &nbsp; ${c?'NO.0'+(k+1):'随风'}</span></div>${stamp(k)}</div></aside>`}

function example(k,style,use){
 const c=cities[k],start=use?form.start_date:tomorrow();
 const days=c.days.slice(0,use?form.days:c.days.length).map(([title,names,times,mode,minutes,dist],di)=>{
  let rows=names.split('|').map((name,i)=>{
   let start=times.split(' ')[i],end=clock(tm(start)+[60,45,60,85][i]);
   return {name,start,end,type:i===2?'food':'attraction',note:i===2?'样册中的用餐区域仅作示意，尚未选定真实餐厅。':'',done:!use&&!!minutes&&i===0&&style!==2,locked:i===2,route:minutes&&i===1?{mode,minutes,dist}:{},art:minutes?i:null};
  });
  if(style===1){rows[3].name=c.alt[di%c.alt.length];rows[3].art=null}
  if(style===2)rows.splice(1,1);
  return {title,items:rows,date:dateAt(start,di),note:''}
 });
 return {city:c.name,start,days,people:use?form.people:2,budget:use?form.budget:null,origin:use?form.origin:'',label:['经典稳妥','深度小众','省时省力'][style],demo:true,source:'城市样册',tips:[c.tip],issues:[],abroad:k!==0};
}
function examples(k,multi,use=false){
 compareDiff=false;comparisonContext=null;
 choices=(multi?[0,1,2]:[0]).map(i=>example(k,i,use));if(multi)compare();else enter(choices[0],!use&&k>0?1:0);
}
function price(x){
 const v=Number(x.cost),basis=x.cost_basis||'',src=x.source_price;
 if(src&&!x.manualCost&&(src.amount===null?x.cost==null:Number(src.amount)===v)){return [src.label,src.pending?null:src.amount]}

 if(/票价未核实|价格未核实|价格未知/.test(x.note||"")&&!x.manualCost||x.price_pending||/unknown|未核实|待核实/.test(basis)||x.cost==null||!isFinite(v)||v<0)return ['待核实',null];
 if(v===0)return /free|免费/.test(basis)||/免费/.test(x.note||'')?['免费',0]:['rest','other','transport'].includes(x.type)?['¥0',0]:['待核实',null];
 return [basis==='confirmed'?(x.price_source==='手动填写'?'手动填写':'来源价格'):'估算',v]
}
function total(p){
 let all=p.days.flatMap(d=>[...d.items,...(d.extra||[])]),unknown=0,estimate=0,known=0;
 for(let x of all){let [label,v]=price(x);if(v===null)unknown++;else if(label==='估算'||label==='预算上限')estimate+=v;else known+=v}
 return {unknown,known,estimate,sum:known+estimate,all}
}
function sourceBudgetMatches(p,t=total(p)){return !p.formal_budget||!!p.localEdited||(Math.abs(t.sum-Number(p.formal_budget.total))<.01&&t.unknown===p.formal_budget.pending)}
function budgetSummary(p,t=total(p)){
 if(p.release_checked&&!p.localEdited&&p.formal_budget){const f=p.formal_budget;if(!sourceBudgetMatches(p,t))return {partial:true,description:'费用副本与正式原件不一致，请重新打开正式行程',amount:money(t.sum)};if(!f.pending&&!f.missing_stays)return {partial:false,description:'全程参考费用',amount:money(f.total)}}
 const a=tripAudit(p);
 const missing=[];
 if(a.lodging.some(v=>!v.items.length))missing.push('住宿');
 if(a.dining.some(v=>!v.items.length)||p.issues?.some(s=>/缺少午餐|缺少晚餐|没有任何餐饮/.test(s)))missing.push('餐食');
 if(p.origin&&p.origin!==p.city&&a.unresolved.some(s=>/^(去程|返程)交通尚未列明/.test(s)))missing.push('往返交通');
 for(const {x} of a.unknown){
  const label=x.long_haul?'往返交通':({hotel:'住宿',accommodation:'住宿',food:'餐食',meal:'餐食',restaurant:'餐食',attraction:'门票',transport:'市内交通'})[x.type]||'其他费用';
  if(!missing.includes(label))missing.push(label);
 }
 const partial=missing.length>0;
 const description=partial?'全程费用待核实 · 缺 '+missing.join('、'):'全程预计费用';
 const amount=t.all.length===t.unknown?'暂无可计入金额':(partial?'已计入部分 ':'')+money(t.sum);
 return {partial,description,amount};
}
let compareDiff=false,comparisonContext=null;
function profileDuration(n){return n==null?'缺少独立时长':(Math.floor(n/60)?Math.floor(n/60)+'小时':'')+(n%60||!Math.floor(n/60)?n%60+'分':'')}
function compareMoney(n){return '¥'+Number(n).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})}
function comparisonDelta(a,b){
 const parts=[];
 if(a.per_person!=null&&b.per_person!=null){const x=Math.round((b.per_person-a.per_person)*100)/100;parts.push('人均费用 '+(x>=0?'+':'−')+compareMoney(Math.abs(x)))}
 if(a.drive_km!=null&&b.drive_km!=null){const x=Math.round((b.drive_km-a.drive_km)*10)/10;parts.push('已记录驾车里程 '+(x>=0?'+':'')+x.toFixed(1)+' 公里')}
 if(a.drive_minutes!=null&&b.drive_minutes!=null){const x=b.drive_minutes-a.drive_minutes;parts.push('已记录驾驶时间 '+(x>=0?'+':'−')+profileDuration(Math.abs(x)))}else if(a.mixed_segments||b.mixed_segments)parts.push('景区混合接驳未拆驾驶时长，不完整比较驾驶时间');
 if(a.hotel_switches!=null&&b.hotel_switches!=null){const x=b.hotel_switches-a.hotel_switches;parts.push('换酒店 '+(x>=0?'+':'')+x+' 次')}
 return parts.join(' · ')||'来源数据不足，不作数值比较。';
}
function variantNotice(report){
 if(!report)return '';
 return '<div class="variant-notice"><b>'+safe(report.message)+'</b>'+((report.rejected||[]).length?'<details><summary>'+report.rejected.length+' 项候选未入选的原因</summary>'+report.rejected.map(x=>'<p class="small">'+safe(x.label)+' · '+safe(x.reason)+'</p>').join('')+'</details>':'')+'</div>';
}
function formalComparison(){
 const ps=choices.map(p=>p.comparison),context=comparisonContext||{comparable:false,differences:['比较条件来源未保留'],route_goals_differ:true};
 const common=name=>ps.every(p=>p.daily.some(d=>d.stops.includes(name)));
 const metric=(label,value,detail='')=>'<div class="compare-metric"><small>'+safe(label)+'</small><strong>'+safe(value)+'</strong>'+(detail?'<small>'+safe(detail)+'</small>':'')+'</div>';
 const card=(p,i)=>`<article class="option formal-option"><div class="kicker">PLAN ${pad(i+1)} / ${safe(p.edition)}</div><h2>${safe(p.title)}</h2><span>${safe(p.status)} · ${safe(p.days)} 天 · ${safe(p.people==null?'人数未列明':p.people+' 人')} · ${safe(p.reference_date)} ${safe(p.base.start_date||'')}</span>
 <div class="compare-price"><small>人均参考费用</small><strong>${p.per_person==null?'缺人数依据':compareMoney(p.per_person)}</strong><small>${p.total==null?'未过正式费用验收':'全团 '+compareMoney(p.total)+(p.cap?' / 上限 '+compareMoney(p.cap):' / 没有预算上限')}</small></div>
 <div class="compare-metrics">${metric('已记录驾车里程',p.drive_km==null?(p.known_drive_km==null?'未记录':p.known_drive_km+'+ 公里'):p.drive_km.toFixed(1)+' 公里',p.source_segments+' 段地图接驳记录')}${metric('已记录驾驶时长',p.drive_minutes==null?(p.mixed_segments?'已知 '+profileDuration(p.known_drive_minutes)+'+':'未记录'):profileDuration(p.drive_minutes),p.max_drive_day?'最长 D'+pad(p.max_drive_day)+' · '+profileDuration(p.max_drive_minutes):p.mixed_segments?p.mixed_segments+' 段景区接驳未拆分钟':'')}${metric('住宿节奏',p.hotel_switches==null?'酒店身份不完整':p.hotel_switches+' 次换店',p.longest_stay==null?'':p.nights+' 晚 · 最长连住 '+p.longest_stay+' 晚')}${metric('休息／简餐安排',profileDuration(p.rest_minutes),p.max_activity_minutes==null?'':'最大活动跨度 D'+pad(p.max_activity_day)+' · '+profileDuration(p.max_activity_minutes))}</div>
 <div class="compare-goals"><small>${p.goals.length?'指定去处 '+p.goals.filter(g=>g.matched).length+'/'+p.goals.length+' 达成':p.unparsed_goals?'未结构化指定去处':'无指定必去名单'}</small><p>${safe(p.goals.map(g=>g.name+(g.matched?'':'（未满足）')).join(' · ')||p.visit_count+' 处游览')}</p></div>
 <details><summary>${compareDiff?'查看各日不同地点':'查看全部 '+p.days+' 天路线'}</summary>${p.daily.map(d=>'<div class="routepoint"><span class="red">DAY '+pad(d.day)+'</span><br>'+safe((compareDiff?d.stops.filter(n=>!common(n)):d.stops).join(' · ')||d.title)+(d.hotel?'<small>住宿 · '+safe(d.hotel)+'</small>':'')+'<small>计划休息／简餐 '+safe(profileDuration(d.rest_minutes))+'</small>'+(d.drive_minutes!=null?'<small>驾驶参考 '+safe(profileDuration(d.drive_minutes))+'</small>':d.drive_partial?'<small>景区接驳未拆驾驶时间</small>':'')+'</div>').join('')}</details>
 ${b('pick:'+i,'打开正式手册 '+icon('arrow'),'cta')}</article>`;
 const pair=(id,index)=>'<label>方案<select id="'+id+'">'+ps.map((p,i)=>'<option value="'+i+'" '+(i===index?'selected':'')+'>方案 '+(i+1)+' · '+safe(p.title)+'</option>').join('')+'</select></label>';
 const commonBase=ps[0].base;const note=context.comparable?`${commonBase.origin} → ${commonBase.city} · ${ps[0].days} 天 · ${ps[0].people} 人 · ${commonBase.budget?'上限 '+compareMoney(commonBase.budget):'没有预算上限'}${commonBase.local_self_drive?' · 当地自驾':''}；共同条件一致，均通过正式校验。`+(context.route_goals_differ?'各路线指定去处不同，请按你想去的地方取舍。':'指定去处条件一致。'):'并非同条件比较 · '+(context.differences||[]).join('、')+'。不可仅凭金额判优。';
 view('compare','<div class="screen">'+nav('')+'<section class="wrap"><div class="kicker">ROUTE SELECTION / 正式路线对比</div><h1>选一条更适合自己的路线</h1><p class="compare-context">'+safe(note)+'</p>'+variantNotice(choices[0]?.variant_report)+'<div class="compare-pair">'+pair('pairBase',0)+pair('pairOther',Math.min(1,ps.length-1))+'<div id="pairDifference" aria-live="polite"></div></div><div class="compareinfo between"><p class="small">已记录地图段参考，非实际行驶里程。驾驶时间不含安全停车、区间车或飞机；未记录接驳不猜测。方案可随时打开，不重跑。</p>'+b('diff',compareDiff?'显示完整路线':'只看不同地点','chip '+(compareDiff?'on':''))+'</div><div class="compare formal-compare">'+ps.map(card).join('')+'</div></section></div>');
 const a=$('#pairBase'),b2=$('#pairOther'),out=$('#pairDifference');function update(){const i=Number(a.value),j=Number(b2.value);out.textContent=i===j?'选择两套不同路线。':'方案 '+(j+1)+' 相对方案 '+(i+1)+'：'+comparisonDelta(ps[i],ps[j])}a.onchange=update;b2.onchange=update;update();
}
function compare(){
 if(choices.length>1&&choices.every(p=>p.comparison?.formal)){formalComparison();return}
 const descriptions={'经典稳妥':'优先保留招牌景点','深度小众':'换个角度逛本地街区','省时省力':'减少赶路，留点空闲'};
 const p0=choices[0],groups=choices.map(p=>new Set(p.days.flatMap(d=>d.items.map(x=>x.name))));
 const common=name=>groups.every(group=>group.has(name));
 function line(d,n){
  const stops=d.items.filter(x=>!compareDiff||!common(x.name));
  const parts=stops.map(x=>common(x.name)?safe(x.name):'<mark>'+safe(x.name)+'</mark>');
  return '<div class="routepoint"><span class="red">DAY '+pad(n+1)+'</span><br>'+(parts.join(compareDiff?' · ':' → ')||'<small>这天的站点其他方案也有</small>')+'</div>'
 }
 function option(p,i){
  const t=total(p),visits=t.all.filter(x=>x.type==='attraction').length,meals=t.all.filter(x=>['food','restaurant','meal'].includes(x.type)).length;
  const summary=budgetSummary(p,t),subtotal=summary.description+' · '+summary.amount;
  const cost=p.demo?'':'<div class="small">'+subtotal+(t.unknown?' · '+t.unknown+' 项待核实':'')+(p.budget&&t.sum>p.budget?' · 已超预算':'')+'</div>';
  return '<article class="option"><span class="kicker">PLAN &nbsp; '+pad(i+1)+'</span><h2>'+safe(p.label)+'</h2><span>'+safe(descriptions[p.label]||'按本次需求安排')+'</span><strong>'+visits+' 处游览 · '+meals+' 次用餐</strong>'+cost+p.days.map(line).join('')+b('pick:'+i,'用这套 '+icon('arrow'),'cta')+'</article>'
 }
 view('compare','<div class="screen">'+nav('')+'<section class="wrap"><div class="kicker">ROUTE SELECTION &nbsp; / &nbsp; '+safe(p0.city)+'</div><h1>哪一种节奏更适合你？</h1><div class="between compareinfo"><p>'+p0.days.length+' 天 · '+safe(p0.people)+' 人 · '+(p0.demo?'示例路线，未核价':'已生成 '+choices.length+' 套，小计含估算，待核实项另计')+'</p>'+b('diff',compareDiff?'显示完整路线':'只看不同地点','chip '+(compareDiff?'on':''))+'</div><div class="compare">'+choices.map(option).join('')+'</div></section></div>')
}
function enter(p,n=0){
 if(!p?.days?.length){say('这份行程里还没有日程。');return}
 plan=copy(p);day=n;past=null;variant=choices.indexOf(p);plan.id ||= crypto.randomUUID?.()||String(Date.now());plan.days.forEach((d,i)=>{if(!d.date)d.date=dateAt(plan.start,i);d.items.forEach(x=>{x.route ||= {}})});
 if(choices.includes(p))p.id=plan.id;
 active=firstStop();if(!plan.demo&&!plan.fromArchive)save(false);trip();if(!plan.demo&&plan.source_ref&&!plan.localEdited&&plan.release_checked)refreshVisits()
}
function accountingOnly(x){return x.accounting_only===true||(!x.start&&!x.end&&['transport','other'].includes(x.type))}
function firstStop(){let i=items().findIndex(x=>!x.done&&!accountingOnly(x));return i<0?Math.max(0,items().findLastIndex(x=>!accountingOnly(x))):i}
function imageOf(x,k=idx()){
 if(!plan.demo&&x.photo_checked){return x.journal_photo?'<span class="symbol complete-photo"><img src="'+safe(x.journal_photo)+'" alt="'+safe(x.name)+'" referrerpolicy="no-referrer"></span>':'<span></span>'}
 const y=[[38.7,53.3,68.9,83.9],[38.7,53.3,68.9,83.9],[38.7,53.3,68.9,83.9]];
 if(x.art!=null&&y[k])return '<span class="thumb" aria-hidden="true" style="--y:'+y[k][x.art]+'%"></span>';
 if(x.type==='attraction'&&plan.demo&&k>=0)return '<span class="thumb wiki-photo" data-name="'+safe(x.name)+'" title="城市氛围图，非该景点实拍" style="--y:'+y[k][items().indexOf(x)%4]+'%"><small>城市图</small></span>';
 const cityPhoto=routes.find(r=>r.city===String(plan.city).replace(/市$/,'')&&r.photo)?.photo;
 return '<span class="symbol wiki-photo" data-name="'+safe(x.name)+'" title="'+(cityPhoto?'城市氛围图，非该景点实拍':'暂无实景照片')+'">'+(cityPhoto?'<img src="/cover/'+safe(cityPhoto)+'" alt="城市氛围图"><small>城市图</small>':'<span class="photo fallback-cover"></span><small>旅行配图</small>')+'</span>'
}
const photos=new Map();
async function fillPhotos(){
 for(const tile of document.querySelectorAll('.wiki-photo')){
  const name=tile.dataset.name;
  const item=items().find(x=>x.name===name);
  const sources=(item?.photos||[]).filter(url=>/^https:\/\//i.test(url));
  if(sources.length){
   const img=new Image();
   img.onload=()=>{tile.replaceChildren(img);tile.title=name+' · 地点配图'};
   img.onerror=()=>{if(sources.length)img.src=sources.shift()};
   img.alt=name;img.referrerPolicy='no-referrer';img.src=sources.shift();continue
  }
  if(!name||item?.type!=='attraction')continue;
  if(!photos.has(name)){
   const url='https://zh.wikipedia.org/w/api.php?'+new URLSearchParams({action:'query',format:'json',formatversion:'2',prop:'pageimages',pithumbsize:'320',redirects:'1',titles:name,origin:'*'});
   photos.set(name,fetch(url).then(r=>r.ok?r.json():null).then(data=>{
    const page=data?.query?.pages?.[0];
    return page&&!page.missing&&page.thumbnail?.source&&page.title===name?{src:page.thumbnail.source}:null
   }).catch(()=>null));
  }
  photos.get(name).then(photo=>{
   if(!photo||!tile.isConnected||tile.dataset.name!==name)return;
   const image=document.createElement('img');
   image.src=photo.src;image.alt=name+'的维基百科配图';image.loading='lazy';
   image.referrerPolicy='no-referrer';image.onerror=()=>image.remove();
   tile.replaceChildren(image);tile.title='图片来源：维基百科 · '+name;
  })
 }
}
function routeText(x){
 let r=x.route||{};const mode=x.display_mode!==undefined?x.display_mode:(modes[r.mode]||r.mode||'');return [mode,r.from?(r.overnight_access?'从前夜住宿':'从')+r.from:'',r.depart_at?'建议 '+r.depart_at+' 出发':'',r.minutes?'接驳约 '+r.minutes+' 分钟':'',r.driving_distance_m?'自驾约 '+Math.round(r.driving_distance_m/1000)+' 公里':r.dist||(r.distance_m?Math.round(r.distance_m)+' 米':''),r.summary||'',r.overnight_access?'酒店为参考出发点，实际退房寄存按本人安排':'',r.mode==='transit'&&r.walking_distance_m!=null&&Number.isFinite(Number(r.walking_distance_m))?'公交接驳步行约 '+Math.round(r.walking_distance_m)+' 米':''].filter(Boolean).filter((v,i,a)=>a.indexOf(v)===i).join(' · ')
}
const hasCoord=x=>x&&x.lat!=null&&x.lng!=null&&x.lat!==''&&x.lng!==''&&Number.isFinite(Number(x.lat))&&Number.isFinite(Number(x.lng))&&Math.abs(Number(x.lat))<=90&&Math.abs(Number(x.lng))<=180;
function safeMapLink(link){try{const u=new URL(link.url);return u.protocol==='https:'&&['uri.amap.com','www.amap.com','www.google.com','map.baidu.com'].includes(u.hostname)}catch{return false}}
function mapURL(x){
 const link=(x.navigation?.links||[]).find(v=>safeMapLink(v)&&(v.kind==='marker'||v.kind==='search'));if(link)return link.url;
 const q=encodeURIComponent((x.query_city||plan.city)+' '+x.name+' '+(x.address||''));
 return plan.abroad?'https://www.google.com/maps/search/?api=1&query='+q:'https://www.amap.com/search?query='+q;
}
let mapTarget=null;
function openMap(x=selected()){
 if(!x)return;
 mapTarget=x;
 const ctx=x.navigation||{},point=ctx.point,known=(ctx.links||[]).filter(link=>safeMapLink(link)&&(!plan.localEdited||['marker','search'].includes(link.kind)));
 const q=encodeURIComponent((x.query_city||plan.city)+' '+x.name+' '+(x.address||''));
 const links=known.length?known:[{label:'按名称／地址搜索（点位未确认）',url:mapURL(x),kind:'search'}];
 const primary=links.find(l=>l.kind==='marker')||links[0];
 const others=links.filter(l=>l!==primary);
 const location=point?'<p class="map-source"><b>'+safe(point.name)+'</b><small>原件地图点位 · '+safe(point.coordinate_system==='GCJ-02'?'高德坐标系':'WGS84 全球坐标')+'</small></p>':'';
 const directionNote=plan.localEdited?'本次有手动改动，只显示原地点位或名称搜索，不沿用未经复核的接驳。':ctx.note||'地图中按实际地址确认点位和出行方式；未取得精确坐标时不声称已确认。';
 modal('前往「'+safe(point?.name||x.name)+'」',location+'<p>'+safe(x.address||point?.address||point?.name||x.name)+'</p><p class="map-note">'+safe(directionNote)+'</p>'+
 `<div class="mapchoices"><a class="cta wide" target="_blank" rel="noopener noreferrer" href="${safe(primary.url)}">${safe(primary.label)} ↗</a>${others.map(l=>'<a class="plain wide" target="_blank" rel="noopener noreferrer" href="'+safe(l.url)+'">'+safe(l.label)+' ↗</a>').join('')}<details><summary>其他地图搜索 · 非已核定位</summary><div class="mapchoices"><a class="plain" target="_blank" rel="noopener noreferrer" href="https://map.baidu.com/search/${safe(q)}">百度地图 ↗</a><a class="plain" target="_blank" rel="noopener noreferrer" href="https://www.google.com/maps/search/?api=1&query=${safe(q)}">Google 地图 ↗</a></div></details></div>`+b('copyPlace','复制地点与地址','plain wide'));
}

function journalPhoto(d){
 const pick=d.items.find(x=>x.type==='attraction'&&(x.photos||[]).some(u=>/^https:\/\//i.test(u)));
 const url=pick?.photos?.find(u=>/^https:\/\//i.test(u));
 if(url)return '<figure class="journal-day-photo"><img src="'+safe(url)+'" alt="'+safe(pick.name)+'" referrerpolicy="no-referrer" onerror="this.closest(\'figure\').classList.add(\'pj-missing\');this.remove()"><figcaption>地点配图 · '+safe(pick.name)+'</figcaption></figure>';
 const art=d.items.find(x=>x.art!=null),k=idx();
 if(plan.demo&&art&&k>=0&&k<=2){const pos=[38.7,53.3,68.9,83.9][art.art]||38.7;return '<figure class="journal-day-photo"><div class="pj-demo-photo pj-art'+k+'" style="--day-pos:'+pos+'%"></div><figcaption>城市样册 · 氛围图（非地点实拍）</figcaption></figure>'}
 return '<div class="journal-day-photo journal-empty"><span>DAY / FIELD NOTES</span><small>本日暂无地点实拍</small></div>'
}
function usablePhoto(v){return typeof v==='string'&&(/^(?:https:\/\/|data:image\/jpeg;base64,|\/api\/photo\?reference=)/i.test(v))}
function exportPrepPlan(includePrivate=false){
 if(includePrivate||!plan.preparation)return plan;
 const q={...plan.preparation,private_hidden:true,done:0,tasks:plan.preparation.tasks.map(t=>({...t,done:false}))};return {...plan,prepChecked:{},preparation:q};
}
function journalMarkup(includePrivate=false){
 const seen=new Set();
 function placePhoto(x){
  const u=(x.photo_checked?[x.journal_photo]:(x.photos||[])).find(v=>usablePhoto(v)&&!seen.has(x.photo_key||v));
  if(!u)return '';seen.add(x.photo_key||u);
  return '<figure class="pj-place-photo"><img src="'+safe(u)+'" alt="'+safe(x.name)+'" referrerpolicy="no-referrer">'+(x.photo_credit?'<figcaption>'+safe(x.photo_credit)+(x.photo_source?' · '+external(x.photo_source,'图片来源'):'')+'</figcaption>':'')+'</figure>';
 }
 const t=total(plan),a=tripAudit(plan),sum=budgetSummary(plan,t),cover=plan.days[0],headline=plan.route_title||plan.city;
 const rows=(xs,quality=false)=>xs.filter(x=>!accountingOnly(x)).map(x=>'<div class="pj-row"><time>'+safe((x.start||'时间待定')+(x.end?'–'+x.end:''))+'</time><div><small>'+safe(kindLabel(x))+'</small><h3>'+safe(x.name)+'</h3><p>'+safe([x.address,officialAddressText(x),routeText(x),x.open_time?'开放 '+x.open_time:'',x.note,includePrivate&&x.reserved?'已自行标记预约':x.needs_booking?'按计划日期查看预约条件':''].filter(Boolean).join(' · '))+'</p>'+(quality?hotelQualityText(x):'')+placePhoto(x)+'</div><span>'+safe(priceText(x))+'</span></div>').join('');
 const days=plan.days.map((d,i)=>'<section class="pj-page"><div class="pj-kicker">DAY '+pad(i+1)+' / THE ROUTE</div><h2>'+safe(d.title||('第 '+(i+1)+' 天 · '+plan.city))+'</h2><p>'+safe(d.date)+(d.note?' · '+safe(d.note):'')+'</p>'+(plan.demo?journalPhoto(d):'')+rows(d.items)+'</section>').join('');
 const stays=a.lodging.flatMap(d=>d.items).length?a.lodging.map(({day,items})=>items.length?'<h3>'+safe(plan.days[day].date)+' · 入住</h3>'+rows(items,true):'<p class="pj-note">该晚住宿缺少具体门店</p>').join(''):'';
 const costs=plan.days.map((d,i)=>'<h3>DAY '+pad(i+1)+' · '+safe(d.date)+'</h3><div class="pj-cost-list">'+[...d.items,...(d.extra||[])].map(x=>'<div><span>'+safe(x.name)+'</span><strong>'+safe(priceText(x))+'</strong></div>').join('')+'</div>').join('');
 const pending=t.unknown?' · '+t.unknown+' 项价格待核实':'';
 const lodgingSection=(stays||a.nights)?'<section class="pj-page"><p class="pj-kicker">02 / STAYS</p><h2>住宿</h2><p>'+(a.lodging.flatMap(d=>d.items).some(x=>x.user_confirmed_hotel)?'本人确认房费 · 随风未核订单或库存':'每晚单独查看 · 不代表已完成预订')+'</p>'+stays+'</section>':'';
 const caption=plan.release_checked&&!plan.localEdited&&plan.formal_budget?plan.formal_budget.caption:'参考金额，实际消费以预订及现场价格为准';
 return '<article class="pj-cover"><p class="pj-kicker"><span class="pj-edition-seal" role="img" aria-label="随风私人旅行版记"></span> SUIFENG / PRIVATE TRAVEL JOURNAL'+(plan.edition_id?' &nbsp; / &nbsp; '+safe(plan.edition_id):'')+'</p><h1>'+safe(headline)+'</h1><p>'+safe(headline!==plan.city?plan.city+' · ':'')+'你的私人旅行杂志</p><p>'+safe(plan.date_label||'计划出发日期')+' '+safe(plan.start)+' · '+plan.days.length+' 天 / '+safe(plan.people)+' 人</p>'+(plan.demo?journalPhoto(cover):editorialMarkup('pj-editorial-cover'))+'<p>'+safe(plan.demo?'城市样册 · 地点与费用为示意':'参考行程 · 非已预订订单')+'</p><h2>'+safe(sum.amount)+'</h2><p>'+safe(sum.description+pending)+' · '+safe(caption)+'</p></article>'+days+lodgingSection+'<section class="pj-page"><p class="pj-kicker">03 / EXPENSES</p><h2>费用手账</h2><h3>'+safe(sum.amount)+'</h3><p>'+safe(sum.description+pending)+'</p>'+costs+'</section><section class="pj-page"><p class="pj-kicker">04 / FIELD GUIDE</p><h2>出发前的攻略</h2>'+[...(plan.tips||[]),...prepTaskPrintLines(exportPrepPlan(includePrivate))].map(s=>'<p class="pj-note">'+safe(s)+'</p>').join('')+'<p class="pj-note">按实际公告、订单和出行日期确认交通、天气与营业条件。</p></section>';
}
async function printJournal(includePrivate=false){
 sheet.close();const el=document.createElement('div');el.className='printout private-journal';el.innerHTML=journalMarkup(includePrivate);document.body.append(el);
 const loaded=await Promise.race([Promise.all([...el.querySelectorAll('img')].map(async img=>{try{await img.decode();return Math.max(img.naturalWidth,img.naturalHeight)>=900&&Math.min(img.naturalWidth,img.naturalHeight)>=360}catch{return false}})),new Promise(r=>setTimeout(()=>r(null),12000))]);
 if(!plan.demo&&(!loaded||loaded.some(ok=>!ok))){el.remove();say('照片未完整加载，暂不出稿。请联网后重试。');return}
 window.addEventListener('afterprint',()=>el.remove(),{once:true});window.print()
}

function editorialMarkup(kind='formal-cover-art'){
 const c=!plan.localEdited&&plan.release_checked?plan.editorial_cover:null;
 if(!c||!usablePhoto(c.url)||!c.caption||!c.source)return '';
 return '<figure class="'+kind+'"><img src="'+safe(c.url)+'" alt="'+safe(c.caption)+'" referrerpolicy="no-referrer" onerror="this.closest(\'figure\').remove()"><figcaption>'+safe(c.caption)+' · '+external(c.source,'原图与许可')+'</figcaption></figure>';
}
function formalPoster(){
 const stops=Array.from(new Set(plan.days.flatMap(d=>d.items.filter(x=>x.type==='attraction').map(x=>x.name))));const signature=plan.route_title||stops.slice(0,3).join(' · ')+(stops.length>3?' 等':'');
 const edition=plan.release_checked&&!plan.localEdited?plan.edition_id:'参考旅行副本';
 return '<aside class="poster formal-poster"><header class="formal-poster-head">'+logo+'<span class="formal-edition-seal" role="img" aria-label="随风私人旅行版记"></span><div class="formal-index">PRIVATE EDITION<br><strong>'+safe(edition||'')+'</strong></div></header><div class="formal-poster-content"><div class="formal-cover-copy"><div class="formal-cover-kicker">你的私人旅行杂志</div><h2>'+safe(plan.cover_title||String(plan.city||'').replace(/市$/,''))+'</h2>'+(signature?'<p class="formal-cover-route">'+safe(signature)+'</p>':'')+'</div>'+editorialMarkup()+'</div><footer class="formal-poster-footer"><small>'+safe(plan.date_label||'计划出发日期')+' · '+safe(plan.start)+(plan.cover_title&&plan.cover_title!==String(plan.city).replace(/市$/,'')?' · 起止 '+safe(plan.city):'')+'</small><strong>'+plan.days.length+' 天 <i></i> '+safe(plan.people)+' 人</strong><small>TRAVEL JOURNAL / SUIFENG</small></footer></aside>';
}
function fitModal(){
 if(!plan?.fit?.available||plan.localEdited||plan.demo)return;
 const report=plan.fit;
 modal('你的要求，如何落实','<div class="kicker">MADE FOR YOU / 需求落实证据</div><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:2px 20px">'+
 report.rows.map(r=>'<article class="prep-task-row"><small class="muted">'+safe(r.label)+' · '+safe(({supported:'计划校验',reference:'参考依据',limited:'证据有限'})[r.tone]||'参考依据')+'</small><h3>'+safe(r.primary)+'</h3><p>'+safe(r.detail)+'</p>'+(r.links||[]).map(x=>external(x.url,safe(x.label))).join(' · ')+'</article>').join('')+'</div><p class="small">'+safe(report.notice)+'</p>');
}
function trip(){
 const k=idx(),c=cities[k],d=D(),x=selected(),rt=x?.route||{},sample=!!plan.demo;
 const scheduled=items().filter(it=>!accountingOnly(it)),doneAll=scheduled.length>0&&scheduled.every(it=>it.done);
 const physical=x&&((x.navigation?.links||[]).length||['attraction','hotel','accommodation','food','meal','restaurant','shopping'].includes(x.type)||hasCoord(x)||x.address)&&!x.long_haul;
 const guide=x?(x.self_arranged_meal?'自主用餐 · 地点和餐食由本人落实':x.type==='rest'&&!rt.minutes?'独立休息 · 不另计接驳':x.long_haul?routeText(x)+' · 班次参考':!rt.minutes&&!rt.from?('计划开始 '+(x.start||'')+' · 当前位置接驳按实际情况'):routeText(x)):'';

 const navbox=x?`<div><div class="kicker inline">${icon('fly',19)} ${doneAll?'今日活动已完成':x.done?'已去过':active===firstStop()?'下一站':'选中站点'} &nbsp; / &nbsp; ${safe(x.start)}</div>
 <h2 class="next-headline">${safe(x.name)}</h2>${rt.minutes?'<span class="duration">'+safe(rt.minutes)+'<span>分钟</span></span> ':''}
 <div class="guide">${safe(guide)}</div></div>
 ${sample&&x.art===1?'<div class="mapart"><small>路线示意</small></div>':'<div class="onroute"><small>'+safe(x.self_arranged_meal?'自主用餐':x.type==='rest'&&!physical?'独立休息':x.long_haul?'跨城交通':rt.from||'目的地')+'</small><b>'+safe(x.type==='rest'&&!physical?x.start+' – '+x.end:x.address||(x.long_haul?'班次与参考价格见详情':plan.city+' · '+x.name))+'</b><small>'+safe(x.self_arranged_meal?'不推荐餐厅 · 非食品安全保证':x.type==='rest'&&!physical?'无需新增接驳':rt.summary||({amap:'高德地图参考',tencent:'腾讯地图参考',geoapify:'Geoapify 地图参考',osm:'OSM 地图参考'})[rt.provider]||rt.provider||(sample?'样册示意':x.long_haul?'按参考班次安排':'按当前位置前往'))+'</small></div>'}
 <div class="nextactions">${x.long_haul?b('stop:'+active,'查看班次参考','cta wide'):physical?b('map','打开地图 '+icon('arrow'),'cta wide'):b('stop:'+active,'查看安排','cta wide')}${doneAll?'':b('adjust',plan.demo?'晚点了':'调整时间','mobile plain')}</div>`:'<p>当天暂无站点，试试其他日期。</p>';
 view('trip',`<section class="journey screen c${k}">${sample?poster(k,plan.city,c.title):formalPoster()}
 <section class="agenda"><div class="bar between">${b(choices.length>1?'compare':'mine',icon('back')+(choices.length>1?'方案对比':'我的行程'),'inline')}<div class="row">${ib('save','save','存到我的行程')}${ib('export','print','导出与分享')}</div></div>
 <div class="days">${plan.days.map((z,i)=>b('day:'+i,safe(short(z.date)),day===i?'on':'')).join('')}</div>
 <div class="summary">${plan.route_title?'<p class="route-edition">'+safe(plan.route_title)+'</p>':''}<span class="reading-day">DAY ${pad(day+1)} / 第 ${day+1} 天</span><h1>${safe(d.title||plan.city)}</h1>
 <p class="muted">${safe(plan.people)} 人 &nbsp; / &nbsp; ${scheduled.length} 项安排 &nbsp; / &nbsp; ${safe(plan.source)}${sample?' · 未核价':''} ${plan.edition_id?'<small class="edition-chip">'+safe(plan.edition_id)+'</small>':''} ${b('prep','查看行前总览 →','red')}${!sample&&plan.fit?.available&&!plan.localEdited?b('fit','需求落实 ↗','red'):''}${plan.route_atlas&&!plan.localEdited?b('atlas','自驾总览 ↗','red'):''} ${!sample&&plan.release_checked?b('weather','刷新当天预报','red')+b('safety','应急索引','red'):''} ${plan.issues?.length?b('tips','有 '+plan.issues.length+' 条提醒','red'):''}</p></div>
 ${plan.variant_report?.accepted===1?variantNotice(plan.variant_report):''}${!plan.demo&&plan.release_checked?'<div class="visit-status">'+(plan.visit_progress?'本机自行完成 '+plan.visit_progress.completed+' / '+plan.visit_progress.total+' 项':plan.visit_warning?safe(plan.visit_warning):'自行完成进度 · 待本机同步')+(plan.legacy_visits?.length?'<small>旧浏览器完成标记未自动写入；请逐站重新确认。</small>':'')+'</div>':''}${plan.demo?journalPhoto(d):''}<div class="stops">${items().map((it,i)=>accountingOnly(it)?'':b('stop:'+i,`<time>${safe(it.start||'—')}</time><span class="dot"><i>${it.done?icon('check',14):''}</i></span>${imageOf(it)}<span class="legend"><b>${safe(it.name)} ${isFixed(it)?icon('lock',14):''}</b><small>${it.done?'已完成':i===active?'查看详情 ↗':safe(kindLabel(it))}</small></span>`,'stop '+(i===active?'active ':'')+(it.done?'done ':'')+(!it.journal_photo&&(it.photo_checked||!(it.photos||[]).length)&&(!sample||it.art==null)?'no-place-photo':''))).join('')}</div>
 <div class="bottom">${doneAll?'':b('adjust',icon('clock')+'调整时间','inline')}${x&&!isFixed(x)&&!x.self_arranged_meal?b('swap',icon('swap')+'换一站','inline'):''}${past?ib('undo','undo','撤销上次修改'):''}</div></section>
 <aside class="next">${navbox}<div class="tools">${b('trip',icon('clock',27)+'行程','mobile')}${[['hotel','hotel','住宿'],['food','food','餐食'],['cost','cost','费用'],['prep','book','准备']].filter(([a])=>a!=='hotel'||plan.days.length>1).map(([a,ic,label])=>b(a,icon(ic,27)+label)).join('')}</div></aside></section>`);
 const tabs=$('.days');if(tabs.querySelector('.on'))tabs.scrollLeft=Math.max(0,tabs.querySelector('.on').offsetLeft-tabs.offsetLeft-tabs.clientWidth/2+38)
 fillPhotos()
}
async function safetyCard(){
 const p=plan,d=day;if(!live||!p.source_ref||p.localEdited||!p.release_checked){modal('随身应急索引','<p>仅本机正式原件提供保存的计划地址，不猜报位置。</p>');return}
 modal('第 '+(d+1)+' 天 · 随身应急索引','<div id="safetyCard" aria-live="polite"><p>正在读取正式原件地点…</p></div>');const target=$('#safetyCard');
 try{const q=await api('safety_card',{reference:p.source_ref,day:d+1});if(!target.isConnected||plan!==p||day!==d)return;
 target.innerHTML='<div class="kicker">TRAVEL SAFETY / '+safe(q.date)+' · '+safe(q.edition)+'</div>'+(q.numbers.length?'<div class="safety-numbers">'+q.numbers.map(x=>'<div><b>'+safe(x.number)+'</b><small>'+safe(x.label)+'</small></div>').join('')+'</div>':'')+'<p class="small">'+safe(q.scope_note)+'</p><p class="hint">'+safe(q.location_note)+'</p>'+(q.anchors.length?q.anchors.map(x=>'<div class="safety-anchor"><small>'+safe(x.kind)+' · '+safe(x.time)+'</small><b>'+safe(x.name)+'</b><span>'+safe(x.address)+'</span><small>'+safe(x.coordinates)+'</small></div>').join(''):'<p>当日未保留可用的正式地址坐标；不要猜报位置。</p>')+(q.sources.length?'<p class="small">来源核对 '+safe(q.source_checked)+'</p><p>'+q.sources.map(x=>external(x.url,safe(x.label))).join(' · ')+'</p>':'');}
 catch(err){if(target.isConnected)target.innerHTML='<p class="hint">'+safe(err.message)+'</p>'}
}
async function refreshWeather(){
 const p=plan,d=day,ref=p.source_ref;
 if(!live||!ref||p.localEdited||!p.release_checked){modal('需要正式原件','<p>只有本机已验行程才能按实际地点和日期查询预报，不使用城市中心或今日天气替代。</p>'+b('close','保留原手册','cta wide'));return}
 modal('第 '+(d+1)+' 天 · 当地预报','<p>按本日实际已验地点查询日预报，不读取当前位置、不自动调整路线、不代表预警、路况或预约。</p><div id="weatherReport" aria-live="polite"><p>正在读取实际地点预报…</p></div>');
 const target=$('#weatherReport');
 try{const q=await api('weather_refresh',{reference:ref,day:d+1});if(!target.isConnected||plan!==p||day!==d)return;target.innerHTML=`<div class="kicker">${safe(q.source)} / ${safe(q.date)}</div><p class="small">本次检查时刻 ${safe(q.queried_at_utc)} UTC · 非气象预警发布时间</p><p class="small">${safe(q.note)}</p>${q.points.length?q.points.map(weatherPoint).join(''):'<div class="hint">当天没有可用的已验代表地点，不猜测天气。</div>'}${q.unqueried.length?'<details><summary>未查询地点及原因</summary>'+q.unqueried.map(x=>'<p class="small">'+safe(x.name)+' · '+safe(x.reason)+'</p>').join('')+'</details>':''}<p>${external(q.source_url,'日预报来源与口径')}</p><p class="small">如需调整，返回当天行程使用「调整时间」或已验证「换一站」。随风不会自动改变路线、订单或价格。</p>`;}
 catch(err){if(target.isConnected)target.innerHTML='<div class="hint">'+safe(err.message)+'</div><p class="small">原计划未修改。</p>'}
}
function weatherPoint(x){
 const temp=x.min_temp!=null&&x.max_temp!=null?x.min_temp+' 至 '+x.max_temp+' °C':x.min_temp!=null?'最低 '+x.min_temp+' °C':x.max_temp!=null?'最高 '+x.max_temp+' °C':'未提供';
 return `<article class="weather-point"><h3>${safe(x.name)}</h3><small>${safe(x.region)} · ${safe(x.timezone)} · WGS-84 ${safe(Number(x.lng).toFixed(5))}, ${safe(Number(x.lat).toFixed(5))}</small>${x.covered.length>1?'<small>同片区参考 · '+safe(x.covered.join('、'))+'</small>':''}<small>当地请求时刻 ${safe(x.query_time||'未请求')} · 可请求至 ${safe(x.horizon_end||'未知')}</small>${x.status==='forecast'?`<div class="weather-data"><div><small>${safe(x.phenomenon||'天气现象未提供')}</small><strong>${safe(temp)}</strong></div><div><small>全天降水概率最大值</small><strong>${x.precip_probability_max==null?'未提供':safe(x.precip_probability_max+'%')}</strong></div></div><small>来源返回 ${safe(x.returned_start||'')} – ${safe(x.returned_end||'')}</small>`:''}<p class="${x.status==='forecast'?'small':'hint'}">${safe(x.message)}</p>${(x.suggestions||[]).map(t=>'<p class="small">随身准备 · '+safe(t)+'</p>').join('')}${external(x.official_warning_url,'查看中央气象台官方预警（需联网）')}</article>`;
}
function atlasModal(){
 const a=plan.route_atlas;if(!a||plan.localEdited)return;
 const m=new Map(a.nodes.map(x=>[x.id,x])),n=(x)=>Number.isFinite(Number(x))?Number(x):0;
 const routes=a.edges.map(([i,j])=>{const x=m.get(i),y=m.get(j);return x&&y?'<line class="atlas-edge" x1="'+n(x.x)+'" y1="'+n(x.y)+'" x2="'+n(y.x)+'" y2="'+n(y.y)+'"/>':''}).join('');
 const leaders=a.nodes.filter(x=>x.label).map(x=>'<line class="atlas-lead" x1="'+n(x.draw_x)+'" y1="'+n(x.draw_y)+'" x2="'+n(x.label.lead_x)+'" y2="'+n(x.label.lead_y)+'"/>').join('');
 const offsets=a.nodes.filter(x=>x.x!==x.draw_x||x.y!==x.draw_y).map(x=>'<line class="atlas-lead" x1="'+n(x.x)+'" y1="'+n(x.y)+'" x2="'+n(x.draw_x)+'" y2="'+n(x.draw_y)+'"/><circle class="atlas-exact-dot" cx="'+n(x.x)+'" cy="'+n(x.y)+'" r="2.5"/>').join('');
 const marks=a.nodes.map(x=>x.kind==='terminal'?'<polygon class="atlas-terminal" points="'+[n(x.draw_x)+','+(n(x.draw_y)-13),(n(x.draw_x)+13)+','+n(x.draw_y),n(x.draw_x)+','+(n(x.draw_y)+13),(n(x.draw_x)-13)+','+n(x.draw_y)].join(' ')+'"/>':'<circle class="atlas-stay" cx="'+n(x.draw_x)+'" cy="'+n(x.draw_y)+'" r="11"/>'+(x.days.length>1?'<circle class="atlas-stay-inner" cx="'+n(x.draw_x)+'" cy="'+n(x.draw_y)+'" r="5"/>':'')).join('');
 const labels=a.nodes.filter(x=>x.label).map(({label:l})=>'<g><rect class="atlas-label-back" x="'+n(l.x)+'" y="'+n(l.y)+'" width="'+n(l.w)+'" height="'+n(l.h)+'" rx="4"/><text class="atlas-label" x="'+(n(l.x)+5)+'" y="'+(n(l.y)+24)+'">'+safe(l.text)+'</text></g>').join('');
 const grid=Array.from({length:4},(_,i)=>'<line x1="'+(i+1)*n(a.width)/5+'" y1="0" x2="'+(i+1)*n(a.width)/5+'" y2="'+n(a.height)+'"/><line x1="0" y1="'+(i+1)*n(a.height)/5+'" x2="'+n(a.width)+'" y2="'+(i+1)*n(a.height)/5+'"/>').join('');
 const map=a.nodes.length>=2?'<div class="atlas-map-tools"><small>住宿与航站区的方位示意</small><button class="linkbtn" data-a="atlasZoom" aria-pressed="false">放大图示 ↗</button></div><div class="atlas-map-wrap"><svg class="atlas-map" viewBox="0 0 '+n(a.width)+' '+n(a.height)+'" role="img" aria-label="已验住宿与航站区方位示意，非真实公路"><g class="atlas-grid">'+grid+'</g>'+routes+offsets+leaders+marks+labels+'<text class="atlas-label" x="18" y="34">N ↑</text></svg></div><div class="atlas-legend"><span>○ 计划住宿</span><span>◎ 同店多日</span><span>◇ 返程航站区</span><span>┄ 连续日序（非道路）</span></div>':'<p class="hint">现存原件精确锚点不足，保留下列已记录日程，不猜测位置。</p>';
 const km=a.drive_km??a.known_drive_km;const dt=a.drive_minutes,drive=dt!=null?Math.floor(dt/60)+'小时'+dt%60+'分':a.mixed_segments?a.mixed_segments+' 段混合接驳未拆独立驾驶分钟':'无完整驾驶时长';
 const rows=a.days.map(r=>{const x=r.anchor;return '<article class="atlas-day"><div class="atlas-day-top"><div><small>DAY '+pad(r.day)+' · '+safe(r.date)+'</small><h3>'+safe(r.title)+'</h3></div>'+b('atlasDay:'+(r.day-1),'看当天 ↗','linkbtn')+'</div><p class="atlas-drive">'+safe(r.drive_label)+'</p>'+(x?'<p><strong>'+safe(x.name)+'</strong></p><small>'+safe(x.note)+'</small><div>'+external(x.map_url,x.map_label)+'</div>':'<p class="small">没有保存精确锚点；请用当天已验地点详情。</p>')+'</article>'}).join('');
 modal('沿途一览 · 自驾参考','<div class="atlas-summary"><div><small>已记录驾车里程</small><strong>'+safe(km==null?'无独立记录':km+' km')+'</strong></div><div><small>独立驾驶时间</small><strong>'+safe(drive)+'</strong></div></div>'+map+'<p class="small">'+safe(a.note)+'</p>'+(a.missing_days.length?'<p class="hint">第 '+safe(a.missing_days.join('、'))+' 天无精确锚点，不猜测连接。</p>':'')+'<div class="atlas-days">'+rows+'</div>');
}
function isFixed(x){return x.locked||x.reserved||x.long_haul||x.gateway_action||x.roadtrip_anchor||['transport','hotel','accommodation'].includes(x.type)}
function officialAddressText(x){return x?.official_address&&x?.official_location_url&&(!x.address||!String(x.official_address).includes(String(x.address)))?'主管机关公开地址 · '+x.official_address+'（按实际地图点位与入口核对）':''}
function priceText(x){let [label,v]=price(x);return (v!=null&&v>0?money(v)+' · ':'')+label}
function external(s,label){try{let u=new URL(s);return ['http:','https:'].includes(u.protocol)?`<a target="_blank" rel="noopener noreferrer" href="${safe(u.href)}">${label} ↗</a>`:''}catch{return ''}}
function stop(i){
 active=i;let x=selected();trip();modal(x.name,`<div class="between"><b>${safe(x.start)}${x.end?' – '+safe(x.end):''} · ${kindLabel(x)}</b><span>${priceText(x)}</span></div>
 ${[x.address,officialAddressText(x),x.open_time,routeText(x),x.note,x.price_source,x.hotel_quality?.state!=='unavailable'?x.hotel_quality?.note:''].filter(Boolean).map(t=>'<p class="rule">'+safe(t)+'</p>').join('')}
 <div class="actions">${!plan.demo&&plan.release_checked&&!plan.localEdited&&x.type==='attraction'?b('openingRefresh','刷新公开营业时段','plain'):''} ${external(x.hotel_quality?.url===x.price_url?'':x.hotel_quality?.url,'住宿公开资料')} ${external(x.schedule_url,'班次参考')} ${external(x.booking_url,'办理入口')} ${external(x.opening_url,'开放信息')} ${external(x.venue_url||x.website,'店家或景点网站')} ${external(x.menu_url||x.menu,'菜单')} ${external(x.price_url,'价格来源')}</div>
 <div class="actions rule">${b('done',icon('check')+(x.done?'撤销完成':'标记完成'),'inline')}${x.type==='transport'||x.long_haul||x.gateway_action?'<small>固定交通安排</small>':b('lock',icon('lock')+(x.locked?'解除锁定':'锁定时间'),'inline')}${(x.needs_booking||['hotel','accommodation'].includes(x.type))?b('booking',x.reserved?'取消已订标记':'我已订好','inline'):''}${b('amount','填写费用','linkbtn')}</div>
 <div class="actions" style="margin-top:20px">${isFixed(x)||x.self_arranged_meal?'':b('swap','换一站','plain')}${!plan.demo&&plan.release_checked&&x.type==='attraction'&&!isFixed(x)&&!x.done&&x.cost_basis==='free'&&!x.needs_booking?b('skip','取消这站','plain'):''}${!plan.demo&&plan.release_checked&&['walking','driving','transit'].includes(x.route?.mode)&&!x.done&&!x.locked&&!x.reserved?b('modeSwitch','切换接驳','plain'):''}${!x.long_haul&&((x.navigation?.links||[]).length||hasCoord(x)||x.address||['attraction','hotel','food','shopping'].includes(x.type))?b('map','在地图中查看 ↗','cta'):''}</div>`)
}
async function openingRefresh(){
 const p=plan,stop=selected(),di=day,reference=p.source_ref;
 if(!live||!reference||!p.release_checked||p.localEdited||stop?.type!=='attraction'){say('请从本机正式原件选择真实景点。');return}
 modal('营业参考 · '+stop.name,'<p class="small">主动查询这一处景点的当前公开地图时段，不确认临时闭馆、余票或预约。原行程不变。</p><div id="openingResult" aria-live="polite"><p>正在核对原地点与最新条目…</p></div>');
 const target=$('#openingResult');
 try{const r=await api('opening_refresh',{reference,day:di+1,index:stop.source_index});if(!target.isConnected||plan!==p)return;
  const state=(r.status==='matches'?'常规时段匹配':r.status==='conflict'?'参考时段冲突':r.status==='notice'?'条目含关闭提示':r.status==='future'?'远期不作推断':r.status==='past'?'不回推历史实况':'没有可靠的新时段');
  target.innerHTML='<div class="opening-meta"><small>'+safe(r.name)+' · '+safe(r.region)+'</small><h3>'+safe(state)+'</h3><p>'+safe(r.date)+' · 计划 '+safe(r.scheduled)+'</p><small>'+safe(r.date_context)+' · '+(r.requested?'当地查询 ':'查看时刻（未请求地图） ')+'<span class="opening-clock">'+safe(r.queried_at.replace('T',' '))+'</span>'+'</small></div><div class="opening-compare"><div><small>原计划公开参考</small><strong>'+safe(r.original_hours||'未列时段')+'</strong></div><div><small>'+safe(r.provider||(r.requested?'本次未取得地图来源':'本次未请求地图'))+'</small><strong>'+safe(r.fresh_hours||(r.requested?'本次未取得新时段':'未请求新时段'))+'</strong></div></div><p class="'+(r.status==='conflict'||r.status==='notice'?'hint':'small')+'">'+safe(r.message)+'</p>'+(r.match_meters!=null?'<p class="small">同名/已知别名和精确点位匹配 · 与原位置相距 '+safe(r.match_meters)+' 米</p>':'')+((r.map_attempts||[]).length?'<p class="small">地图来源尝试：'+r.map_attempts.map(x=>safe(x.provider)+(x.ok?'：有返回':'：无可用返回')).join(' → ')+'</p>':'')+
   '<div class="opening-address"><small>原计划地图地址</small><p>'+safe(r.original_address||'无门牌记录')+'</p>'+(r.fresh_address&&r.fresh_address!==r.original_address?'<small>本次地图条目地址</small><p>'+safe(r.fresh_address)+'</p>':'')+(r.official_address?'<small>主管机关公开机构地址</small><p>'+safe(r.official_address)+'</p>':'')+(r.address_note?'<p class="hint">'+safe(r.address_note)+'</p>':'')+'</div><p>'+safe(r.suggestion)+'</p>'+(r.booking_note?'<p class="small">'+safe(r.booking_note)+'</p>':'')+'<div class="actions">'+external(r.map_url,'原地点精确地图')+external(r.official_location_url,'机构地址来源（非参观时段）')+external(r.opening_url,'场馆开放公告')+external(r.booking_url,'预约入口')+external(r.booking_source,'预约渠道声明')+external(r.source_website,'地图条目网站')+'</div><p class="small">'+safe(r.note)+'</p>';
 }catch(err){if(target.isConnected)target.innerHTML='<p class="hint">'+safe(err.message)+'</p><p class="small">原计划保留。</p>'}
}
function sameRef(a,b){return !!a&&!!b&&a.id===b.id&&a.fingerprint===b.fingerprint}
function save(notify=true){
 let list=[copy(plan),...saved.filter(x=>x.id!==plan.id&&(plan.localEdited||x.localEdited||!sameRef(x.source_ref,plan.source_ref)))].slice(0,20);
 if(write('saved',list)){saved.splice(0,saved.length,...list);if(notify)say('已存至这个浏览器的「我的行程」');return true}return false
}
function snapshot(){past=copy(plan)}
function updateCurrent(msg){plan.preparation=null;const i=choices.findIndex(p=>p.id===plan.id);if(i>=0)choices[i]=copy(plan);const savedOK=!saved.some(p=>p.id===plan.id)||save(false);trip();say(savedOK?msg:'当前改动已显示，但浏览器空间不足，尚未保存。')}
function commit(msg){plan.localEdited=true;updateCurrent(msg)}
function progressOnly(msg){updateCurrent(msg)}
function visitAvailable(){return live&&!plan?.demo&&!!plan?.source_ref&&!plan.localEdited&&plan.release_checked}
function overlayVisits(q){
 plan.visit_progress=q;plan.visit_warning='';for(const d of plan.days)for(const x of d.items){delete x.done;delete x.visit_id}
 for(const r of q.stops||[]){const x=plan.days[r.day-1]?.items[r.index];if(x&&x.name===r.name&&x.start===r.start&&x.end===r.end){x.visit_id=r.id;x.done=r.done===true}}
}
async function refreshVisits(){
 if(!visitAvailable())return;const p=plan,ref=p.source_ref;
 const legacy=p.days.flatMap((d,di)=>d.items.filter(x=>x.done&&!x.visit_id).map(x=>({day:di+1,name:x.name,start:x.start,end:x.end})));
 if(legacy.length)p.legacy_visits=legacy;
 // A cached browser snapshot cannot prove today's cross-interface state.
 p.visit_progress=null;for(const d of p.days)for(const x of d.items){delete x.done;delete x.visit_id}
 try{const q=await api('visit_read',{reference:ref});if(plan!==p)return;overlayVisits(q);active=firstStop();if(page==='trip'&&!sheet.open)trip();if(saved.some(x=>x.id===p.id))save(false)}
 catch(err){if(plan===p){p.visit_warning=err.message;if(page==='trip'&&!sheet.open)trip()}}
}
async function markVisit(){
 const p=plan,x=selected(),ref=p.source_ref,stop=x?.visit_id,markedDay=day+1;
 if(!visitAvailable()||!stop){say('本机正式进度尚未核对，不能把浏览器缓存当成已完成。请重新打开正式原件。');return}
 try{const q=await api('visit_mark',{reference:ref,stop,done:!x.done});if(plan!==p)return;overlayVisits(q);if(p.legacy_visits)p.legacy_visits=p.legacy_visits.filter(r=>!(r.day===markedDay&&r.name===x.name&&r.start===x.start&&r.end===x.end));active=firstStop();sheet.close();progressOnly(x.done?'已记录自行完成':'已撤销完成标记')}
 catch(err){say(err.message)}
}

function ledgerAvailable(){return live&&plan?.source_ref&&!plan.localEdited&&plan.release_checked}
function expenseCategory(x){return x?.self_arranged_meal?'餐饮':({food:'餐饮',meal:'餐饮',restaurant:'餐饮',transport:'交通',hotel:'住宿',accommodation:'住宿',attraction:'景点',shopping:'购物'})[x?.type]||'其他'}
async function formalCosts(){
 const p=plan,t=total(p),summary=budgetSummary(p,t);
 modal('费用手册',`<div class="ledger-reference"><div class="kicker">REFERENCE / 规划费用</div><div class="between"><h3>${safe(summary.amount)}</h3><small>${p.budget?'总预算上限 '+money(p.budget):'未设总预算'}</small></div><p class="small">以下是正式手册参考费用，不代表已付款。实际消费独立记录，默认不写入分享或下载的手册。</p></div><div id="actualLedger" aria-live="polite"><p class="small">正在读取本机私人消费账本…</p></div><details><summary>查看原计划费用（不修改）</summary>${p.days.map((d,n)=>'<h3>第 '+(n+1)+' 天</h3>'+d.items.map((x,i)=>`<div class="between rule"><span>${safe(x.name)}</span><span>${priceText(x)}</span></div>`).join('')).join('')}</details>`);
 const target=$('#actualLedger');
 if(!ledgerAvailable()){target.innerHTML='<div class="hint">本机正式原件不可用，无法记录实际消费。请从旅行书架打开正式原件；不会改写参考价。</div>';return}
 try{const q=await api('ledger_read',{reference:p.source_ref});if(!target.isConnected||plan!==p)return;target.innerHTML=ledgerMarkup(q);target.querySelectorAll('[data-expense-delete]').forEach(bt=>bt.onclick=()=>expenseDelete(q.entries.find(r=>r.id===bt.dataset.expenseDelete),p));target.querySelector('#expenseAdd').onclick=()=>expenseForm();target.querySelectorAll('[data-expense-split]').forEach(bt=>bt.onclick=()=>expenseSplit(q.entries.find(r=>r.id===bt.dataset.expenseSplit),q.group,p));}
 catch(err){if(target.isConnected)target.innerHTML='<div class="hint">'+safe(err.message)+'</div>'}
}
const centsMoney=n=>'¥'+(Number(n)/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
function groupExpenseMarkup(g){if(!g)return '';return '<details class="ledger-split-summary"><summary>同行实际消费分摊 · 本机核对</summary><p class="small">只统计明确分配的实际账目；未分配不纳入。分币余数按编号从小到大补1分；不代表真实债务、实际转账或结清，不写入分享。</p><p><b>已分摊 '+safe(g.allocated_count)+' 笔 · '+centsMoney(g.allocated_cents)+'</b><br><small>未分配 '+safe(g.unallocated_count)+' 笔 · '+centsMoney(g.unallocated_cents)+'</small></p><div class="ledger-group-grid"><span>同行者</span><span>录入垫付</span><span>分摊份额</span><span>垫付减份额</span>'+g.members.map(v=>'<b>同行者 '+safe(v.member)+'</b><span>'+centsMoney(v.paid_cents)+'</span><span>'+centsMoney(v.share_cents)+'</span><span>'+(v.net_cents>0?'+':'')+centsMoney(v.net_cents)+'</span>').join('')+'</div></details>'}
function ledgerMarkup(q){
 return `<section class="ledger-actual"><div class="kicker">ACTUAL / 我的实际消费 · ${safe(q.edition)}</div><div class="between"><h3>${money(q.recorded_total)}</h3><small>${q.entries.length} 笔自行录入</small></div><p class="small">此版本私人消费，不读取账户、不支付，不自动合并其他修订版。</p>${q.budget_cap?'<p class="small">预算上限减已记录支出 '+money(q.unrecorded_cap)+'；未记录消费不在其中，不代表实际余额。</p>':''}${q.unrecorded_cap!==null&&q.unrecorded_cap<0?'<p class="hint">已记录的支出超过预算上限，原计划未修改。</p>':''}<button class="cta wide" id="expenseAdd">＋ 记入实际消费</button>${groupExpenseMarkup(q.group)}${q.entries.length?q.entries.map(r=>`<article class="ledger-entry"><div><b>${safe(r.label)}</b><small>${safe(r.date)} · ${safe(r.category)}</small>${q.group?'<small>'+(r.split?'同行者 '+safe(r.split.payer)+' 垫付 · '+safe(r.split.participants.length)+' 人均分':'尚未分配')+'</small>':''}</div><strong>${money(r.amount)}</strong>${q.group?'<button type="button" class="plain" data-expense-split="'+safe(r.id)+'">分摊</button>':''}<button type="button" class="plain" data-expense-delete="${safe(r.id)}" aria-label="移除 ${safe(r.label)}">移除</button></article>`).join(''):'<p class="small">尚未自行记录消费，不等于尚未付款。</p>'}</section>`;
}
function expenseSplit(row,group,p){
 if(!row||!group)return;const split=row.split||{},members=Array.from({length:group.member_count},(_,i)=>i+1);
 modal('这笔实际消费如何分摊？',`<p>${safe(row.label)} · ${centsMoney(Math.round(row.amount*100))}</p><p class="small">匿名同行者编号；明确选择一个实际垫付人及实际参与均分的人。不付款、不代表债务或结清。</p><form id="expenseSplitForm"><label class="field">实际垫付人<select name="payer" required><option value="">请选择</option>${members.map(v=>'<option value="'+v+'" '+(v===split.payer?'selected':'')+'>同行者 '+v+'</option>').join('')}</select></label><fieldset><legend>这笔消费由哪些同行者均分</legend>${members.map(v=>'<label class="check"><input type="checkbox" name="participant" value="'+v+'" '+((split.participants||[]).includes(v)?'checked':'')+'>同行者 '+v+'</label>').join('')}</fieldset><button class="cta wide" type="submit">保存本笔分摊</button></form><button class="plain wide" id="clearExpenseSplit">清除分摊（保留消费）</button><button class="plain wide" id="cancelExpenseSplit">返回费用</button><div id="expenseStatus" aria-live="polite"></div>`);
 const f=$('#expenseSplitForm');async function save(payer,participants){const status=$('#expenseStatus');try{await api('ledger_split',{reference:p.source_ref,record_id:row.id,payer,participants});if(plan===p&&f.isConnected)formalCosts()}catch(err){status.textContent=err.message}}
 f.onsubmit=e=>{e.preventDefault();const selected=[...f.querySelectorAll('[name=participant]:checked')].map(x=>Number(x.value));if(!selected.length){$('#expenseStatus').textContent='请选择至少一个实际参与者。';return}save(Number(f.elements.payer.value),selected)};
 $('#clearExpenseSplit').onclick=()=>save(0,[]);$('#cancelExpenseSplit').onclick=()=>formalCosts();
}
function expenseForm(x){
 if(!ledgerAvailable()){modal('需要正式原件','<p>实际消费记录须绑定本机正式版本，不会修改手册参考费用。</p>'+b('close','保留原手册','cta wide'));return}
 const p=plan,ref=p.source_ref,category=expenseCategory(x),today=new Date();const localDay=[today.getFullYear(),String(today.getMonth()+1).padStart(2,'0'),String(today.getDate()).padStart(2,'0')].join('-');
 modal('记入实际消费',`<p>仅记录你自己确认的实际人民币支出，不修改正式参考预算，也不会触发支付。不要填卡号、支付凭据或订单号。</p><form id="expenseForm">${field('label','消费用途',x?.name||'','text','maxlength="60" required placeholder="例如：午餐、油费"')}<label class="field">消费分类<select name="category">${['餐饮','交通','住宿','景点','购物','其他'].map(c=>`<option ${c===category?'selected':''}>${c}</option>`).join('')}</select></label>${field('date','消费日期',localDay,'date','required min="2000-01-01" max="2100-12-31"')}${field('amount','实际金额（人民币）','','number','required min=".01" max="1000000" step=".01" placeholder="请输入实际支付金额"')}<p class="small">未自动填入原参考价；全组实际支出由你填写。</p><button type="submit" class="cta wide">保存实际消费</button></form><div id="expenseStatus" aria-live="polite"></div>`);
 const f=$('#expenseForm'),status=$('#expenseStatus');let id=crypto.randomUUID();
 f.onsubmit=async e=>{e.preventDefault();const bt=f.querySelector('button');bt.disabled=true;try{await api('ledger_add',{reference:ref,record_id:id,label:f.elements.label.value,category:f.elements.category.value,date:f.elements.date.value,amount:f.elements.amount.value});if(plan!==p||!f.isConnected)return;formalCosts()}catch(err){status.textContent=err.message}finally{bt.disabled=false}};
}
function expenseDelete(row,p){
 if(!row)return;
 modal('移除这笔实际消费？',`<p>${safe(row.label)} · ${money(row.amount)}</p><p>仅删除此版本的本机记录及它的分摊，不退款、不改原行程。</p><button type="button" class="cta wide" id="expenseConfirmDelete">确认移除</button><button type="button" class="plain wide" id="expenseCancelDelete">保留记录</button><div id="expenseStatus" aria-live="polite"></div>`);
 $('#expenseCancelDelete').onclick=()=>formalCosts();$('#expenseConfirmDelete').onclick=async e=>{e.target.disabled=true;try{await api('ledger_delete',{reference:p.source_ref,record_id:row.id,confirm:true});if(plan===p)formalCosts()}catch(err){$('#expenseStatus').textContent=err.message;e.target.disabled=false}};
}
function costs(){
 if(!plan.demo){formalCosts();return}
 const t=total(plan),limit=plan.budget,summary=budgetSummary(plan,t);
 modal('费用手册',`<small>${safe(plan.people)} 人 · 人民币</small><h3>${safe(summary.description)}</h3><div class="between"><span class="cost">${safe(summary.amount)}</span><span>${limit?'预算 '+money(limit):'未设预算'}</span></div>
 ${limit&&!summary.partial?'<div class="meter"><span style="width:'+Math.min(t.sum/limit*100,100)+'%"></span></div>':''}
 <p>来源价格与手动填写 ${money(t.known)}　估算 ${money(t.estimate)}</p>
 ${limit&&t.sum>limit?'<b class="red">当前明细超出预算 '+money(t.sum-limit)+'</b>':''}
 <div class="hint">${t.unknown?t.unknown+' 项待核实，不计入小计。':'已列明全部项目参考费用，不代表实际付款。'}${!t.all.some(x=>['hotel','accommodation'].includes(x.type))&&plan.days.length>1?'未含住宿。':''}${!t.all.some(x=>x.type==='transport')?'未单列交通费用。':''}点击条目可填写整组花费。</div>
 ${plan.days.map((d,n)=>'<h3>第 '+(n+1)+' 天</h3>'+[...d.items,...(d.extra||[])].map((x,i)=>b('amount:'+n+','+i,'<span>'+safe(x.name)+'</span><span class="red">'+priceText(x)+' ↗</span>','wide between rule')).join('')).join('')}${b('add','＋ 添加开支','wide plain')}`)
}
function amount(key){
 let [n,i]=key?key.split(',').map(Number):[day,active],x=[...plan.days[n].items,...(plan.days[n].extra||[])][i];
 if(!plan.demo){expenseForm(x);return}
 modal(x.name+' · 整组费用',`<form id="price">${field('value','人民币金额，留空恢复原值',x.manualCost?x.cost:'','number','step=".01" min="0" max="10000000" placeholder="0 表示免费"')}<button class="cta wide">保存</button></form>${i>=plan.days[n].items.length?b('deleteCost:'+n+','+(i-plan.days[n].items.length),'移除此笔开支','plain wide'):''}`);
 $('#price').onsubmit=e=>{e.preventDefault();let v=e.target.elements.value.value;snapshot();
 if(v!==''){if(!x.manualCost)x.manualCost={cost:x.cost??null,cost_basis:x.cost_basis||'',price_pending:!!x.price_pending,price_source:x.price_source||''};Object.assign(x,{cost:+v,cost_basis:+v?'confirmed':'free',price_pending:false,price_source:'手动填写'})}
 else if(x.manualCost){Object.assign(x,x.manualCost);delete x.manualCost}commit('费用已更新');costs()}
}

function projection(){
 const rows=copy(items()),changed=new Set();
 let extra=delay,failure='',notes=[],adjusted=[];
 for(let i=active;i<rows.length&&extra>0;i++){
  const x=rows[i],z=rows[i+1],a=tm(x.start),end=tm(x.end);
  if(isFixed(x)||x.done){failure='「'+x.name+'」时间固定，不能顺延。请选另一站或减少晚到时长。';break}
  if(!isFinite(a)||!isFinite(end)||end<=a){failure='「'+x.name+'」的起止时间不完整，无法安全顺延。';break}
  const start=a+extra;let finish=end+extra;
  if(z){
   let travel=Number(z.route?.minutes||z.route_minutes||0);
   if(!travel){travel=plan.demo?15:Math.max(0,tm(z.start)-end);notes.push(plan.demo?'样册的未查询路段按 15 分钟预留。':'未查到的路段保留原有间隔，实际用时待确认。')}
   const deadline=tm(z.start)-travel;
   if(!isFinite(deadline)){failure='下一站缺少时间，无法计算间隔。';break}
   if(finish>deadline&&(isFixed(z)||z.done)){
    if(deadline-start<Math.min(20,end-a)){failure='会赶不上「'+z.name+'」。原安排已保留，可以减少晚到时长，或跳过未锁定的景点。';break}
    finish=deadline;adjusted.push(x.name+'缩短 '+(end-a-(finish-start))+' 分钟')
   }
   extra=Math.max(0,finish-deadline)
  }
  if(finish>=1440){failure='顺延后会跨天，请调整当天安排。';break}
  x.start=clock(start);x.end=clock(finish);changed.add(i);
 }
 return {rows,changed,failure,notes:[...new Set(notes)],adjusted}
}
function adjust(){
 if(!plan.demo){verifiedAdjust();return}
 let k=idx(),p=projection();
 view('delay',`<div class="detail screen c${k}">${poster(k,plan.city,plan.demo?cities[k].title:'')}<div class="paper">
 <div class="bar between">${b('trip',icon('back')+'返回行程','inline')}${ib('trip','close','关闭')}</div>
 <div class="head"><div class="kicker">${safe(D().date)} / 第 ${day+1} 天</div><h1>${p.failure?'这次需要换个安排':'从这一站晚到 '+delay+' 分钟'}</h1>
 <p>${safe(p.failure||p.adjusted.join('，')||'保留原来的游玩时长，只顺延受影响的站点。')}</p></div>
 <div class="days">${[15,30,60].map(v=>b('delay:'+v,'晚 '+v+' 分钟',v===delay?'on':'')).join('')}</div>
 <div class="delayrow small"><span>地点</span><span>原计划</span><span>调整后</span><span>变化</span></div>
 ${items().map((x,i)=>{const changed=!p.failure&&p.changed.has(i);return '<div class="delayrow '+(changed?'changed':'')+'"><b>'+safe(x.name)+'</b><span>'+safe(x.start)+'</span><mark>'+safe(changed?p.rows[i].start:x.start)+'</mark><span>'+(changed?'+'+(tm(p.rows[i].start)-tm(x.start))+' 分钟':x.done?'已完成':isFixed(x)?'已锁定':'不变')+'</span></div>'}).join('')}
 <p class="small rule">${safe(p.notes.join(''))}时间调整不重新核价，营业和预约时段需复核。</p>
 <div class="actions rule">${b('trip','保留原计划','plain')}${p.failure?(canSkip()?b('skip','跳过当前站 →','cta'):''):b('apply','采用调整 '+icon('check'),'cta')}</div></div></div>`)
}
function verifiedAdjust(){
 const x=selected(),ref=plan.source_ref,k=idx();
 if(!live||!ref||plan.localEdited||!plan.release_checked){
  modal('需要本机正式原件','<p>这份页面副本没有可复用的正式来源，或已手动改动路线、费用。不会用原来时间的间隔猜测实时路程。</p><p>打开最新的正式行程或重新规划，再按实际到达时间调整。</p>'+b('close','保留原计划','cta wide'));return
 }
 const oldId=plan.id,oldDay=day,oldActive=active,sourceIndex=x.source_index;
 const earlier=items().slice(0,active).filter(it=>it.start&&it.end),fromPossible=!!(x.route?.from&&x.route?.provider&&x.route?.minutes);
 const defaultTime=clock(Math.min(1439,(isFinite(tm(x.start))?tm(x.start):720)+30));
 view('delay',`<div class="detail screen execution-page c${k}">${formalPoster()}<div class="paper">
 <div class="bar between">${b('trip',icon('back')+'返回行程','inline')}${ib('trip','close','关闭')}</div>
 <div class="head"><div class="kicker">${safe(D().date)} / 第 ${day+1} 天 · 实际执行</div><h1>按实际时间继续旅程</h1><p>从「${safe(x.name)}」起重新检查真实接驳、开放、固定安排、午休和全天限制。原手册不改动，预览通过才可采用。</p></div>
 <form id="verifiedDelay" class="execution-form">
 <label class="field">实际可开始时间<input type="time" name="ready" value="${safe(defaultTime)}" required></label>
 ${fromPossible?'<label class="check"><input type="checkbox" name="from_previous">我还没从上一站出发 · 按原实测接驳时长</label>':'<p class="small">填到达所选地点、能够开始的时间；不猜测实时路况。</p>'}
 ${earlier.length?'<label class="check"><input type="checkbox" name="prefix" required>确认前面的 '+earlier.length+' 项已完成或按原时刻保持固定</label>':''}
 <label class="check"><input type="checkbox" name="early">有空档时尽量提前后续活动（不缩短、不延后）</label>
 <label class="check"><input type="checkbox" name="shorten">如必要，允许缩短非必去景点的停留（不删除地点）</label>
 <p class="small">仅依据已测路线和已获营业参考，不是实时路况、余票或预约保证；如果不能满足限制会拒绝变更。</p>
 <button class="cta wide" type="submit">预览符合条件的新时间</button></form>
 <div id="verifiedPreview" role="status" aria-live="polite"></div></div></div>`);
 const f=$('#verifiedDelay'),out=$('#verifiedPreview');let token=null;
 f.oninput=()=>{token=null;out.innerHTML='';f.elements.shorten.disabled=f.elements.early.checked;if(f.elements.early.checked)f.elements.shorten.checked=false};
 f.onsubmit=async e=>{
  e.preventDefault();token=null;const btn=f.querySelector('button');btn.disabled=true;out.textContent='正在复核原行程和新时间…';
  const marks=items().map(it=>({index:it.source_index,done:it.done===true,locked:it.locked===true,reserved:it.reserved===true})).filter(it=>it.done||it.locked||it.reserved);
  const req={day:oldDay+1,index:sourceIndex,ready_at:f.elements.ready.value,from_previous:!!f.elements.from_previous?.checked,prefix_confirmed:!earlier.length||!!f.elements.prefix?.checked,allow_shorten:!!f.elements.shorten.checked,prefer_early:!!f.elements.early.checked,marks};
  try{
   const res=await api('execution_preview',{reference:ref,request:req});if(!f.isConnected||plan.id!==oldId)return;
   token=res.token;out.innerHTML=res.changes.length?'<h3>已通过 · '+res.changes.length+' 项时间变化</h3>'+res.changes.map(c=>'<div class="delayrow changed"><b>'+safe(c.name)+'</b><span>'+safe(c.old||'')+'</span><mark>'+safe(c.new)+'</mark><span>'+ (c.shortened?'缩短 '+c.shortened+' 分钟':'时刻更新')+'</span></div>').join('')+'<p class="small">已保留前序安排、固定预约、其他日程与费用。采用后生成独立修订版本。</p><button class="cta wide" id="adoptVerified">采用并保留原件</button>':(f.elements.early.checked?'<p class="hint">没有可安全提前的事项，保留原时间轴。</p>':'<p class="hint">原安排已经满足实际可开始时间，无需修改。</p>');
   if(token)$('#adoptVerified').onclick=async()=>{
    if(plan.id!==oldId||day!==oldDay||active!==oldActive||!token)return;
    const accept=$('#adoptVerified');accept.disabled=true;
    try{
     const response=await api('execution_apply',{reference:ref,token});if(!f.isConnected||plan.id!==oldId)return;
     adoptFormal(response.plan,'行中修订',oldDay,oldActive);
    }catch(err){out.innerHTML='<p class="hint scope-hint">'+safe(err.message)+'</p>';token=null}
    finally{accept.disabled=false}
   };
   out.scrollIntoView({block:'nearest',behavior:'smooth'});
  }catch(err){if(f.isConnected){out.innerHTML='<p class="hint scope-hint">'+safe(err.message)+'</p><p class="small">原计划未改动，可改可开始时间或明确允许缩短非必去停留再试。</p>';out.scrollIntoView({block:'nearest',behavior:'smooth'})}}
  finally{btn.disabled=false}
 };
}

function adoptFormal(revised,kind,oldDay,oldActive){
 const prior=copy(plan);revised.id=crypto.randomUUID?.()||String(Date.now());revised.label=(prior.label||'我的路线')+' · '+kind;
 revised.days.forEach((d,di)=>d.items.forEach(it=>{const old=prior.days[di]?.items.find(v=>v.source_index===it.source_index&&v.name===it.name);if(old){if(old.locked)it.locked=true;if(old.reserved)it.reserved=true}}));
 const tasks=revised.preparation?.tasks||[],priorTasks=prior.preparation?.tasks||[];const meaning=t=>JSON.stringify([t.category,t.stage,t.title,t.when,t.due,t.detail,t.action,t.source_note,t.links]);const valid=new Set(tasks.filter(t=>priorTasks.some(o=>o.id===t.id&&meaning(o)===meaning(t))).map(t=>t.id));
 revised.prepChecked=Object.fromEntries(tasks.filter(t=>t.done).map(t=>[t.id,true]));
 if(!revised.preparation?.initialized)revised._legacyPrepPending=Array.from(new Set([...(prior._legacyPrepPending||[]),...Object.keys(prior.prepChecked||{})])).filter(id=>valid.has(id)&&!revised.prepChecked[id]);

 if(!saved.some(p=>p.id===prior.id))save(false);past=prior;plan=revised;day=oldDay;active=oldActive;const savedOK=save(false);trip();say(savedOK?'已采用修订，原版本保留在本机历史，可撤销。':'新版本已通过并保存至本机历史，但浏览器空间不足，未保存浏览器副本。');
}
function verifiedSwap(){
 const x=selected(),ref=plan.source_ref,oldId=plan.id,oldDay=day,oldActive=active;
 if(!live||!ref||plan.localEdited||!plan.release_checked||x.type!=='attraction'){
  modal('需要可复用的正式景点','<p>仅支持正式原件中的同城未完成、可选景点。不会手动猜测位置、价格或接驳。固定预约、交通、住宿及缺少正式来源的副本，请保留原计划或重新规划。</p>'+b('close','保留原计划','cta wide'));return;
 }
 modal('替换「'+x.name+'」',`<p>核实新景点、真实前后接驳、营业、票价及照片。保持游览时长、其他安排和原预算上限；无法满足就保留原计划。</p>
 <form id="verifiedSwap" class="execution-form"><label class="field">想去的同城景点（可留空）<input name="desired" maxlength="18" placeholder="例如：红山公园"></label>
 <label class="check"><input type="checkbox" name="indoor">只考虑已确认的室内景点</label>
 <label class="check"><input type="checkbox" name="budget_locked">不增加全程参考预算</label>
 <label class="check"><input type="checkbox" name="progress" required>确认这站尚未游览，前面的安排已完成或保持固定，并可按计划从原上一站出发</label>
 <p class="small">查找使用地图及公开来源，不保证现场天气、实时路况或余票。不代订。</p><button class="cta wide" type="submit">查找符合条件的替代景点</button></form><div id="swapOptions" aria-live="polite" role="status"></div>`);
 const f=$('#verifiedSwap'),out=$('#swapOptions');let generation=0;
 f.oninput=()=>{generation++;out.innerHTML=''};
 f.onsubmit=async e=>{
  e.preventDefault();const version=++generation,btn=f.querySelector('button');btn.disabled=true;out.textContent='正在核实实际路线、票价、时段和照片…';
  const marks=items().map(it=>({index:it.source_index,done:it.done===true,locked:it.locked===true,reserved:it.reserved===true})).filter(it=>it.done||it.locked||it.reserved);
  try{const res=await api('swap_preview',{reference:ref,request:{day:oldDay+1,index:x.source_index,desired:f.elements.desired.value,indoor:f.elements.indoor.checked,budget_locked:f.elements.budget_locked.checked,confirm_progress:f.elements.progress.checked,prefix_confirmed:true,marks}});
   if(!f.isConnected||plan.id!==oldId||generation!==version)return;
   const notes=(res.notes||[]).map(n=>'<p class="small">'+safe(n)+'</p>').join('');
   out.innerHTML=(res.candidates.length?'<h3>已通过条件校验 · '+res.candidates.length+' 个替代项</h3>':'<div class="hint">没有满足全部要求的替代点。原计划未改变。</div>')+notes+res.candidates.map((c,i)=>`<article class="swap-candidate"><img src="${safe(c.photo)}" alt="${safe(c.name)}实景照片"><small>${safe(c.photo_credit||'地点实景')}</small><h3>${safe(c.name)}</h3><p>${safe(c.address||'')} · ${safe(c.open_time||'')}</p><p><strong>${safe(c.slot.join(' – '))}</strong> · 前 / 后接驳 ${safe(c.legs.prev)} / ${safe(c.legs.next)} 分钟</p><p>景点参考费用 ${money(c.cost.total)} · 新接驳预留 ${money(c.transport_reserve)}</p><p>全程参考费用 ${money(c.result_total)}（变化 ${c.cost_delta>0?'+':''}${money(c.cost_delta)}）</p><button type="button" class="cta wide" data-swap-adopt="${i}">采用并保留原件</button></article>`).join('')+(res.rejected?.length?'<details><summary>其他候选未通过的原因</summary>'+res.rejected.map(r=>'<p class="small">'+safe(typeof r==='string'?r:Object.values(r).join(' · '))+'</p>').join('')+'</details>':'');
   out.querySelectorAll('[data-swap-adopt]').forEach(bt=>{bt.onclick=async()=>{if(plan.id!==oldId||day!==oldDay||active!==oldActive||generation!==version||!f.elements.progress.checked)return;out.querySelectorAll('button').forEach(b=>b.disabled=true);try{const response=await api('swap_apply',{reference:ref,token:res.token,candidate:Number(bt.dataset.swapAdopt),confirm_progress:true});if(!f.isConnected||plan.id!==oldId)return;sheet.close();adoptFormal(response.plan,'换站修订',oldDay,oldActive)}catch(err){out.innerHTML='<p class="hint">'+safe(err.message)+'</p>'}}});
  }catch(err){if(f.isConnected&&generation===version)out.innerHTML='<p class="hint">'+safe(err.message)+'</p><p class="small">原计划未修改。</p>'}finally{btn.disabled=false}
 };
}

function canSkip(){
 const x=selected(),z=items()[active+1];
 return x&&x.type==='attraction'&&!isFixed(x)&&!x.done&&z&&!z.done;
}
function modeSwitch(){
 const x=selected(),ref=plan.source_ref,id=plan.id,di=day,idx=active,labels={walking:'步行',driving:'驾车／打车参考',transit:'公共交通'};if(!live||!ref||plan.localEdited||!plan.release_checked||!x||x.done||x.locked||x.reserved||!labels[x.route?.mode])return;
 modal('切换此站前的接驳',`<p>只重新测量原上一站到「${safe(x.name)}」的路线，保存原地点、时刻及预约；不代叫车、买票或假设退款。</p><form id="verifiedMode" class="execution-form"><label class="field">新的接驳方式<select name="mode">${Object.entries(labels).filter(([v])=>v!==x.route.mode).map(([v,l])=>'<option value="'+v+'">'+safe(l)+'</option>').join('')}</select></label><label class="check"><input type="checkbox" name="confirm" required>确认尚未进行此段接驳，前序安排已完成或保留，能从原上一站出发。</label><label class="check"><input type="checkbox" name="budget">总参考费用不增加</label><button class="cta wide">测量新方式并预览</button></form><div id="verifiedModeResult" aria-live="polite"></div>`);
 const f=$('#verifiedMode'),out=$('#verifiedModeResult');let token=null;f.oninput=()=>{token=null;out.innerHTML=''};
 f.onsubmit=async e=>{e.preventDefault();if(!f.confirm.checked)return;const bt=f.querySelector('button');bt.disabled=true;out.innerHTML='<p class="small">测量原两处地点的新接驳…</p>';const marks=items().map(it=>({index:it.source_index,done:it.done===true,locked:it.locked===true,reserved:it.reserved===true})).filter(it=>it.done||it.locked||it.reserved);
 try{const r=await api('mode_preview',{reference:ref,request:{day:di+1,index:x.source_index,mode:f.mode.value,budget_locked:f.budget.checked,prefix_confirmed:true,confirm_progress:true,marks}});if(!f.isConnected||plan.id!==id||day!==di||active!==idx)return;token=r.token;const q=r.summary,l=q.route;out.innerHTML='<div class="hint"><b>'+safe(q.from_)+' → '+safe(q.to)+'</b><p>'+safe(labels[q.old_mode])+' '+safe(q.old_minutes)+'分钟 → '+safe(labels[l.mode])+' '+safe(l.minutes)+'分钟 / '+safe((l.distance_m/1000).toFixed(2))+' 公里 · '+safe(l.provider)+'</p>'+(l.summary?'<p>'+safe(l.summary)+' · 步行 '+safe((l.walking_distance_m/1000).toFixed(2))+' 公里</p>':'')+'<p>前序保留至 '+safe(q.earliest_depart)+'；最迟建议 '+safe(q.latest_depart)+' 出发，下一站仍 '+safe(q.next_start)+'。非实时班次或安全保证。</p><p>全程参考 '+money(q.total)+' · 变化 '+money(q.delta)+'；旧交通预算保留，新预留非实付。</p><button id="adoptMode" class="cta wide">确认切换并保留原件</button></div>';
 $('#adoptMode').onclick=async()=>{if(!token||plan.id!==id||day!==di||active!==idx||!f.confirm.checked)return;const yes=$('#adoptMode');yes.disabled=true;try{const q=await api('mode_apply',{reference:ref,token,confirm_progress:true});if(f.isConnected&&plan.id===id)adoptFormal(q.plan,'接驳方式切换',di,idx)}catch(err){out.innerHTML='<p class="hint">'+safe(err.message)+'</p>'}finally{yes.disabled=false}};
 }catch(err){if(f.isConnected)out.innerHTML='<p class="hint">'+safe(err.message)+'</p><p class="small">原计划未修改。</p>'}finally{bt.disabled=false}};
}
function verifiedSkip(){
 const x=selected(),ref=plan.source_ref,oldId=plan.id,oldDay=day,oldActive=active;
 if(!live||!ref||plan.localEdited||!plan.release_checked||x?.type!=='attraction'||x.done||isFixed(x)){
  modal('需正式未完成的可选景点','<p>仅可明确取消免费、非必去且无需预约的同城未游览景点。原件和其他安排不受影响。</p>'+b('close','保留原计划','cta wide'));return
 }
 modal('取消「'+x.name+'」',`<p>先核对能否从上一处实际地点直接到下一站；保留午休、其他时刻、必去、住宿、返程与预算上限，不假设退款。</p>
 <form id="verifiedSkip" class="execution-form"><label class="field">新直达交通方式<select name="choice"><option value="same">沿用下一站的原交通方式</option><option value="walking">明确选择步行（仍须通过步行上限）</option></select></label>
 <label class="check"><input name="confirm" type="checkbox" required>我确认该景点未游览、无需退票，其他前序安排按原计划完成或保留，并能从原上一站出发。</label>
 <label class="check"><input name="budget" type="checkbox">总参考费用不增加（额外车费时拒绝）</label>
 <button class="cta wide">预览取消与新实测接驳</button></form><div id="verifiedSkipResult" aria-live="polite"></div>`);
 const f=$('#verifiedSkip'),out=$('#verifiedSkipResult');let token=null;
 f.onsubmit=async e=>{e.preventDefault();if(!f.confirm.checked)return;const bt=f.querySelector('button');bt.disabled=true;out.innerHTML='<p class="small">正在测量上一站到下一站的实际路线…</p>';
  const marks=items().map(it=>({index:it.source_index,done:it.done===true,locked:it.locked===true,reserved:it.reserved===true})).filter(it=>it.done||it.locked||it.reserved);
  try{const r=await api('skip_preview',{reference:ref,request:{day:oldDay+1,index:x.source_index,choice:f.choice.value,budget_locked:f.budget.checked,prefix_confirmed:true,confirm_progress:true,marks}});if(!f.isConnected||plan.id!==oldId)return;
   token=r.token;const q=r.summary;
   out.innerHTML='<div class="skip-result"><h3>可行 · 取消 '+safe(q.name)+'</h3><p>原游览 '+safe(q.old_slot)+'（'+safe(q.removed_minutes)+' 分钟）；其他安排时刻不动。</p><p>'+safe(q.from)+' → '+safe(q.to)+'</p><b>'+safe(q.route.mode==='walking'?'步行':q.route.mode==='driving'?'驾车':'公交')+' '+safe(q.route.minutes)+' 分钟 · '+safe((q.route.distance_m/1000).toFixed(2))+' 公里（'+safe(({amap:'高德',tencent:'腾讯',osm:'OSM',geoapify:'Geoapify'})[q.route.provider]||q.route.provider)+' 实测参考）</b><p>保留前序安排至 '+safe(q.earliest_depart)+'，最迟建议 '+safe(q.latest_depart)+' 出发，下一站仍是 '+safe(q.next_start)+'；腾出的空档自行安排，不增加新地点。</p><p>全程参考 '+money(q.total)+' · 变化 '+(q.delta>=0?'+':'')+money(q.delta)+'（原交通预算不扣减；非付款或退款）</p><button class="cta wide" id="adoptSkip">确认取消并保留原件</button></div>';
   $('#adoptSkip').onclick=async()=>{if(!token||plan.id!==oldId||day!==oldDay||active!==oldActive)return;const yes=$('#adoptSkip');yes.disabled=true;try{const res=await api('skip_apply',{reference:ref,token,confirm_progress:true});if(f.isConnected&&plan.id===oldId)adoptFormal(res.plan,'可选景点取消',oldDay,oldActive)}catch(err){out.innerHTML='<p class="hint">'+safe(err.message)+'</p>'}finally{yes.disabled=false}};out.scrollIntoView({block:'start',behavior:'smooth'});
  }catch(err){if(f.isConnected)out.innerHTML='<p class="hint">'+safe(err.message)+'</p><p class="small">原计划未修改。</p>'}finally{bt.disabled=false}
 };
}
function skipPreview(){
 if(!plan.demo){verifiedSkip();return}
 if(!canSkip())return;
 const x=selected(),z=items()[active+1],minutes=tm(z.start)-tm(x.start)-delay;
 const gap=minutes>0?'从预计晚到的时间算起，距下一站还有 '+minutes+' 分钟。':'下一站的时间可能已到，请先核实预约。';
 const fee=price(x)[1]>0?'<label class="check"><input id="carry" type="checkbox" checked>保留这笔 '+money(x.cost)+' 的费用（如有退款可取消）</label>':'';
 modal('跳过「'+x.name+'」？','<p>下一站 · '+safe(z.start)+' '+safe(z.name)+'</p><p class="hint">'+gap+'不会改动后面的时间。路程有变化，请在地图中确认能否赶到。</p>'+fee+'<div class="actions rule">'+b('close','先不改','plain')+b('skipOK','跳过并查看下一站','cta')+'</div>')
}
function forgetRoute(x){
 if(!x)return;
 x.route={};delete x.route_minutes;
 if(x.art===1)x.art=null;
}
function skipConfirmed(){
 if(!plan.demo){say("正式行程必须通过实测取消预览后采用。");return}
 if(!canSkip())return;
 snapshot();
 const [removed]=items().splice(active,1);
 if($('#carry')?.checked){
  D().extra ||= [];
  D().extra.push({...removed,name:removed.name+'（已跳过）',type:'other',route:{},needs_booking:false})
 }
 forgetRoute(selected());
 plan.issues=[...new Set([...(plan.issues||[]),'第 '+(day+1)+' 天跳过了「'+removed.name+'」，到「'+selected().name+'」的路程请重新核对。'])];
 commit('已跳过，后续时间不变。可撤销。')
}
function swap(){
 const x=selected();if(!x||isFixed(x)||x.done){modal('这站已固定','<p>请先从时间轴选择未完成、未锁定的站点。车次和预约不能直接替换。</p>'+b('trip','返回行程','cta wide'));return}
 if(!plan.demo){verifiedSwap();return}
 const variants=plan.days.flatMap(d=>d.items.map(a=>a.name)),picks=[...new Set(plan.demo&&x.type==='attraction'?cities[idx()].alt:choices.filter(p=>p.id!==plan.id&&p.city===plan.city).flatMap(p=>p.days[day]?.items.filter(y=>y.type===x.type).map(y=>y.name)||[]))].filter(n=>!variants.includes(n)).slice(0,5);
 modal('换掉「'+x.name+'」',`<p>保留 ${safe(x.start)} – ${safe(x.end)} 的时间。换站后需要重新确认票价、营业时间和前后路程。</p>
 <form id="replace">${field('place','替换地点','','text','maxlength="80" required placeholder="输入同城的具体地点"')}${picks.map((n,i)=>b('alt:'+i,safe(n),'chip')).join(' ')}
 <p class="small" id="problem"></p><div class="line"></div><button class="cta wide">替换这一站</button></form>`);
 sheet.querySelectorAll('[data-a^="alt:"]').forEach((bt,i)=>bt.onclick=()=>{$('#replace').place.value=picks[i]});
 $('#replace').onsubmit=e=>{e.preventDefault();let name=e.target.place.value.trim();if(!name||variants.includes(name)){$('#problem').textContent='请填入还没安排过的地点。';return}
 snapshot();items()[active]={name,type:x.type,start:x.start,end:x.end,route:{},note:'手动替换，位置和价格待核实。',cost_basis:'unknown'};const after=items()[active+1];forgetRoute(after);
 plan.issues=Array.from(new Set([...(plan.issues||[]),'第 '+(day+1)+' 天有手动换站，前后交通、餐饮和票价需复核。']));commit('已换站，可用撤销恢复')}
}
function hotelQualityText(x,withLink=true){const q=x.hotel_quality;return q&&q.state!=='unavailable'?'<p class="small">'+safe(q.note)+(withLink?' '+external(q.url,'公开门店资料'):'')+'</p>':''}
function hotelGroups(p){
 const groups=[];
 p.days.forEach((d,di)=>d.items.filter(x=>['hotel','accommodation'].includes(x.type)).forEach(x=>{
  const last=groups.at(-1),same=last&&last.rows.at(-1).di===di-1&&!!(x.address||hasCoord(x))&&[x.name,x.address,x.lng,x.lat,x.hotel_quality?.state,x.hotel_quality?.url].every((v,i)=>v===[last.x.name,last.x.address,last.x.lng,last.x.lat,last.x.hotel_quality?.state,last.x.hotel_quality?.url][i]);
  const row={x,di,date:d.date};if(same)last.rows.push(row);else groups.push({x,rows:[row]});
 }));
 return groups;
}
function hotel(){
 const groups=hotelGroups(plan),c=cities[idx()],q=plan.hotel_quality;
 const card=g=>{
  const x=g.x,n=g.rows.length,first=g.rows[0].date,last=g.rows.at(-1).date;
  const amounts=g.rows.map(r=>price(r.x)[1]),all=amounts.every(v=>v!=null),same=g.rows.every(r=>priceText(r.x)===priceText(x));
  const source=x.price_url||x.venue_url||x.website,qualityUrl=x.hotel_quality?.url,sameSource=!!qualityUrl&&qualityUrl===source;
  const prices=n===1?safe(priceText(x)):same?'每晚全团 '+safe(priceText(x)):g.rows.map(r=>safe(short(r.date))+' '+safe(priceText(r.x))).join(' · ');
  return `<div class="rule hotel-group"><div class="kicker">入住夜 ${safe(short(first))}${n>1?' 至 '+safe(short(last)):''} · ${n} 晚</div><h3>${safe(x.name)}</h3><p>${safe(x.address||x.note)}</p><p>${prices}${n>1&&all?' · 共 '+money(amounts.reduce((a,b)=>a+b,0)):''}</p>${hotelQualityText(x,!sameSource)}<div class="actions">${external(source,sameSource?'门店品质与房价参考':'酒店与价格来源')}${external(mapURL(x),'地图位置')}</div></div>`;
 };
 modal('住在哪里',`<p>${plan.days.length} 天 · ${Math.max(0,plan.days.length-1)} 晚</p>${q?.total?'<p class="small">公开门店资料可复核 '+safe(q.verified)+' / '+safe(q.total)+' 晚'+(q.recorded?' · '+safe(q.recorded)+' 晚保留原稿资料':'')+'。'+safe(q.notice)+'</p>':''}${groups.map(card).join('')}
 ${groups.length?'':plan.days.length===1?'<div class="hint">当天往返，无过夜安排。</div>':`<div class="hint">${c?'建议区域 · '+c.area+'<br>'+c.stay:''}<p>这份行程没有可核实的酒店房价，住宿未计入预算。</p></div>${external(mapURL({name:(c?.area||'')+' 酒店'}),'在地图上看附近酒店')}`}
 ${b('cost','查看整趟费用','cta wide')}`)
}
function tips(){
 const entries=[D().note,...(plan.issues||[]),...(plan.tips||[])].filter(Boolean);
 const visits=plan.days.flatMap(d=>d.items);
 const due=visits.filter(x=>x.needs_booking&&!x.reserved);
 const list=[...(plan.days.length>1?['确认住宿日期和入住时间']:[]),'核对往返交通时间',...(due.length?due.map(x=>'确认预约 · '+x.name):['核对景点预约时段']),'保存离线行程单'];
 modal('出发前看一眼',`${entries.length?entries.map(t=>'<p class="rule">'+safe(t)+'</p>').join(''):'<p>暂无额外提醒。</p>'}<h3>准备清单</h3>${list.map((s,i)=>'<label class="check"><input type="checkbox" data-task="'+i+'" '+(plan.checked?.[s]?'checked':'')+'>'+safe(s)+'</label>').join('')}
 <small>${plan.demo?'样册仅展示玩法和布局，图片、路线、时间均为示意。':'地图来源 · '+safe((plan.sources||[]).join(' / ')||'未记录')+'。请在出发前核实营业和班次。'}</small>${b('export','导出随身行程','cta wide')}`);
 sheet.querySelectorAll('[data-task]').forEach(input=>input.onchange=()=>{plan.checked ||= {};plan.checked[list[input.dataset.task]]=input.checked;if(saved.some(x=>x.id===plan.id))save(false)})
}
function addCost(){
 if(!plan.demo){expenseForm();return}
 modal('添加开支',`<form id="costform">${field('note','开支名称','','text','required maxlength="60"')}${field('amount','合计金额（元）','','number','min=".01" max="10000000" step=".01" required')}<p class="small">记入第 ${day+1} 天。如果是已有站点，请直接在对应条目填写。</p><button class="cta wide">记入费用</button></form>`);
 $('#costform').onsubmit=e=>{e.preventDefault();snapshot();D().extra ||= [];D().extra.push({name:e.target.note.value,type:'other',cost:+e.target.amount.value,cost_basis:'confirmed',price_source:'手动填写'});commit('已添加，可撤销');costs()}
}
function exportView(){
 if(!plan.demo && (!plan.release_checked||plan.localEdited||plan.status!=='ok'||total(plan).unknown||!sourceBudgetMatches(plan)||plan.budget&&total(plan).sum>plan.budget)){
  modal('暂不能出稿','<p>这份行程尚未通过完整性、费用及路线验收。请用原条件重新规划，生成符合要求的旅行手册。</p>'+b('home','重新规划','cta'));return
 }
 const t=total(plan),a=tripAudit(plan),summary=budgetSummary(plan,t);
 const header=[plan.city+' · '+plan.days.length+' 天 · '+plan.people+' 人',plan.start+' 出发'+(plan.origin?' · '+plan.origin+'出发':''),plan.demo?'城市样册 · 地点、时间、费用为示意':'规划结果 · 出发前核实营业、预约和班次',summary.description,summary.amount+'（来源价格与手动填写 '+money(t.known)+'，估算 '+money(t.estimate)+'）',...(t.unknown?[t.unknown+' 项费用待核实']:[])];
 const days=plan.days.map((d,i)=>'\n第 '+(i+1)+' 天 '+d.date+(d.note?' · '+d.note:'')+'\n'+[...d.items,...(d.extra||[])].map(x=>[(x.start||'时间待定')+(x.end?'–'+x.end:''),x.name+'（'+kindLabel(x)+'）',priceText(x),x.note||'',x.price_source||'',x.address?'地址 '+x.address:'',routeText(x)?'路程 '+routeText(x):'',[...new Set([x.price_url,x.venue_url,x.menu_url,x.website,x.menu].filter(Boolean))].join('  ')].filter(Boolean).join('  ')).join('\n'));
 let privateMode=false;const bodyText=()=>[...header,...days,'\n出发前还要确认',...prepTaskText(exportPrepPlan(privateMode)),...(a.unknown.length?['\n费用待核实项',...a.unknown.map(v=>'第 '+(v.di+1)+' 天 · '+v.x.name)]:[])].join('\n');
 modal('带上你的私人旅行杂志','<p>每一天独立成章，'+(a.nights?'住宿、':'')+'费用与出发攻略分别查看。修改后导出当前版本。</p><div class="actions">'+b('copy','复制文字','plain')+b('print','打印随身阅读版','plain')+b('download','下载杂志 PDF','cta')+'</div><label class="check"><input type="checkbox" id="includePrivatePrep">含我的行前确认（仅私人使用）</label><p class="small" id="exportPrepStatus">默认分享手册不含私人完成或预约标记。</p>'+(!plan.demo&&live&&plan.source_ref?'<div class="portable-actions">'+b('offlineFile','下载离线 HTML','plain')+b('calendarFile','下载暂定日历','plain')+'<small>离线HTML内嵌明确许可照片、行程、坐标；商家照片保留来源链接，地图链接需联网。日历须自行导入，未确认的参考出发日期不生成日历。</small><div id="portableStatus" aria-live="polite"></div></div>':'')+'<div class="private-journal pj-preview">'+journalMarkup()+'</div><details><summary>查看可复制文字版</summary><div class="result-text">'+safe(bodyText())+'</div></details>');
 const get=a=>sheet.querySelector('[data-a='+a+']');
 const privateBox=$('#includePrivatePrep');
 privateBox.onchange=async()=>{const picked=privateBox.checked;privateMode=false;const controls=['copy','print','download','offlineFile','calendarFile'].map(get).filter(Boolean);controls.forEach(b=>b.disabled=true);privateBox.disabled=true;try{if(picked&&live&&plan.source_ref&&!plan.demo){const q=await api('preparation_read',{reference:plan.source_ref});if(!privateBox.isConnected)return;if(!q.initialized&&([...Object.keys(plan.prepChecked||{}),...(plan._legacyPrepPending||[])].some(id=>q.tasks.some(t=>t.id===id&&!t.done))))throw Error('旧浏览器确认尚未同步，请先打开行前清单。');applyPrepState(q)}privateMode=picked;$('#exportPrepStatus').textContent=picked?'此次私人文件将包含当前本机自确认。':'默认分享手册不含私人状态。';}catch(err){privateBox.checked=false;$('#exportPrepStatus').textContent=err.message+' 已保留不含状态的分享版。'}finally{if(privateBox.isConnected){privateBox.disabled=false;controls.forEach(b=>b.disabled=false);sheet.querySelector('.pj-preview').innerHTML=journalMarkup(privateMode);sheet.querySelector('.result-text').textContent=bodyText()}}};
 get('copy').onclick=async()=>{try{await navigator.clipboard.writeText(bodyText());sheet.close();say('行程已复制')}catch{get('copy').textContent='请选中下方文字复制'}};
 get('print').onclick=()=>printJournal(privateMode);
 const portable=async(kind)=>{
  const status=$('#portableStatus'),ref=plan.source_ref,bt=get(kind==='html'?'offlineFile':'calendarFile');bt.disabled=true;status.textContent=kind==='html'?'正在整理可离线打开的高清手册…':'正在检查当地日期、时区和行程时刻…';
  try{const url='/api/'+kind+'?reference='+encodeURIComponent(ref.id)+'&fingerprint='+encodeURIComponent(ref.fingerprint)+(kind==='html'&&privateMode?'&private=1':'');const response=await fetch(url);if(!response.ok){let detail='本机文件无法导出，请保留当前手册。';try{detail=(await response.json()).error||detail}catch{}throw Error(detail)}const a=document.createElement('a');a.href=URL.createObjectURL(await response.blob());a.download=plan.city+(kind==='html'?'-离线旅行手册.html':'-暂定行程.ics');document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000);status.textContent=kind==='html'?'离线旅行手册已下载，可不联网打开。':'暂定日历已下载，请核对日期后自行导入。'}catch(err){status.textContent=err.message}finally{bt.disabled=false}
 };
 if(get('offlineFile'))get('offlineFile').onclick=()=>portable('html');if(get('calendarFile'))get('calendarFile').onclick=()=>portable('ics');
 get('download').onclick=async()=>{
  if(live&&plan.source_ref&&!plan.localEdited){
   try{const ref=plan.source_ref,url='/api/pdf?reference='+encodeURIComponent(ref.id)+'&fingerprint='+encodeURIComponent(ref.fingerprint)+(privateMode?'&private=1':'');const res=await fetch(url);if(!res.ok){let reason='本机原件无法导出，请重新打开正式行程。';try{reason=(await res.json()).error||reason}catch{}throw Error(reason)}const a=document.createElement('a');a.href=URL.createObjectURL(await res.blob());a.download=plan.city+'私人旅行杂志.pdf';document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000)}catch(err){say(err.message)}return
  }
  if(typeof pdfJob==='undefined'||!pdfJob||variant<0||choices[variant]?.id!==plan.id||plan.localEdited||privateMode){printJournal(privateMode);return}
  const a=document.createElement('a');a.href='/api/pdf?job='+encodeURIComponent(pdfJob)+'&variant='+variant;
  a.download=plan.city+'私人旅行杂志.pdf';document.body.append(a);a.click();a.remove();
 }
}

let localShelf=[],shelfEpoch=0;
function tripRow(x,i){return '<div class="shelf-row"><div>'+b('saved:'+i,'<h3>'+safe(x.route_title||x.city)+' · '+(Array.isArray(x.days)?x.days.length:x.days)+' 天</h3><small>'+safe(x.start||x.start_date)+'　'+safe(x.edition_id||x.label||x.name)+'</small>','wide')+'<small>浏览器副本 · '+(x.localEdited?'有独立手动改动':x.source_ref?'需本机原件才能严格重排':'城市样册或无本机正式来源')+'</small></div>'+ib('remove:'+i,'close','仅移除浏览器副本')+'</div>'}
function shelfCard(x,i){
 const mirror=saved.findIndex(p=>!p.localEdited&&sameRef(p.source_ref,x.reference)),parent=x.parent_id?(x.parent_saved?'独立修订 · 父版 '+safe(x.parent_edition)+' 仍在本机':'独立修订 · 父版未单独保存于当前书架'):'';
 return `<article class="shelf-card"><div class="kicker">LOCAL EDITION / ${safe(x.edition)}</div><h2>${safe(x.title)}</h2>${x.name&&x.name!==x.title?'<p class="small">'+safe(x.name)+'</p>':''}${x.title===x.city&&x.route_excerpt?.length?'<p class="small shelf-route-excerpt">路线 · '+safe(x.route_excerpt.join(' · '))+'</p>':''}<p>${safe(x.date_label)} ${safe(x.start||'')} · ${safe(x.days)} 天 · ${safe(x.people||'人数未列明')} 人</p><div class="shelf-facts"><strong>${money(x.total)}</strong><small>全团参考费用${x.cap?' / 上限 '+money(x.cap):''} · 非订单</small></div><p class="small">来源 ${safe(x.providers.join(' / ')||'原件未列明')} · 保存于 ${safe(x.saved_at||'')}</p>${parent?'<p class="small">'+parent+'</p>':''}<div class="actions">${b('localOpen:'+i,'打开本机正式原件','cta')}${b('localRemove:'+i,'移出本机书架','plain')}</div>${mirror>=0?'<div class="small shelf-mirror">此浏览器也保存了同一正式版本。 '+b('remove:'+mirror,'仅移除浏览器副本','linkbtn')+'</div>':''}</article>`;
}
function renderBrowserShelf(){
 const section=$('#browserShelf');if(!section)return;
 const local=saved.map((p,i)=>({p,i})).filter(({p})=>p.localEdited||!localShelf.some(x=>sameRef(x.reference,p.source_ref)));
 section.innerHTML=local.length?local.map(({p,i})=>tripRow(p,i)).join(''):'<p class="small">没有只存在于浏览器的副本。同一正式版本只在本机书架列一次。</p>';
}
async function mine(){
 const generation=++shelfEpoch;localShelf=[];
 view('mine',`<div class="screen"><div>${nav('mine')}</div><section class="wrap"><div class="kicker">MY JOURNEYS / 旅行书架</div><div class="between"><h1>我的行程</h1>${b('home','＋ 新建计划','cta')}</div><p class="muted">本机正式原件与你主动保存的版本可在伴旅和主规划器中打开。不会同步任何第三方账户。</p>
 ${plan?'<div class="between hint"><span>正在查看 · '+safe(plan.route_title||plan.city)+'</span>'+b('trip','回到行程 →','red linkbtn')+'</div>':''}
 <section class="shelf-block"><h2>本机已保存 · 正式原件</h2><p class="small">仅展示你显式保存且当前验收通过的手册；自动历史、草稿或过期原件不自动迁入。</p><div id="localShelf" aria-live="polite">${live?'正在读取本机书架…':'当前没有连接本机规划服务。浏览器副本仍可查看。'}</div></section>
 <section class="shelf-block"><h2>浏览器副本</h2><p class="small">此浏览器最多保留20份；移除它们不会删除本机原件或历史。无源副本可能无法严验、改时或导出。</p><div id="browserShelf"></div></section>
 ${paused?'<div class="hint"><b>'+safe(paused.status==='可恢复'?'可尝试恢复原规划':'上次规划已暂停')+'</b><p>'+safe(paused.form.city||'目的地')+' · '+safe(paused.form.days)+' 天。条件已保留，恢复只接回原任务。</p>'+b('resume',paused.status==='可恢复'?'接回原任务':'重新规划','plain')+' '+b('discardPaused','清除暂停记录','plain')+'</div>':''}
 <h2 style="margin:38px 0 24px">翻阅城市样册</h2><div class="library">${cities.map((c,i)=>'<article>'+book(i)+'</article>').join('')}</div></section></div>`);
 renderBrowserShelf();if(!live)return;
 try{const q=await api('library_list');if(page!=='mine'||generation!==shelfEpoch)return;localShelf=q.saved||[];$('#localShelf').innerHTML=localShelf.length?'<div class="shelf-grid">'+localShelf.map(shelfCard).join('')+'</div>':'<p class="small">暂没有显式保存且通过正式校验的原件。打开规划结果后选择保存。</p>';if(q.omitted)$('#localShelf').innerHTML+='<p class="small">另有 '+q.omitted+' 份草稿、示例或当前未通过验收的本机存档，不在正式书架展示。可在主规划器查看。</p>';renderBrowserShelf()}
 catch(err){if(page==='mine'&&generation===shelfEpoch){$('#localShelf').innerHTML='<p class="hint">'+safe(err.message)+' · 仅显示浏览器副本。</p>';renderBrowserShelf()}}
}
async function openLocalSaved(i){
 const row=localShelf[i];if(!row)return;const generation=shelfEpoch;
 try{const res=await api('library_open',{reference:row.reference});if(page!=='mine'||generation!==shelfEpoch)return;const match=saved.find(p=>!p.localEdited&&sameRef(p.source_ref,row.reference));res.plan.id=match?.id||'local-'+row.reference.id+'-'+row.reference.fingerprint.slice(0,12);choices=[];enter(res.plan)}catch(err){modal('无法打开这份本机原件','<p>'+safe(err.message)+'</p>'+b('refreshShelf','刷新书架','cta wide'))}
}
function removeLocalSaved(i){
 const row=localShelf[i];if(!row)return;
 modal('从本机已保存书架移除？','<p>'+safe(row.title)+' · '+safe(row.edition)+'</p><p>只移除此正式版本的显式保存。不会清除自动历史、此浏览器副本、私人确认记录或任何外部订单；不影响其他版本。</p>'+b('confirmLocalRemove:'+i,'确认移除本机存档','plain wide')+b('close','保留原件','cta wide'));
}
async function confirmLocalSaved(i){const row=localShelf[i],button=sheet.querySelector('[data-a="confirmLocalRemove:'+i+'"]');if(!row||button?.disabled)return;if(button)button.disabled=true;try{await api('library_remove',{reference:row.reference,confirm:true});sheet.close();mine();say('已移出本机已保存书架；浏览器副本和历史保留。')}catch(err){modal('本机书架未移除','<p>'+safe(err.message)+'</p>'+b('refreshShelf','刷新书架','cta wide'))}}
function cityQuiz(){
 const host=$('#city-quiz');
 const city=cities[Math.floor(Math.random()*cities.length)];
 const places=city.days.flatMap(d=>d[1].split('|'));
 const place=places[Math.floor(Math.random()*places.length)];
 host.innerHTML='<h3>'+safe(place)+'在哪座城市？</h3><div class="quiz-answers"></div><p role="status"></p>';
 const answers=host.querySelector('div');
 for(const option of cities){
  const button=document.createElement('button');
  button.className='chip';button.textContent=option.name;answers.append(button);
  button.onclick=()=>{
   host.querySelector('p').textContent=option===city?'答对了！':'这站在'+city.name+'。';
   answers.replaceChildren();
   const next=document.createElement('button');next.className='plain';next.textContent='下一站';next.onclick=cityQuiz;answers.append(next);
  };
 }
}
document.addEventListener('visibilitychange',()=>{
 if(loading&&job)api('poll',{job,client,attachment,background:document.hidden}).catch(()=>{});
 else if(!document.hidden)document.title='随风 · 旅行手册';
});
async function generate(recover=false){
 if(loading)return;
 if(recover&&(!paused?.client||paused.status!=='可恢复'))return;
 loading=true;const id=++turn;
 const originalAttachment=recover?paused.attachment:attachment;
 let acquired=!recover;
 if(recover){Object.assign(form,paused.form);client=paused.client;job=paused.job||''}
 else{client=crypto.randomUUID?.()||String(Date.now());job='';paused={form:copy(form),client,attachment,status:'进行中'};write('paused',paused)}
 const thisClient=client;
 view('progress',`<section class="wrap saving"><div aria-hidden="true">${stamp(cityIndex(form.city))}</div><div class="kicker">TRAVEL JOURNAL &nbsp; / &nbsp; ${safe(form.city)}</div><h1>正在编排你的 ${form.days} 天</h1><p id="progress" role="status">${recover?'正在接回刚才的任务，不会重新调用模型…':'正在准备旅行条件…'}</p><p id="reconnectBadge" class="small" hidden>已接回原任务 · 未启动新规划</p><p class="muted">刷新或短时离开页面可接回同一任务；服务收到离开通知后约 30 秒内有效。明确取消立即停止。</p><details class="wait-quiz"><summary>等车小游戏 · 猜城市</summary><div id="city-quiz"></div></details>${b('cancel','取消规划','plain')}</section>`);
 try{
  cityQuiz();
  let response;
  if(recover){
   for(let i=0;i<8;i++){
    response=await api('resume',{client:thisClient,job,attachment});if(id!==turn)return;
    if(!response.pending)break;
    await new Promise(resolve=>setTimeout(resolve,400));
   }
   if(!response?.job){const e=Error('还没有可接回的原任务，请稍后尝试恢复；不会自动重新规划。');e.code='NETWORK';throw e}
  }else response=await api('plan',{...form,client:thisClient,attachment});
  if(id!==turn){if(!recover)await api('cancel',{client:thisClient,attachment});return}
  job=response.job;acquired=true;
  paused={form:copy(form),client:thisClient,attachment,job,status:'进行中'};
  const shared=read('paused',null);
  if(!shared?.client||shared.client===thisClient)write('paused',paused);
  if(recover)$('#reconnectBadge').hidden=false;
  while(id===turn){
   const r=await api('poll',{job,client:thisClient,attachment,background:document.hidden});if(id!==turn)return;
   if(r.plans){if(document.hidden)document.title="行程已排好 · 随风";compareDiff=false;comparisonContext=r.comparison_context||null;choices=r.plans;pdfJob=job;job='';if(ownsTask(thisClient))write('paused',null);paused=null;if(choices.length>1)compare();else{enter(choices[0]);if(form.multi)say(r.variant_report?.message||'这次只有一套完整行程。')}return}
   $('#progress').textContent=r.progress+(r.outline?.length?'　·　已找到 '+r.outline.join('、'):'')+(form.multi?'　·　已处理 '+r.count+' / '+Number(form.variant_count||3)+' 套':'');
   await new Promise(resolve=>setTimeout(resolve,1400))
  }
 }catch(e){if(id===turn){
    if(e.code==='JOB_SUPERSEDED'){
     paused=null;home();modal('原任务在另一页面继续','<p>'+safe(e.message)+'</p>'+b('close','知道了','cta wide'));return
    }
    const reconnect=e.code==='NETWORK'||e.code==='JOB_DETACHED';
    const own=ownsTask(thisClient),sameOld=!acquired&&ownsTask(thisClient,originalAttachment);
    paused=reconnect?{form:copy(form),client:thisClient,attachment:acquired?attachment:originalAttachment,job,status:'可恢复'}:{form:copy(form),status:'已暂停'};
    if(own||sameOld&&e.code==='JOB_EXPIRED')write('paused',paused);home();
    modal(reconnect?'尝试接回原规划':e.code==='JOB_EXPIRED'?'原规划已暂停':'这次没排好','<p>'+safe(e.message)+'</p><p>刚才的条件已保留，不会自动发起另一份规划。</p>'+(reconnect?b('resume','接回原任务','cta wide')+b('discardPaused','停止并清除恢复记录','plain wide'):b('confirm','重新确认','cta wide'))+b('explore','先看看目的地','wide plain'))
 }}
 finally{if(id===turn)loading=false}
}
// These selected functional requirements live only in this open guide.
// They never enter form, preferences, localStorage, Agent payload or history.
let accessGuideDoc=null,accessGuideSelected=[],accessGuideRequest=0;
function clearAccessGuide(){accessGuideRequest++;accessGuideDoc=null;accessGuideSelected=[]}
function focusedAccessKeys(){return [...document.querySelectorAll('#accessFocus input[name=focus]:checked')].map(x=>x.value)}
async function showAccessGuide(selected=[]){
 const request=++accessGuideRequest;
 const input=Object.fromEntries(['city','origin','days','people','start_date','transport_mode','must_do','hotel_requirements','local_only','idea'].filter(k=>Object.hasOwn(form,k)).map(k=>[k,form[k]]));
 const data=await api('accessibility',{...input,accessibility_needs:selected});
 if(request!==accessGuideRequest||!sheet.open)return;
 const r=data.report;accessGuideDoc=typeof data.markdown==='string'?data.markdown:null;accessGuideSelected=(r.focus||[]).map(x=>x.key);
 const options=(r.focus_options||[]).map(x=>'<label class="check"><input type="checkbox" name="focus" value="'+safe(x.key)+'" '+(accessGuideSelected.includes(x.key)?'checked':'')+'>'+safe(x.label)+'</label>').join('');
 const focus=(r.focus||[]).map(group=>'<section class="access-note"><h3>'+safe(group.label)+'</h3>'+(group.note?'<p>'+safe(group.note)+'</p>':'')+group.actions.map(a=>'<p>□ <b>'+safe(a.chain)+'</b>：'+safe(a.ask)+'</p><small>'+safe(a.reference_names.length?'相关资料线索（非该项证明）： '+a.reference_names.join('、'):'尚无对应资料；向实际服务方核对。')+'</small>').join('')+'</section>').join('');
 const rows=(r.rows||[]).map(row=>'<section class="access-note"><h3>'+safe(row.chain)+' · '+safe(row.name)+'</h3><small>'+safe(row.status)+'</small>'+row.known.map(t=>'<p>'+safe(t)+'</p>').join('')+row.ask.map(t=>'<p><b>向现场确认：</b>'+safe(t)+'</p>').join('')+(row.contact?'<p>官方联系：'+safe(row.contact)+'</p>':'')+row.sources.map(q=>external(q.url,q.title)).join(' · ')+'</section>').join('');
 modal('无障碍出行 · 官方核对',`<p class="hint">${safe(r.scope||'官方资料核对')} · 不是整段路线可达承诺。资料查阅 ${safe(r.checked_at||'')}，实际出行需逐项确认；无需在随风提交病历或证件。</p><section class="access-note"><h3>本次我想重点核对（可选）</h3><p>只按本人主动选择生成核对重点，不保存为常用偏好、不发送给模型。</p><fieldset id="accessFocus" aria-label="本次核对重点" style="border:0;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));column-gap:12px">${options}</fieldset>${b('accessFocus','应用本次核对重点','plain wide')}<small id="accessFocusStatus" role="status" aria-live="polite"></small></section>${focus?'<h3 id="accessFocusResults" tabindex="-1">我的本次核对重点 · 待本人确认</h3>'+focus:''}<p class="small">下载内容含本次所选重点，分享前请核对是否愿意公开；文件不是正式行程。</p>${b('accessDownload','下载本机核对表（非正式行程）','plain wide')}${rows}${b('backConfirm','返回确认本次条件','cta wide')}`);
 const download=sheet.querySelector('[data-a=accessDownload]'),status=$('#accessFocusStatus');
 if(download)download.disabled=!accessGuideDoc;
 $('#accessFocus')?.addEventListener('change',()=>{if(download)download.disabled=true;if(status)status.textContent='选择已修改，请应用后再下载。'});
 if(accessGuideSelected.length){const heading=$('#accessFocusResults'),head=sheet.querySelector('.between');if(heading){const top=heading.getBoundingClientRect().top-sheet.getBoundingClientRect().top+sheet.scrollTop-(head?.getBoundingClientRect().height||0)-12;sheet.scrollTop=Math.max(0,top);heading.focus({preventScroll:true})}}
}
async function act(token){
 const [cmd,val]=token.split(':'),n=Number(val);
 switch(cmd){
 case 'close':sheet.close();break;
 case 'home':home();break;
 case 'prefs':prefsPanel();break;
 case 'moreprefs':if(!$('#confirm').reportValidity())break;readFields();prefsPanel(true);break;
 case 'foodSafetyGuide':{
  if($('#confirm'))readFields();
  const r=(await api('food_safety',form)).report;
  modal('饮食安全 · 逐店核对',`<p class="hint">${safe(r.scope)} · 资料查阅 ${safe(r.checked_at)}</p><p>${safe(r.reason)}</p>${r.rows.map(x=>'<section class="access-note"><h3>'+safe(x.title)+'</h3><p>'+safe(x.ask)+'</p></section>').join('')}<details><summary>官方资料</summary>${r.sources.map(x=>'<p>'+external(x.url,safe(x.title))+' · '+safe(x.detail)+'</p>').join('')}</details>${b('backConfirm','返回确认本次条件','cta wide')}`);break
 }
 case 'accessGuide':{if($('#confirm'))readFields();clearAccessGuide();await showAccessGuide([]);break}
 case 'accessFocus':{if(!$('#accessFocus'))break;const button=sheet.querySelector('[data-a=accessFocus]');if(button)button.disabled=true;await showAccessGuide(focusedAccessKeys());break}
 case 'accessDownload':{if(!accessGuideDoc||!$('#accessFocus')||JSON.stringify([...focusedAccessKeys()].sort())!==JSON.stringify([...accessGuideSelected].sort()))break;const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([accessGuideDoc],{type:'text/markdown;charset=utf-8'}));a.download='随风-无障碍资料核对表.md';document.body.append(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1000);break}
 case 'backConfirm':clearAccessGuide();confirmPlan();break;
 case 'voice':voice();break;
 case 'confirm':if(await parse()===false)break;if(page==='home'){$('#conditions').innerHTML=conditions();confirmPlan()};break;
 case 'cover':case 'prev':case 'next':cover=cmd==='cover'?n:(cover+(cmd==='prev'?2:1))%3;$('.stack').innerHTML=stack();$('#count').innerHTML=pageNames();if(!live&&!form.idea)form.city=cities[cover].name;if(cmd==='cover')$('#count .selected').focus({preventScroll:true});break;
 case 'explore':explore();break;
 case 'filter':filter=val;limit=12;discover();break;
 case 'more':limit+=12;discover();break;
 case 'custom':if(live){form.fromRoute=false;form.city=query;form.idea=query?'想去'+query:'';prevIdea=form.idea;home();confirmPlan()}else explore(true);break;
 case 'city':details(n);break;
 case 'route':details(routes[n]);break;
 case 'sample':case 'three':examples(n,cmd==='three');break;
 case 'compareSample':examples(cover,true);break;
 case 'compare':compare();break;
 case 'diff':compareDiff=!compareDiff;compare();break;
 case 'pick':enter(choices[n]);break;
 case 'cancel':{const stopped=client,own=ownsTask(stopped);turn++;loading=false;job='';paused={form:copy(form),status:'已暂停'};if(own)write('paused',paused);home();if(stopped)await api('cancel',{client:stopped,attachment});break}
 case 'resume':if(!paused)break;if(paused.status==='可恢复'&&paused.client&&live){await generate(true);break}Object.assign(form,paused.form);home();confirmPlan();break;
 case 'discardPaused':{const stopped=paused?.client;if(stopped&&live)await api('cancel',{client:stopped,attachment});if(stopped?ownsTask(stopped):!read('paused',null)?.client)write('paused',null);paused=null;mine();break}
 case 'mine':mine();break;
 case 'localOpen':await openLocalSaved(n);break;
 case 'localRemove':removeLocalSaved(n);break;
 case 'confirmLocalRemove':await confirmLocalSaved(n);break;
 case 'refreshShelf':sheet.close();mine();break;
 case 'saved':choices=[];enter(saved[n]);break;
 case 'remove':modal('移出旅行书架？','<p>只移除浏览器中这份「'+safe(saved[n].city)+'」手册。</p>'+b('delete:'+n,'确认移除','plain')+' '+b('close','取消','cta'));break;
 case 'delete':{const list=saved.filter((_,i)=>i!==n);if(write('saved',list)){saved.splice(0,saved.length,...list);sheet.close();mine();say('仅移除浏览器副本，本机书架未改变。')}else say('未能移除浏览器副本，请重试。');break}
 case 'save':if(live&&plan.source_ref&&!plan.localEdited){try{await api('execution_save',{reference:plan.source_ref});const savedOK=save(false);say(savedOK?'已保存浏览器副本及本机正式原件':'本机正式原件已保存；浏览器空间不足，可在主规划器的已保存行程中查看。')}catch(e){save(false);say(e.message)}}else save();break;
 case 'trip':trip();break;
 case 'day':day=n;active=firstStop();trip();break;
 case 'atlas':atlasModal();break;
 case 'fit':fitModal();break;
 case 'openingRefresh':await openingRefresh();break;
 case 'atlasZoom':{const wrap=$('.atlas-map-wrap'),btn=$('[data-a=atlasZoom]');if(wrap&&btn){const z=wrap.classList.toggle('zoomed');btn.setAttribute('aria-pressed',String(z));btn.textContent=z?'还原图示':'放大图示 ↗';if(z)wrap.scrollLeft=(wrap.scrollWidth-wrap.clientWidth)/2;else wrap.scrollLeft=0}break}
 case 'atlasDay':sheet.close();day=n;active=firstStop();trip();break;
 case 'stop':stop(n);break;
 case 'done':if(!plan.demo&&plan.release_checked){await markVisit();break}snapshot();selected().done=!selected().done;active=firstStop();progressOnly('样册进度已更新');break;
 case 'lock':snapshot();selected().locked=!selected().locked;progressOnly(selected().locked?'已锁定时间':'已解除锁定');break;
 case 'booking':snapshot();selected().reserved=!selected().reserved;progressOnly(selected().reserved?'已标记预订完成':'已取消预订标记');break;
 case 'swap':if(selected()&&!isFixed(selected()))swap();else say('固定交通、预约或住宿不能随意换站。');break;
 case 'map':openMap();break;
 case 'mapAt':{const [di,ni]=val.split(',').map(Number);openMap(plan.days[di]?.items[ni]);break}
 case 'copyPlace':{const x=mapTarget||selected();try{await navigator.clipboard.writeText([x.query_city||plan.city,x.navigation?.point?.name||x.name,x.address||x.navigation?.point?.address||''].filter(Boolean).join(' '));say('已复制地点与地址')}catch{say('请手动复制地点名称')}}break;
 case 'skip':skipPreview();break;
 case 'modeSwitch':modeSwitch();break;
 case 'skipOK':skipConfirmed();break;
 case 'adjust':if(!selected())return say('当天没有可调整的站点');delay=30;adjust();break;
 case 'delay':delay=n;adjust();break;
 case 'apply':{if(!plan.demo)return;const p=projection();if(!p.failure){snapshot();D().items=p.rows;commit('时间已更新，可撤销')}break}
 case 'undo':if(past){plan=past;past=null;day=Math.min(day,plan.days.length-1);active=firstStop();updateCurrent('已打开上次版本，独立完成状态不覆盖');if(visitAvailable())refreshVisits()}break;
 case 'hotel':hotel();break;
 case 'food':food();break;
 case 'weather':await refreshWeather();break;
 case 'safety':await safetyCard();break;
 case 'prep':await prep();break;
 case 'jump':{const [di,ni]=val.split(',').map(Number);prepJump(di,ni);break}
 case 'copyPrep':await copyPrep();break;
 case 'cost':costs();break;
 case 'amount':amount(val);break;
 case 'deleteCost':{if(!plan.demo)break;const [di,ei]=val.split(',').map(Number);snapshot();plan.days[di].extra.splice(ei,1);commit('已移除开支');costs();break}
 case 'add':addCost();break;
 case 'tips':tips();break;
 case 'export':exportView();break;
 }
}
document.addEventListener('click',e=>{let btn=e.target.closest('[data-a]');if(btn)act(btn.dataset.a).catch(error=>modal('暂时无法完成','<p>'+safe(error.message)+'</p>'+b('close','知道了','cta')))});
sheet.addEventListener('close',clearAccessGuide);
sheet.addEventListener('click',e=>{if(e.target===sheet){let r=sheet.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)sheet.close()}});
window.addEventListener('pagehide',()=>{
 if(!loading||!paused||!ownsTask(client))return;
 paused.status='可恢复';paused.job=job;write('paused',paused);
 if(live&&client)navigator.sendBeacon('/api/detach',new Blob([JSON.stringify({client,job,attachment})],{type:'application/json'}));
});
window.addEventListener('pageshow',event=>{
 if(event.persisted&&live&&paused?.status==='可恢复'&&paused.client&&ownsTask(paused.client,paused.attachment)){turn++;loading=false;void generate(true)}
});
async function bootRuntime(){
 if(localCandidate){
  root.innerHTML='<div class="wrap"><p role="status">正在核对本机服务与当前手册版本…</p></div>';
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),2500);
  try{const response=await fetch('/api/health',{cache:'no-store',signal:controller.signal});const state=await response.json();const build=document.querySelector('meta[name="suifeng-build"]')?.content;live=!!(response.ok&&state.product==='suifeng-local-runtime-v1'&&build&&state.source_sha256===build);if(!live)runtimeIssue='本机服务与界面版本不匹配，暂仅样册；请从启动器打开当前版本。';}
  catch{runtimeIssue='未连接可验证的本机服务，暂仅样册；请从启动器打开当前版本。';}
  finally{clearTimeout(timeout)}
  if(!live&&!paused?.form?.city&&!form.city)form.city='珠海';
 }
 home();
 if(live&&autoReconnect&&paused?.status==='可恢复'&&paused.client)void generate(true);
}
bootRuntime();
