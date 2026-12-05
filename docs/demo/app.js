"use strict";
const el = id => document.getElementById(id);
const worker = new Worker("worker.js");
let sequence = 0, original, bundle, outcome;
function status(text, error = false) {
  el("status").textContent = text;
  el("status").className = error ? "error" : "";
}
function invalidate() {
  sequence++;
  bundle = outcome = null;
  el("proposal").hidden = el("results").hidden = true;
  el("verify").disabled = false;
  el("prepare").disabled = false;
  status("편집한 명세로 패치를 생성하세요.");
}
function request(action, extra = {}) {
  worker.postMessage({id: ++sequence, action, ...extra});
}
function download(name, value) {
  const url = URL.createObjectURL(new Blob([value], {type: "text/plain;charset=utf-8"}));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function preset() {
  invalidate();
  const n = el("preset").value;
  if (n === "default") el("contract").value = original;
  else if (n === "32") el("contract").value = original.replace("32, and 64", "and 32").replace("than 64", "than 32");
  else el("contract").value = original.replace("and 64", "64, and 128").replace("than 64", "than 128");
}
function render() {
  const scores = el("scores");
  scores.replaceChildren();
  for (const [rev, name] of [["head","신규 RTL"],["base","이전 RTL"]]) {
    const {rows, baseline} = outcome[rev];
    const first = Number(baseline.expected === baseline.observed);
    const passed = rows.filter(r => r.expected === r.observed).length + first;
    const p = document.createElement("p"), b = document.createElement("b");
    b.textContent = name + " · " + passed + "/" + (rows.length+1) + " 통과";
    p.append(b, "기존 검사 " + first + "/1 · 패치 검사 " + (passed-first) + "/" + rows.length);
    scores.append(p);
  }
  const tbody = document.querySelector("tbody");
  tbody.replaceChildren();
  outcome.head.rows.forEach((head, i) => {
    const base = outcome.base.rows[i];
    if (el("fail-only").checked && head.expected === head.observed && base.observed === head.expected) return;
    const tr = tbody.insertRow(); tr.insertCell().textContent = head.value;
    const show = value => value ? "허용" : "거부";
    tr.insertCell().textContent = show(head.expected);
    for (const row of [head,base]) {
      const td = tr.insertCell(), mismatch = row.expected !== row.observed;
      td.textContent = show(row.observed) + (mismatch ? " · 불일치" : "");
      if (mismatch) td.className = "bad";
    }
  });
  el("no-fail").hidden = tbody.rows.length !== 0;
}
worker.onmessage = ({data}) => {
  if (data.id !== sequence) return;
  if (data.error) {
    status(data.error, true);
    el("prepare").disabled = !original;
    el("verify").disabled = false;
    return;
  }
  if (!original) {
    original = data.value;
    for (const key of ["contract","preset","restore","prepare"]) el(key).disabled = false;
    preset(); status("실행 준비 완료");
  } else if (data.value.patch) {
    bundle = data.value;
    el("diff").textContent = bundle.patch;
    el("patch-summary").textContent = "test_dma_block_size.py에 검사 " + bundle.count + "건을 추가합니다.";
    el("proposal").hidden = false;
    el("prepare").disabled = false;
    status("패치 생성 완료");
  } else {
    outcome = data.value;
    render(); el("results").hidden = false; el("verify").disabled = false;
    status("두 RTL 검증 완료"); el("results").scrollIntoView({block:"nearest"});
  }
};
worker.onerror = () => status("실행 환경을 시작하지 못했습니다. 새로고침 후 다시 시도하세요.",true);
el("contract").oninput = invalidate;
el("restore").onclick = el("preset").onchange = preset;
el("prepare").onclick = () => {
  invalidate(); el("prepare").disabled = true; status("패치 생성 중…");
  request("prepare", {contract:el("contract").value});
};
el("verify").onclick = () => {
  el("verify").disabled = true; status("두 RTL의 길이 판정식을 평가하는 중…"); request("verify");
};
el("patch-download").onclick = () => download("tests.patch",bundle.patch);
el("rdl-download").onclick = () => download("axi_dma_reg.rdl",bundle.rdl);
el("fail-only").onchange = render;
request("init");
