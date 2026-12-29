"use strict";
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>'"]/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const paths = {
  desk:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  history:"M3 10a9 9 0 1 1 2 8 M3 4v6h6 M12 7v6l3 2",
  route:"M8 3h8v6H8z M12 9v4 M5 16v-3h14v3 M2 16h6v5H2z M16 16h6v5h-6z",
  wallet:"M20 8H5a2 2 0 0 1 0-4h13v4 M3 6v12a2 2 0 0 0 2 2h15V8 M21 12h-5v4h5z",
  sync:"M20 11A8 8 0 0 0 6 6L3 9m0-6v6h6 M4 13a8 8 0 0 0 14 5l3-3m0 6v-6h-6",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M9 9a3 3 0 1 1 4 3l-1 1v1m0 3h.01",
  play:"M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0 M10 8l6 4-6 4z",
  code:"M7 7l-5 5 5 5 M17 7l5 5-5 5 M14 4l-4 16",
  pen:"M15 5l4 4M4 15 16 3a2 2 0 0 1 3 0l2 2a2 2 0 0 1 0 3L9 20l-6 1z",
  test:"M9 3h6 M10 3v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3 M8 14h8",
  shield:"M12 2 3.5 6v5c0 5 4 9 8.5 11 4.5-2 8.5-6 8.5-11V6z M8.5 12l2.4 2.4 4.6-5",
  tune:"M3 6h5m4 0h9 M3 18h10m4 0h4 M12 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M17 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
  arrow:"M4 12h16 M14 6l6 6-6 6", right:"M9 5l7 7-7 7", close:"m6 6 12 12 M18 6 6 18",
  done:"M4 5h16v14H4z M4 13h5l1 2h4l1-2h5 M12 2v9m-3-3 3 3 3-3",
  extract:"M5 3h10l4 4v14H5z M9 11h6M9 16h5 M14 3v5h5",
  reason:"M9 17c0-4-4-4-4-8a7 7 0 0 1 14 0c0 4-4 4-4 8zM10 21h4",
  copy:"M9 9h12v12H9zM15 5V3H3v12h2"
};
const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[key]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach(node=>node.insertAdjacentHTML("afterbegin",icon(node.dataset.icon)));
const badge = role => `<span class="badge ${role}">${icon(({write:"pen",review:"shield"})[role]||role)}</span>`;
const states = {waiting:"等待中",running:"执行中",ok:"已完成",rejected:"审查未通过",blocked:"未执行",interrupted:"已中断",error:"执行失败"};
const status = key => `<span class="status ${key}">${states[key]}</span>`;
const label = {desk:"工作台",runs:"任务记录",routes:"模型与技能",gateway:"套餐网关",billing:"用量与费用",job:"任务详情"};
Object.assign(label,{control:"总控台",hub:"资源中心"});
const models = {"deepseek-v4-flash":"DeepSeek Flash","deepseek-v4-pro":"DeepSeek Pro"};
Object.assign(models,{"seed-2-2-preview":"豆包 2.2 Turbo","Doubao-Seed-Code":"Seed Code","glm-5.3-flash":"GLM-5.3-Flash","qwen4-35b-a3b":"Qwen4-35B-A3B"});
const harness = {pi:"Pi",opencode:"OpenCode","opencode-acp":"OpenCode ACP","doubao-cli":"豆包 CLI","trae-cli":"TRAE CLI"};
Object.assign(models,{"qwenwork/flash":"千问办公标准","trae-cn/Doubao-Seed-Code":"TRAE Seed Code"});
Object.assign(models,{"qwenwork/deepseek-flash":"千问办公 DeepSeek Flash","trae-cn/glm-5.3-flash":"TRAE GLM-5.3-Flash","seed-lite-7b":"豆包 2.1 Lite","glm-4.7-flash":"GLM-4.7-Flash"});
harness.magpie="喜鹊";
const channels={cash:"按量付费",credits:"套餐积分",free:"夜间自配","glm-free":"智谱免费",pack:"智谱体验包"};
const channelName=r=>r.harness==="magpie"?(r.model.startsWith("qwenwork/")?"千问办公额度":"TRAE 积分"):r.kind==="credits"?(r.harness==="trae-cli"?"TRAE 积分":"豆包额度"):channels[r.kind];
const pair = r => esc((models[r.model]||r.model||"豆包")+" · "+harness[r.harness]);
const num = n => Number(n).toLocaleString("zh-CN");
const money = (micro,digits=6) => "¥"+Number((micro/1e6).toFixed(digits));
const stamp = date => date.slice(5,16).replace("T"," ");
const row = (key,value) => `<div class="row"><span>${key}</span><strong>${value}</strong></div>`;
const intro = (title,desc,action="") => `<div class="row intro"><div><h1>${title}</h1><p>${desc}</p></div>${action}</div>`;
let data, current, ticket, poll, timer, toastTimer, generation=0, suggestion=0;
const form = () => ({text:$("text").value,role:$("role").value,via:$("via").value,review:$("review").checked,guide:$("guide").checked,limit:Number($("limit").value)});
function notify(msg) {
  clearTimeout(toastTimer);
  $("toast").textContent=msg; $("toast").hidden=false;
  toastTimer=setTimeout(()=>$("toast").hidden=true,4500);
}
async function api(path,body={}) {
  let res;
  try {
    res=await fetch("/api/"+path,{method:"POST",headers:{"Content-Type":"application/json","X-Duo":document.querySelector('meta[name=session]').content},body:JSON.stringify(body)});
  } catch {
    $("link").textContent="连接中断"; $("link").className="";
    throw Error("本机连接中断，请重新启动工作台。已派单请先查任务记录。");
  }
  const value=await res.json();
  if (!res.ok) throw Error(value.error||"操作失败");
  $("link").textContent="本机已连接"; $("link").className="online";
  return value;
}
function setup() {
  for (const [key,g] of Object.entries(data.guides)) $("role").add(new Option(g[0],key));
  for (const [key,r] of Object.entries(data.routes)) {
    if (r.priced) $("via").add(new Option(channelName(r)+" · "+(models[r.model]||r.model)+(["cash","pack","glm-free"].includes(r.kind)?" · "+harness[r.harness]:r.harness==="trae-cli"?"（需会员）":""),key));
  }
}
function node(role,title,detail,tag="") {
  return `<div class="node">${badge(role)}<div><h3>${title}</h3><small>${detail}</small>${tag?`<span class="tag">${tag}</span>`:""}</div></div>`;
}
async function suggest() {
  const id=++suggestion;
  try {
    const s=await api("suggest",form());
    if (id!==suggestion) return;
    const g=data.guides[s.role], r=data.routes[s.via];
    $("review").closest(".option").hidden=s.role==="review";
    const cli=r.kind==="credits", unit=cli?"字符":"token";
    $("reviewTip").textContent=cli?"同一套餐再派一次":r.kind==="free"?"另开免费会话":"用新的上下文检查结果";
    $("limitLabel").textContent=cli?"单步返回上限（字符）":"单步输出上限（token）";
    $("guideText").textContent=s.guide ? (s.choice ? s.choice.skill+" "+s.choice.instruction : g[1]+" · "+g[2]) : "仅使用角色说明和任务原文。";
    $("steps").textContent=s.review?"2 步协作":"单步执行";
    $("flow").innerHTML=node(s.role,g[0],pair(r),s.guide?esc(s.choice?.skill||g[1]):"基础指令")+
      (s.review?node("review","独立审查",pair(data.routes[s.reviewer]),"检查遗漏与风险"):"")+
      node("done","交付结果",s.review?"保留原始产出和审查意见":"保留执行结果，支持一键复制");
    $("summary").innerHTML=row("额度来源",channelName(r))+(s.choice?"<p>"+esc(s.choice.reason)+"</p>":"")+row("派单次数",`最多 ${s.review?2:1} 次`)+row("总返回上限",num(s.limit+(s.review?Math.min(1024,s.limit):0))+" "+unit)+
      (r.kind==="free"?'<p>仅北京时间 23:00–次日 07:00 可派单</p>':r.harness==="trae-cli"?'<p>上次 TRAE 提示需会员。已有积分也可能无法使用 CLI。</p>':"");
  } catch(e) {notify(e.message)}
}
function change() {
  ++suggestion; clearTimeout(timer);
  $("count").textContent=num($("text").value.length)+" / 19,000";
  timer=setTimeout(suggest,140);
}
$("compose").oninput=change;
$("handoff").onclick=async()=>{
  if(!$("text").value.trim())return notify("请先填写任务描述");
  try{
    const s=await api("suggest",form()), g=data.guides[s.role];
    const prompt=s.choice?(s.choice.instruction?s.choice.instruction+"\n":"")+s.text:s.text+(s.guide?"\n\n交付要求\n"+g[2]:"");
    await navigator.clipboard.writeText(prompt);
    notify("已复制任务和指引，可粘贴到千问办公或智谱。未提交或扣费。");
  }catch(e){notify("复制失败，请手动复制任务。")}
};
const examples={
  code:"写一个 Python 函数，去掉列表里的重复整数，保持原有顺序。给出空列表和负数的测试示例。",
  write:"为面向大学生的编程社团写一则 100 字以内的招新文案。欢迎零基础的新同学，语气自然，不虚构活动时间。",
  test:"设计测试用例，验证多人同时点击确认时，同一张订单最多扣一次款。每条给出操作和预期结果。"
};
document.querySelectorAll("[data-example]").forEach(b=>b.onclick=()=>{
  $("text").value=examples[b.dataset.example]; $("role").value="auto";
  change(); $("text").focus();
});
function dialog(title,body,paid=false) {
  $("dialogTitle").textContent=title;
  $("body").innerHTML=body;
  $("confirm").hidden=!paid;
  $("cancel").textContent=paid?"返回修改":"知道了";
  $("modal").showModal();
}
$("close").onclick=$("cancel").onclick=()=>$("modal").close();
$("modal").onclose=()=>{ticket=null};
$("compose").onsubmit=async event=>{
  event.preventDefault();
  $("preview").disabled=true;
  try {
    ticket=await api("preview",form());
    const p=ticket;
    const r=p.plan[0],cli=p.kind==="credits",free=p.kind==="free";
    const pack=p.kind==="pack", glmFree=p.kind==="glm-free";
    const dest=pack||glmFree?"智谱官方标准 API":r.harness==="magpie"?channelName(r)+"对应的账号（经本机喜鹊社区插件，非官方，可能消耗积分）":cli?harness[r.harness]+" 当前登录的账号":free?"用户自配的千问服务":"DeepSeek 官方 API";
    const rate=pack?"限 GLM-5.3-Flash。余量由本机估算，抵扣失败可能扣现金，按原价预占，每日上限 ¥0.20。":glmFree?"GLM-4.7-Flash 免费，可能限流。":cli?"使用客户端现有额度。单次派单可能包含多次内部请求，字符数仅限制接收结果，无法限定积分。客户端可能保存会话。":
      free?"夜间路由默认未配置，启用前请自行核对额度和服务条款。":row("高峰价预占上界",money(p.micro))+"实际费用按供应商用量结算，审查输入按最大体积估算。每日 ¥5，每月 ¥100。";
    $("confirm").textContent=pack?"确认使用体验包":cli?"确认使用套餐":free||glmFree?"确认免费派单":"确认付费派单";
    dialog(p.available?"确认派单":"服务未配置或不在可用时段",`<p>发送到 ${dest}。预览 5 分钟内有效，任务和结果保存在本机。</p>`+
      p.plan.map((step,i)=>`<div class="row"><b>${i+1}. ${data.guides[step.role][0]}</b><small>${pair(step)} · ${num(step.limit)} ${cli?"字符":"token"}</small></div>
      <details ${i===0?"open":""}><summary>查看任务与指引${i?"（另附上一步完整产出）":""}</summary><pre>${esc(p.instructions[i])}</pre></details>`).join("")+
      `<div class="note">${row("派单上限",p.max_requests+" 次")}${rate}
      ${p.kind==="cash"?"":"发送失败即停，不改派其他来源。"}请勿发送密钥或个人资料。</div>`,p.available);
  } catch(e){notify(e.message)}finally{$("preview").disabled=false}
};
async function dispatch(demo) {
  const button=$(demo?"demo":"confirm");
  if(button.disabled) return;
  button.disabled=true;
  try {
    const job=demo ? await api("demo") : await api("start",{id:ticket.id,form:form(),confirmed:true});
    const field=$("text");
    if(!demo && field.dataset.deskTask && field.value===field.personalDeskDraft){
      window.personalDeskJob={id:job.id,task:field.dataset.deskTask};
      delete field.dataset.deskTask;delete field.personalDeskDraft;
    }
    $("modal").close(); location.hash="job/"+job.id;
  } catch(e) {
    $("modal").close(); notify(e.message);
  } finally {button.disabled=false}
}
$("demo").onclick=()=>dispatch(true);
// 工作台只读取当前已关联单子的状态。提示、回复、地址与鉴权数据都留在本页面。
window.personalDeskStatus=async id=>{
  if(window.personalDeskJob?.id!==id)return null;
  const job=await api("job",{id});
  return {id,state:job.state,steps:job.plan.map(({id,role,model,harness,needs})=>{
    const result=job.results[id];
    return {id,role,model,harness,needs,status:result?.status,tokens:result?.usage?.total_tokens};
  })};
};
$("confirm").onclick=()=>dispatch(false);
$("help").onclick=()=>dialog("使用说明",`<h3>先体验一轮</h3><p>免费演练只使用固定的 double 函数示例和本地模拟回答，通过真实 OpenCode 与 Pi 交接。不会提交输入框内容。</p>
<h3>发送自己的任务</h3><p>自动匹配使用套餐、免费模型或已配置的智谱体验包。预览可核对外发范围，点击确认后才会发送。官方 CLI 在独立的空目录中运行，可能保留会话。请只提交可外发的文字和代码片段。</p>
<h3>使用千问办公或智谱</h3><p>点击「复制到其他客户端」，将任务与交付要求粘贴到已登录的应用。请在应用内查看当前权益。</p>
<h3>查看结果</h3><p>任务记录保留本机工作台派单。命令行的模型调用也会计入用量与费用。操作中断请先查记录和费用，服务不会自动重试。</p>`);


