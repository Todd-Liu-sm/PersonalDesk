"use strict";
let pickedRun="", cachedSample=null, controlStamp="";
const originNames={auto:"自动派单",desk:"工作台",git:"Git 协作",scan:"模型巡检",control:"设置"};
const offerNames={offer_trae:"TRAE 模型折扣",offer_trae_points:"TRAE 积分规则",offer_qwen:"千问办公权益",offer_qwen_standard:"千问标准模式"};
function overview(state) {
  const groups=new Map();
  for(const item of state.events){
    const id=item.source+"/"+item.job;
    if(!groups.has(id))groups.set(id,[]);
    groups.get(id).unshift(item);
  }
  const pairs=Array.from(groups);
  const selected=groups.get(pickedRun)||pairs[0]?.[1]||[];
  const latest=selected.at(-1);
  const passed=state.outcomes.filter(x=>x.score===1).length;
  const judged=state.outcomes.filter(x=>x.score!==null).length;
  const listed=Object.values(state.scan.inventory||{}).flat().length;
  const recent=pairs.slice(0,20).map(([key,list])=>{
    const x=list.at(-1);
    return `<button class="runpick ${selected===list?"on":""}" data-run="${esc(key)}"><b>${esc(originNames[x.source]||x.source)}</b><small>${stamp(x.at)}</small><span>${esc(x.stage)} · ${esc(x.job.slice(0,8))}</span></button>`;
  }).join("");
  const stages=selected.map((x,i)=>`<li class="${/失败|停止|退回|异常|无效|受阻/.test(x.stage)?"bad":i===selected.length-1?"present":""}"><time>${esc(x.at.slice(11,19))}</time><div><strong>${esc(x.stage)}</strong><p>${esc(x.detail)}</p></div></li>`).join("");
  const rows=state.outcomes.map(o=>`<tr><td>#${o.id}</td><td>${stamp(o.at)}</td><td>${esc(data.guides[o.role]?.[0])}</td><td>${esc(o.model)} · ${esc(o.harness)}</td><td>${o.seconds.toFixed(1)} 秒</td><td>${o.cost===null?"未知":esc(o.cost+" "+o.unit)}</td><td>${!o.ok?"调用失败":o.score===null?"待验收":o.score?"已通过":"退回"}</td></tr>`).join("");
  return intro("总控台","本机执行记录 · 页面可见时每 5 秒刷新",'<a class="primary go" href="#desk">新建任务 ＋</a>')+
    `<div class="pulse">
    <section><small>近期派单验收</small><b>${passed} / ${judged}</b><span>最近 ${state.outcomes.length} 单中已判分</span></section>
    <a href="#hub"><small>账号目录 · 含暂存 ↗</small><b>${listed} 项</b><span>${state.paused?"巡检暂停":state.scan.at?"上次巡检 "+stamp(state.scan.at):"等候首次巡检"}</span></a>
    <a href="#gateway"><small>智谱体验包 ↗</small><b>${num(data.pack.remaining)}</b><span>token 本机估算剩余</span></a>
    <a href="#hub"><small>藏页 · 共享中心 ↗</small><b>${Object.keys(state.library.skills).length} 项技能</b><span>${Object.keys(state.library.services).length} 项 MCP 服务</span></a></div>
    <section class="panel stagepanel"><div class="row"><h2>执行轨迹</h2><small>按最近活动排序</small></div>
    <div class="runview"><div class="runlist">${recent||"暂无记录"}</div><div class="trace">
    ${latest?`<div class="row"><h3>${esc(originNames[latest.source])} · ${esc(latest.job.slice(0,8))}</h3><small>${selected.length} 条事件</small></div>
    <ol>${stages}</ol>${latest.source==="desk"?'<a href="#job/'+encodeURIComponent(latest.job)+'">查看任务结果 ↗</a>':""}`:"实际执行后会在这里显示进度。"}
    </div></div></section>
    <section class="panel"><h2>自动派单与验收</h2><div class="tablewrap"><table><thead><tr><th>票号</th><th>时间</th><th>任务类型</th><th>模型与执行器</th><th>用时</th><th>消耗</th><th>结果</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
function memoryRows(){
  if(!cachedSample)return '<p>手动采样已知客户端及其辅助进程，按私有工作集排序。</p>';
  const codex=cachedSample.rows.find(x=>x.name==="ChatGPT / Codex");
  const hint=codex?.detail.includes("npx ")&&!codex.detail.includes("按需入口")?
    '<p class="probe">Codex 仍有旧启动链。保存工作并完全退出再打开，随后刷新入口状态并重新采样。</p>':"";
  return '<small>采样时间 '+esc(stamp(cachedSample.at))+' · 单位 MiB</small><p>按私有工作集排序。提交量也包括暂时不在物理内存中的分配。</p>'+hint+cachedSample.rows.map(x=>`<div class="memrow"><b>${esc(x.name)}</b><progress max="${Math.max(1,cachedSample.rows[0].mb)}" value="${x.mb}"></progress><b>${x.mb}</b><small>${x.count} 个进程 · 私有提交 ${x.commit} MiB · ${esc(x.detail)}</small></div>`).join("");
}
function serviceRows(m){
  if(!m.items.length)return "<p>本机尚未安装按需入口。</p>";
  const labels={codex:"Codex",opencode:"OpenCode",dsh:"DSH"};
  const clients=Object.keys(labels).map(key=>{
    const n=m.items.reduce((sum,item)=>sum+item.clients.filter(x=>x===key).length,0);
    return `<span>${labels[key]} · ${n? n+" 个入口":"未连接"}</span>`;
  }).join("");
  return `<div class="serviceClients">${clients}</div>`+m.items.map(item=>{
    const options=[...new Set([...m.intervals,item.seconds])].sort((a,b)=>a-b).map(t=>`<option value="${t}" ${t===item.seconds?"selected":""}>${t<120?t+" 秒":t/60+" 分钟"}</option>`).join("");
    return `<div class="line serviceRow"><div><b>${esc(item.name)}</b>
      <p>${item.clients.length?`待命 ${item.clients.length-item.live} · 后端运行 ${item.live}`:"暂无入口"}${item.held?` · 保持会话 ${item.held}`:""}</p></div>
      <select aria-label="${esc(item.name)} 空闲释放" data-idle="${esc(item.name)}">${options}</select></div>`;
  }).join("");
}
function resources(s){
  const l=s.library,a=s.scan,p=a.public||{},last=a.last;
  const toggle=(via,paused)=>`<button class="white" data-toggle="${esc(via)}" data-pause="${!paused}">${paused?"恢复":"暂停"}</button>`;
  const links=(p.offers||[]).map(v=>`<div class="line"><a href="${esc(v.url)}" target="_blank" rel="noreferrer">${esc(offerNames[v.key])} ↗</a> · ${!v.ok?"未读到":v.changed?"页面有变化":"已检查"}<small> ${esc((v.headlines||[]).join("、"))}</small></div>`).join("");
  const flags=Object.entries(data.routes).filter(([,r])=>r.kind!=="cash"&&r.harness!=="trae-cli").map(([v,r])=>`<div class="line row"><div><b>${pair(r)}</b><p>${esc(channelName(r))} · ${s.disabled.includes(v)?"已暂停":"允许参选"}</p></div>${toggle(v,s.disabled.includes(v))}</div>`).join("");
  return intro("资源中心","管理自动分工、活动巡检和藏页连接。暂停只影响后续自动派单。")+
  `<div class="grid hubgrid"><div>
   <section class="panel"><div class="row"><h2>MCP 按需启动</h2><button class="white" id="serviceRefresh">刷新状态</button></div>
   <p>按服务设置空闲释放时间，三个客户端共用。正在执行的请求、未结束的思考和浏览器会话会保留。</p>
   <div id="serviceList">正在读取本机入口…</div></section>
   <section class="panel"><div class="row"><h2>内存占用</h2><button class="white" id="measure">立即采样</button></div><div id="measurement">${memoryRows()}</div></section>
   <section class="panel"><div class="row"><h2>模型与活动巡检</h2>${toggle("scan",s.paused)}</div>
   <p>${s.paused?"已暂停":"每天 12:35 · 每天最多两次订阅测试"} · ${a.at?stamp(a.at):"等待检查"}</p>
   <p>公开来源 ${p.total||0} 个 · ${Object.keys(p.changes||{}).length} 个变化 · ${p.failed?.length||0} 个未读到</p>
   ${links}
   <p>活动条款以官网和账号为准。需新授权或额外付费的项目只记录。</p>
   <h3>账号型号与上次读数</h3>
   ${Object.entries(a.inventory||{}).map(([k,v])=>`<details><summary>${esc(k)} · ${v.length} 项${a.missing?.includes(k)?" · 暂存":""}</summary><p>${esc(v.map(x=>x.split("/").at(-1)).join("、"))}</p></details>`).join("")}
   ${a.missing?.length?"<p>本轮未取到 "+esc(a.missing.join("、"))+"，沿用已有目录。</p>":""}
   ${a.new?.length?"<p>新增 "+esc(a.new.join("、"))+"</p>":""}
   ${last?`<div class="probe"><b>${last.passed?"已通过 · 参与分工":"未通过 · 保留候选"}</b><p>${esc(last.model)}</p>${last.results.map(x=>esc(data.guides[x.role][0]+" · "+x.seconds+" 秒 · "+(x.ok?"通过":"未通过"))).join("<br>")}</div>`:""}
   </section>
   <section class="panel"><div class="row"><h2>藏页 · 共享中心</h2><button id="libraryOpen" class="white" ${l.linked?"":"disabled"}>打开藏页 ↗</button></div>
   <p>${!l.linked?"未绑定本机清单":l.paused?"收录已暂停":"已连接本机清单"} · 这里只展示能力和连接，不复制对话正文。</p>
   <details open><summary>执行指引与本机技能</summary>${Object.entries(l.guides).map(([role,n])=>row(esc(data.guides[role][0]),esc(n)+(Object.hasOwn(l.skills,n)?" · 已登记":" · 内置"))).join("")}</details>
   <details><summary>技能清单 · ${Object.keys(l.skills).length}</summary><p>${esc(Object.keys(l.skills).join("、"))}</p></details>
   <details><summary>MCP 与客户端 · ${Object.keys(l.services).length}</summary>${Object.entries(l.services).map(([k,v])=>`<p><b>${esc(k)}</b> · ${esc(v.join("、"))}</p>`).join("")}</details>
   </section>
   </div>
   <section class="panel"><h2>自动分工范围</h2><p>授权、时段、故障和实测成绩会进一步限制推荐。手动派单不受这里的开关影响。</p>${flags}</section></div>`;
}
async function controlPage(ver,name){
  if(ver!==generation)return;
  if(!document.hidden||!$("page").children.length){
    const s=await api("control");
    if(ver!==generation)return;
    const host=$("page"), pos=host.querySelector(".runlist")?.scrollTop||0;
    const traceScroll=host.querySelector(".trace")?.scrollTop||0;
    const revision=JSON.stringify([s.events[0]?.at,s.outcomes[0]?.id,s.scan.at]);
    if(name==="control"&&host.querySelector(".runlist")){
      if(revision===controlStamp)return scheduleControl(ver,name);
      await refreshSidebar();
      if(ver!==generation)return;
    }
    controlStamp=revision;
    host.innerHTML=name==="control"?overview(s):resources(s);
    if(name==="control"){
      host.querySelector(".runlist").scrollTop=pos;
      host.querySelector(".trace").scrollTop=traceScroll;
      host.querySelectorAll("[data-run]").forEach(b=>b.onclick=()=>{pickedRun=b.dataset.run;controlStamp="";host.querySelector(".trace").scrollTop=0;clearTimeout(poll);controlPage(ver,name).catch(e=>notify(e.message))});
    }else{
      host.querySelectorAll("[data-toggle]").forEach(b=>b.onclick=async()=>{
        try{await api("preferences",{via:b.dataset.toggle,pause:b.dataset.pause==="true"});await render()}catch(e){notify(e.message)}
      });
      $("libraryOpen").onclick=()=>api("library").catch(e=>notify(e.message));
      const list=$("serviceList"), refresh=$("serviceRefresh");
      refresh.onclick=async()=>{
        refresh.disabled=true;
        try{list.innerHTML=serviceRows(await api("services"))}
        catch(e){list.textContent=e.message}
        finally{refresh.disabled=false}
      };
      list.onchange=async e=>{
        const el=e.target;
        if(!el.dataset.idle)return;
        el.disabled=true;
        try{
          await api("idle",{name:el.dataset.idle,seconds:Number(el.value)});
          notify("已更新 "+el.dataset.idle+" 的释放时间");
        }catch(err){notify(err.message);if(ver===generation)refresh.click()}
        finally{el.disabled=false}
      };
      refresh.click();
      $("measure").onclick=async e=>{
        const b=e.currentTarget;b.disabled=true;b.textContent="采样中…";
        try{cachedSample=await api("memory");if(ver===generation)$("measurement").innerHTML=memoryRows()}catch(err){notify(err.message)}
        finally{b.disabled=false;b.textContent="重新采样"}
      };
    }
  }
  scheduleControl(ver,name);
}
function scheduleControl(ver,name){
  if(name==="control"&&ver===generation)poll=setTimeout(()=>controlPage(ver,name).catch(e=>{notify(e.message);scheduleControl(ver,name)}),5000);
}
