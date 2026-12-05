"use strict";
// This client only calls its own FastAPI origin. Credentials live in memory.
(() => {
  if (new URLSearchParams(location.search).get("team") !== "1") return;
  const el = (id) => document.getElementById(id);
  el("workspace").hidden = true;
  el("team").hidden = false;
  let token = "", identity = null, selected = null, working = false;
  async function api(path, body) {
    const res = await fetch(path,{
      method: body === undefined ? "GET" : "POST",
      headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},
      ...(body === undefined ? {} : {body:JSON.stringify(body)})
    });
    const data=await res.json();
    if (!res.ok) throw Error(res.status+" · "+(typeof data.detail==="string"?data.detail:JSON.stringify(data.detail)));
    return data;
  }
  function button(text, callback) {
    const b=document.createElement("button");
    b.type="button"; b.textContent=text; b.onclick=()=>guard(callback);
    return b;
  }
  async function guard(callback) {
    if (working) return;
    working=true;
    el("team-status").textContent="요청을 처리하고 있습니다…";
    try {
      await callback();
      el("team-status").textContent=identity ? identity.actor+" · "+identity.role+" / "+(selected?.status || "연결됨") : "인증이 필요합니다.";
    } catch (e) {el("team-status").textContent=e.message;}
    finally {working=false;}
  }
  function show(r) {
    selected=r;
    el("team-detail").hidden=false;
    el("team-title").textContent=r.project+" / "+r.status;
    el("team-id").textContent=r.id+" · attempt "+r.attempt;
    el("team-evidence").textContent=r.notes+"\n"+(r.citations || []).map(c=>c.source+"  "+c.text).join("\n");
    const plan=r.plan || {};
    el("team-plan").textContent=[...(plan.commands || []).map(c=>c.join(" ")),plan.expected || "",plan.patch || ""].filter(Boolean).join("\n");
    el("team-preflight").textContent=r.preflight ? JSON.stringify({digest:r.digest,...r.preflight},null,2) : "Dry-run 대기";
    el("team-result").textContent=r.result ? r.result.report.summary+"\n"+(r.result.stdout || Object.entries(r.result.revisions || {}).map(([rev,s])=>rev+"\n"+s.stdout).join("\n")) : "실행 결과 대기";
    el("team-events").textContent=r.events.map(e=>[e.timestamp,e.actor,e.role,e.action,e.status,e.detail].join(" · ")).join("\n");
    const actions=el("team-actions");actions.replaceChildren();
    const next={proposed:["dry_run"],awaiting_approval:["approve","reject"],approved:["execute"],error:["retry"],running:["retry"],planning_error:["retry"]};
    for (const action of next[r.status] || []) {
      const roles={approve:"reviewer",reject:"reviewer"};
      if (identity.role !== (roles[action] || "engineer")) continue;
      const labels={dry_run:"Dry-run 실행",approve:"현재 SHA 승인",reject:"반려",execute:"승인된 계획 실행",retry:"새 승인으로 재시도"};
      actions.append(button(labels[action],async()=>{show(await api("/runs/"+r.id+"/actions/"+action,{digest:r.digest}));await recent();}));
    }
    if (r.project==="caliptra" && r.status==="completed" && identity.role==="engineer" && !r.extra.includes(512))
      actions.append(button("512 추가 · 재검토",async()=>{
        show(await api("/runs",{project:r.project,request:r.request,extra:[...r.extra,512],parent:r.id}));await recent();
      }));
    actions.append(button("실행 기록 JSON 저장",async()=>{
      const url=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download=r.id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }));
  }
  async function recent() {
    const list=el("team-list");list.replaceChildren();
    for (const run of await api("/runs")) list.append(button((run.project || "fifo")+" · "+run.status+" · "+run.id.slice(0,8),
      async()=>show(await api("/runs/"+run.id))));
  }
  el("team-auth").onclick=()=>guard(async()=>{
    token=el("team-token").value; el("team-token").value=""; identity=null;
    el("team-body").hidden=true;
    identity=await api("/me");el("team-body").hidden=false;
    el("team-new").hidden=identity.role!=="engineer";
    if(selected) show(await api("/runs/"+selected.id));
    await recent();
  });
  el("team-create").onclick=()=>guard(async()=>{
    const project=el("team-project").value;
    const request=el("team-request").value.trim();
    if(!request) throw Error("검증 요청을 입력하세요.");
    show(await api("/runs",{project,request,variant:project==="fifo"?el("team-variant").value:"reference"}));
    await recent();
  });
  el("team-refresh").onclick=()=>guard(async()=>{await recent();if(selected)show(await api("/runs/"+selected.id));});
  el("team-project").onchange=()=>{el("team-variant").hidden=el("team-project").value!=="fifo";};
})();