function list(rows) {
  return rows.map(r=>`<button class="entry" data-job="${r.id}">${badge(r.role)}
    <b>${r.demo?'<span class="tag">演练</span> ':''}${esc(r.text)}</b><small>${stamp(r.started)}</small>${status(r.state)}${icon("right")}</button>`).join("")||'<div class="empty">暂无任务记录</div>';
}
function historyPage() {
  $("page").innerHTML=intro("任务记录","最近 100 张本机工作台任务单，点击可查看原文和各步产出。",'<input id="search" placeholder="搜索任务" aria-label="搜索任务">')+
    `<div id="list" class="list panel">${list(data.history)}</div>`;
  $("search").oninput=()=>{
    const term=$("search").value.trim().toLowerCase();
    $("list").innerHTML=list(data.history.filter(r=>r.text.toLowerCase().includes(term)));
  };
}
function routePage() {
  const combos=Object.values(data.routes).sort((a,b)=>b.priced-a.priced).map(r=>
    `<div class="line row"><div><b>${pair(r)}</b><br><small>${esc(r.model||"待设置模型 ID")} · ${esc(new URL(r.base).hostname)}</small></div>
    <span class="status ${r.priced&&r.installed&&r.night&&r.harness!=="trae-cli"?"ok":"waiting"}">${!r.priced?"仅候选":!r.installed?"未安装":r.harness==="trae-cli"?"需会员":channelName(r)}</span></div>`).join("");
  const skills=Object.values(data.guides).map(g=>`<div class="line"><b>${g[0]} · ${g[1]}</b><p>${g[2]}</p></div>`).join("");
  $("page").innerHTML=intro("模型与技能","按任务、验收记录、耗时和额度选择组合。预览前可改选。")+
    `<section class="panel offers"><h2>套餐与活动</h2>
    <p>多套餐分工会先检查可用额度。审查沿用同一来源，失败不转付费。<a href="#gateway">查看套餐网关 ↗</a></p>
    <div class="line"><b>千问办公</b><p>通过喜鹊调用标准模式。活动资格和第三方调用扣分以账号实况为准。<a target="_blank" rel="noreferrer" href="https://qwenwork.cn/app">打开千问办公 ↗</a>　<a target="_blank" rel="noreferrer" href="https://docs.qwenwork.cn/activity/Standard">查看适用条件 ↗</a></p></div>
    <div class="line"><b>TRAE</b><p>通过喜鹊调用 Seed Code。原厂 CLI 仍需会员。<a target="_blank" rel="noreferrer" href="https://docs.trae.cn/ide_limited-time-discount-for-builtin-models">模型折扣 ↗</a>　<a target="_blank" rel="noreferrer" href="https://docs.trae.cn/ide_plans-and-billing">签到与积分规则 ↗</a></p></div>
    <div class="line"><b>智谱 GLM</b><p>智谱标准 API 可选体验包或免费 Flash。TRAE 内的 GLM 使用 TRAE 积分。<a target="_blank" rel="noreferrer" href="https://docs.bigmodel.cn/cn/coding-plan/tool/others">支持的工具 ↗</a>　<a target="_blank" rel="noreferrer" href="https://bigmodel.cn/console/overview">查看智谱权益 ↗</a></p></div>
    <small>活动以官网和登录账号的实时显示为准。本机估算见套餐网关。</small></section>
    <div class="grid"><section class="panel"><h2>模型与执行器</h2><p>只有选择按量付费才使用 DeepSeek API。已安装的客户端可能仍需登录或订阅。</p>${combos}</section>
    <section class="panel"><h2>技能指引</h2><p>手选时使用下列模板。自动分工对比基础角色和简短技能指引，以派单预览为准。</p>${skills}</section></div>`;
}
function gatewayPage(ver) {
  const g=data.gateway;
  const card=(alias,title,desc)=>{
    const a=g.accounts[alias], listed=g.models.includes(data.routes[alias].model);
    return `<section class="panel"><div class="row"><h2>${title}</h2><span class="status ${listed&&a?.value>0?"ok":"waiting"}">${listed?"已列出":"待连接"}</span></div>
      <div class="big">${a?num(a.value)+" <small>"+esc(a.unit)+" 剩余</small>":"暂无读数"}</div>
      <p>${desc}</p><small>${a?"读取于 "+esc(stamp(a.readAt)):"等待读取额度"}</small></section>`;
  };
  $("page").innerHTML=intro("套餐网关","喜鹊 · "+esc(g.state)+" · 仅限本机，额度由社区插件读取。",'<button class="white" id="checkQuota">刷新额度</button>')+
    `<div class="grid">${card("qwenwork","千问办公","标准模式 · DeepSeek Flash") }${card("trae-cn","TRAE 国内版","Seed Code · GLM-5.3-Flash")}</div>
    <section class="panel"><div class="row"><h2>智谱 · GLM-5.3-Flash 体验包</h2><small>标准 API</small></div>
    <div class="big">${data.pack?.configured?num(data.pack.remaining):"待配置"} <small>token 本机估算剩余</small></div>
    <p>到期日 ${esc(data.pack?.expiry||"未填")} 起停用。今日按未抵扣计 ${money(data.pack?.risk||0)} / ¥0.20。实际抵扣与扣款请查智谱账单。</p></section>
    <section class="panel"><h2>自动分工</h2><p>北京时间 23:00–次日 07:00，写作和提取优先走免费 Qwen。其他组合根据近 30 天同类题的验收、耗时、故障和消耗动态排序。余额未知的喜鹊账号暂停参选。</p>
    <p>预览确认后锁定来源。独立审查再派一次，失败不换账号。每 30 分钟按需更新读数，实际积分以客户端为准。</p></section>
    <section class="panel"><h2>供其他本机软件调用</h2><p>选择 OpenAI 兼容的 Chat Completions。基础地址为 <code>http://127.0.0.1:17864/v1</code>，模型名照下方填写。</p>
    <p>临时密钥仅允许一个模型，有效期一小时。持钥软件可直接发任务并消耗积分，无需工作台确认。请只交给可信本机软件，关闭自动重试。外部直连订阅的请求请查原客户端。</p>
    ${g.models.map(m=>`<div class="line row"><code>${esc(m)}</code><button class="white" data-issue="${esc(m)}">复制一小时密钥</button></div>`).join("")}
    <small>豆包和夜间 Qwen 仅支持纯文本。夜间 Qwen 的时段限制也适用于外部调用。</small></section>`;
  $("checkQuota").disabled=g.state==="正在核对";
  $("checkQuota").onclick=async()=>{
    try{await api("gateway",{refresh:true});if(ver===generation)await render()}catch(e){notify(e.message)}
  };
  if(g.state==="正在核对")poll=setTimeout(()=>{if(ver===generation)render()},2200);
  document.querySelectorAll("[data-issue]").forEach(b=>b.onclick=async()=>{
    b.disabled=true;
    try {
      const r=await api("key",{model:b.dataset.issue,confirmed:true});
      await navigator.clipboard.writeText(r.key);
      notify("已复制 "+b.dataset.issue+" 专用密钥，一小时后失效。");
    }catch(e){notify("未能复制密钥，请检查网关或剪贴板权限。")}
    finally {b.disabled=false}
  });
}
function budgetBar(title, value, limit) {
  return `<section class="panel"><h2>${title}</h2><div class="big">${money(value)} <small>/ ${money(limit)}</small></div><progress value="${value}" max="${limit}"></progress><small>剩余 ${money(Math.max(0,limit-value))}</small></section>`;
}
function costPage(){
  const b=data.budget;
  const runStatus={returned:"已返回",started:"已发起，待确认",unsent:"未发出",uncertain:"未确认，请查客户端"};
  const runs=b.quota.map(r=>`<tr><td>${stamp(r.started)}</td><td>${pair(r)}</td><td>${channelName(r)}</td><td>${runStatus[r.state]}</td></tr>`).join("");
  const rows=b.rows.map(r=>`<tr><td>${r.id}</td><td>${stamp(r.started)}</td><td>${esc(r.actual||r.model)} · ${esc(harness[r.harness]||r.harness)}</td><td>${num(r.hit)}</td><td>${num(r.miss)}</td><td>${num(r.output)}</td><td>${money(r.held)}</td><td>${r.finished?money(r.expected_nano/1000,9):"待核"}</td></tr>`).join("");
  $("page").innerHTML=intro("用量与费用","按北京时间统计本机 DuoAgent 的用量，含命令行调用。",'<a class="white" href="https://platform.deepseek.com/usage" target="_blank" rel="noopener noreferrer">DeepSeek 用量 ↗</a>')+
    `<div class="grid">${budgetBar("今日预算占用",b.day_micro,b.day)}${budgetBar("本月预算占用",b.month_micro,b.month)}</div>
    <section class="panel"><h2>套餐与免费调用</h2><p>最近 100 次派单。实际积分以原客户端为准，不计入现金预算。</p>
    ${runs?`<div class="tablewrap"><table><thead><tr><th>开始时间</th><th>模型与执行器</th><th>来源</th><th>状态</th></tr></thead><tbody>${runs}</tbody></table></div>`:'<div class="empty">暂无套餐派单</div>'}</section>
    <section class="panel"><h2>API 预算明细</h2><p>最近 100 次。智谱体验包按未抵扣原价估算，包含在总预算内。按高峰价占用预算，未决请求保留预占。分时估算按工作日和周末计算，实际扣款请查供应商账单。</p>
    <div class="tablewrap"><table><thead><tr><th>编号</th><th>开始时间</th><th>模型与执行器</th><th>命中</th><th>未命中</th><th>输出</th><th>占用</th><th>分时估算</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
function output(job,index) {
  const step=job.plan[index], part=job.results[step.id];
  const usage=part.usage;
  const tokens=usage?.prompt_tokens?` · 输入 ${num(usage.prompt_tokens)} / 输出 ${num(usage.completion_tokens)} token`:"";
  return `<div class="panel output"><div class="row"><div class="flex">${badge(step.role)}<div><h2>${data.guides[step.role][0]}</h2><small>${pair(step)}${tokens}</small></div></div>
    <div class="flex">${status(part.status)}${part.output?`<button data-copy="${step.id}" title="复制结果">${icon("copy")}复制</button>`:""}</div></div>
    ${part.output?`<pre>${esc(part.output)}</pre>`:""}
    ${part.error?`<div class="note warning">${esc(part.error)}。请查看用量后再决定是否重试。</div>`:""}
    ${part.status==="running"?"<p>正在等待执行器返回…</p>":""}</div>`;
}
async function jobPage(id,version) {
  const job=await api("job",{id});
  if(version!==generation)return;
  current=job;
  const demo=job.demo;
  const title=demo?"免费演练":"任务详情";
  const duration=job.finished?` · 耗时 ${((Date.parse(job.finished)-Date.parse(job.started))/1000).toFixed(1)} 秒`:"";
  const requests=job.requests??Object.values(job.results).reduce((n,r)=>n+(r.requests||0),0);
  const msg=demo?"固定示例和模拟回答，使用本机执行器。未调用付费模型。":`${channels[job.kind]||"按量付费"} · 已记录 ${requests} 次派单 · ${stamp(job.started)}${duration}`;
  const details=$("page").querySelector("details")?.open;
  $("page").innerHTML=intro(title,msg,`<a class="white" href="#desk">返回工作台</a>`)+
    `<div class="panel"><div class="row"><h2>任务原文</h2>${status(job.state)}</div><pre>${esc(job.form.text)}</pre>
    ${job.error?`<div class="note warning">${esc(job.error)}</div>`:""}
    ${job.state==="rejected"?'<div class="note warning">审查未通过，请先查看修改意见。未自动重试。</div>':""}
    <div class="row line"><details ${details?"open":""}><summary>查看指引</summary><pre>${esc(job.instructions.join("\n\n"))}</pre></details>
    <button id="reuse" class="white">${demo?"用示例新建":"复用任务"}</button></div></div>`+job.plan.map((_,i)=>output(job,i)).join("");
  $("reuse").onclick=()=>{
    for(const [name,value] of Object.entries(job.form)) {
      const el=$(name);
      if(el.type==="checkbox")el.checked=value;else el.value=value;
    }
    location.hash="desk"; change();
  };
  if(job.state==="running") poll=setTimeout(()=>jobPage(id,version).catch(e=>notify(e.message)),1000);
  else refreshSidebar().catch(e=>notify(e.message));
}
document.addEventListener("click",async e=>{
  const entry=e.target.closest("[data-job]"), copy=e.target.closest("[data-copy]");
  if(entry)location.hash="job/"+entry.dataset.job;
  if(copy){
    try{await navigator.clipboard.writeText(current.results[copy.dataset.copy].output);notify("结果已复制")}
    catch{notify("请选中文本并按 Ctrl+C 复制")}
  }
});
async function refreshSidebar(){
  const home=await api("home");
  const first=!data;
  data=home;
  if(first)setup();
  const b=data.budget;
  $("mini").innerHTML=`<div class="row">今日预算占用 ${icon("right")}</div><progress value="${b.day_micro}" max="${b.day}"></progress><b>${money(b.day_micro)}</b> <small>/ ${money(b.day)}</small>`;
  $("recent").innerHTML=data.history.length?list(data.history.slice(0,4)):'<div class="empty">还没有任务，点击「免费演练」体验执行和审查。</div>';
}
async function watchHistory(ver){
  if(ver!==generation)return;
  try {
    await refreshSidebar();
    if(ver!==generation)return;
    if($("search"))$("search").oninput();
    if(data.history.some(r=>r.state==="running"))poll=setTimeout(()=>watchHistory(ver),3000);
  }catch(e){notify(e.message)}
}
async function refreshMatch(ver){
  if(ver!==generation)return;
  try{
    const g=await api("gateway");
    if(ver!==generation)return;
    if(g.state==="正在核对"){poll=setTimeout(()=>refreshMatch(ver),2500);return}
    data.gateway=g;
    if(!$("modal").open)await suggest();
  }catch(e){notify(e.message)}
}
async function render(){
  clearTimeout(poll);
  const ver=++generation;
  const [raw,id]=location.hash.slice(1).split("/");
  const name=Object.hasOwn(label,raw)?raw:"control";
  $("modal").close();
  document.title=label[name]+" · DuoAgent";
  $("crumb").innerHTML=name==="job"?'<a href="#runs">任务记录</a><span>/</span>任务详情':label[name];
  document.querySelectorAll("nav a").forEach(a=>a.classList.toggle("active",a.hash==="#"+(name==="job"?"runs":name)));
  $("desk").hidden=name!=="desk";
  $("page").hidden=name==="desk";
  $("page").innerHTML="";
  try{
    if(["desk","gateway"].includes(name)) await api("wake");
    await refreshSidebar();
    if(ver!==generation)return;
    if(name==="control"||name==="hub")return await controlPage(ver,name);
    if(name==="job")return await jobPage(id,ver);
    if(name==="desk"){
      await suggest();
      if(data.gateway.state==="正在核对")poll=setTimeout(()=>refreshMatch(ver),2500);
    }
    if(name==="routes")routePage();
    if(name==="gateway")gatewayPage(ver);
    if(name==="billing")costPage();
    if(name==="runs")historyPage();
    if(data.history.some(r=>r.state==="running"))poll=setTimeout(()=>watchHistory(ver),3000);
  }catch(e){
    notify(e.message);
    $("page").innerHTML=`<div class="panel">${esc(e.message)} <a href="#desk">返回工作台</a></div>`;
  }
}
$("refresh").onclick=()=>{render();notify("正在刷新本机数据")};
window.onhashchange=()=>{window.scrollTo(0,0);render()};
render();
