"use strict";
const $ = (id) => document.getElementById(id);
const worker = new Worker("./worker.js");
const requests = new Map();
let stage = null, auditRows = [], fifoManifest = null;
let reference = null,
  localToken = null,
  nativeRuns = null;
let serial = 0,
  busy = false,
  kind = "caliptra",
  original = "",
  contract = "",
  extra = [];
let plan = null,
  result = null,
  events = [];
function rpc(action, args = {}) {
  const id = ++serial;
  return new Promise((resolve, reject) => {
    requests.set(id, { resolve, reject });
    worker.postMessage({ id, action, args });
  });
}
worker.onmessage = ({ data }) => {
  const task = requests.get(data.id);
  requests.delete(data.id);
  if (task)
    data.error ? task.reject(new Error(data.error)) : task.resolve(data.result);
};
worker.onerror = () => {
  for (const r of requests.values())
    r.reject(
      new Error("브라우저 실행 환경을 시작할 수 없습니다. 새로고침하세요."),
    );
  requests.clear();
};
function notice(text, error = false) {
  $("status").textContent = text;
  $("status").className = error ? "notice error" : "notice";
}
function log(action) {
  events.push({
    time: new Date().toISOString(),
    action,
    patch_sha256: plan?.sha || null,
  });
}
// A history entry stores only the view. Drafts, approvals and results stay in memory.
let session = crypto.randomUUID();
let view = "plan";
let depth = 0;
let navigationVersion = 0;
function navigationState() {
  return { session, view, depth };
}
window.history.replaceState(navigationState(), "");

function showView(name) {
  navigationVersion++;
  view = name;
  $("workspace").hidden = name === "guide";
  $("help").hidden = name !== "guide";
  $("back").disabled = depth === 0;
  if (name === "guide") return;
  if (name === "deliver") renderEvents();
  document.querySelectorAll("[data-tab]").forEach((b) => {
    const on = b.dataset.tab === name;
    b.setAttribute("aria-pressed", on);
    $(b.dataset.tab).hidden = !on;
  });
}
function selectTab(name) {
  if (name === view) return;
  depth++;
  showView(name);
  window.history.pushState(navigationState(), "");
}
window.addEventListener("popstate", ({ state }) => {
  const tab = Array.from(document.querySelectorAll("[data-tab]")).find(
    (button) => button.dataset.tab === state?.view,
  );
  const sameSession = state?.session === session;
  depth = sameSession ? state.depth : 0;
  const valid =
    sameSession && (state.view === "guide" || (tab && !tab.disabled));
  showView(valid ? state.view : "plan");
  if (!valid) window.history.replaceState(navigationState(), "");
});
for (const id of ["back", "help-back"])
  $(id).onclick = () => {
    if (depth > 0) window.history.back();
  };

let guideContent;
document.querySelectorAll('a[href="./guide.html"]').forEach((link) => {
  link.addEventListener("click", async (event) => {
    if (new URLSearchParams(location.search).get("team") === "1") return;
    if (
      event.button ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    event.preventDefault();
    const start = navigationVersion;
    try {
      guideContent ??= fetch(link.href).then(async (response) => {
        if (!response.ok) throw Error();
        const page = new DOMParser().parseFromString(
          await response.text(),
          "text/html",
        );
        $("help-content").replaceChildren(
          ...page.querySelector("main.guide").children,
        );
      });
      await guideContent;
      if (start !== navigationVersion) return;
      selectTab("guide");
      $("help-back").focus();
    } catch {
      guideContent = null;
      location.assign(link.href);
    }
  });
});
const labels = {proposed:"계획 준비 · 대상과 근거를 확인하세요", awaiting_approval:"Dry-run 완료 · 검토자 확인 대기",
  approved:"승인 완료 · 설계자가 실행할 수 있습니다", running:"검증 실행 중", completed:"검증 완료",
  held:"실행 보류 · 판단 근거가 더 필요합니다", rejected:"실행 반려 · 새 검토에서 다시 시작하세요",error:"실행 오류"};
function drawGate() {
  const phase = stage?.status;
  const index = {proposed:0,awaiting_approval:2,approved:3,running:3,completed:4,held:0,rejected:2}[phase];
  for (const [i,li] of Array.from($("progress").children).entries()) li.className = i===index?"now":i<index?"done":"";
  for (const [id,allowed] of Object.entries({dry:"proposed",approve:"awaiting_approval",deny:"awaiting_approval",run:"approved"}))
    $(id).hidden = phase !== allowed;
  $("restart").hidden = !["rejected","error"].includes(phase);
  $("current-state").textContent = labels[phase] || "계획 작성 중";
  $("run-code").textContent = stage ? "RUN "+stage.id.slice(0,8)+(stage.digest ? " / SHA "+stage.digest.slice(0,12):"") : "";
  $("gate-hint").textContent = phase === "awaiting_approval" ? "Dry-run에서 패치 적용 대상 또는 FIFO 클록 입력을 확인하고 SHA-256을 고정했습니다."
    : phase === "proposed" ? "공개 세션 · 설계자와 검토자 역할을 체험합니다. Dry-run으로 실행 대상을 확인하세요." : "";
}
async function refreshAudit() {
  auditRows = await rpc("audit");
  $("timeline").replaceChildren();
  for (const e of auditRows.slice().reverse()) {
    const li=document.createElement("li");
    li.textContent=[e.time.slice(11,19)+" UTC",e.run.slice(0,8),e.actor,e.action,e.state,e.digest?.slice(0,12)].filter(Boolean).join(" · ");
    $("timeline").append(li);
  }
  drawGate();
}
async function prepareFifo() {
  const proposal=await rpc("fifo_plan",{request:$("fifo-query").value,variant:$("fifo-variant").value});
  stage=proposal.state;
  fifoManifest=proposal.manifest;
  const m=fifoManifest;
  plan={sha:null};
  $("switch-example").textContent="PLL 실행 보류 사례 보기";
  $("work").hidden=false;
  $("reference").hidden=$("edit").hidden=$("model").hidden=true;
  $("case-kind").textContent="동기 FIFO · 4 × 8비트";
  $("case-name").textContent="sync_fifo";
  $("case-mode").textContent="순차 회로 평가";
  $("scenario").textContent="요청과 관련된 사양을 검색하고, 매 클록의 출력과 점유 수를 독립적인 큐 모델과 대조합니다.";
  $("delta").textContent=m.request;
  $("target").textContent="rtl/sync_fifo.sv · "+m.variant;
  $("method").textContent="Yosys 합성 회로 · 클록 상승 에지 / 큐 점수판";
  $("planned").textContent=m.steps ? m.suite+" · "+m.steps.length+"클록" : "관련 사양이 충분하지 않아 실행을 보류했습니다.";
  $("sources").replaceChildren(...m.citations.map(x=>source(x.source,x.text)));
  $("patch-note").textContent="입력 순서: rst, push, pop, din";
  $("diff").textContent=(m.steps || []).map((r,i)=>String(i+1).padStart(2)+"   "+r.join("  ")).join("\n");
  $("hashes").textContent=JSON.stringify(m.inputs,null,2);
  await refreshAudit();
  notice($("planned").textContent);
}
function fifoResults() {
  const box=$("fifo-results"); box.replaceChildren();
  const h=document.createElement("h3");
  const bad=result.rows.filter(r=>!r.passed);
  h.textContent=result.verdict+" · "+result.rows.length+"클록 중 "+bad.length+"건 불일치";
  const p=document.createElement("p");
  p.textContent="기대값과 관측값은 점유 수, empty, full, dout 순서입니다.";
  const table=document.createElement("table");
  const head=table.createTHead().insertRow();
  for (const label of ["클록","rst / push / pop / din","기대값","관측값"]) {const th=document.createElement("th"); th.textContent=label;head.append(th);}
  const body=table.createTBody();
  for (const row of result.rows) {
    const tr=body.insertRow();
    for (const v of [row.step,row.stimulus.join(" / "),row.expected.join(" / "),row.actual.join(" / ")]) tr.insertCell().textContent=v;
    if (!row.passed) tr.lastChild.className="bad";
  }
  box.append(h,p,table);
}
function lock(value) {
  busy = value;
  for (const id of [
    "project",
    "switch-example",
    "open-plan",
    "save-hold",
    "import",
    "edit-save",
    "example128",
    "add",
    "accept",
    "reject",
    "manual",
    "contract",
    "receipt",
  ])
    $(id).disabled = value;
  if (localToken) {
    $("project").disabled = true;
    $("switch-example").hidden = true;
    $("import").disabled = true;
  }
  for (const id of ["dry","approve","deny","run","restart","fifo-query","fifo-variant","fifo-search","fifo-export"])
    $(id).disabled = value;
  drawGate();
  for (const b of document.querySelectorAll(".chips button"))
    b.disabled = value;
}
async function action(fn) {
  if (busy) return;
  lock(true);
  try {
    await fn();
  } catch (e) {
    notice(e.message, true);
  } finally {
    lock(false);
  }
}
function startNavigation() {
  session = crypto.randomUUID();
  depth = 0;
  showView("plan");
  window.history.replaceState(navigationState(), "");
}
function invalidate() {
  stage = null;
  showIntro(false);
  drawGate();
  if (result) startNavigation();
  plan = null;
  result = null;
  nativeRuns = null;
  for (const tab of ["result", "deliver"])
    document.querySelector('[data-tab="' + tab + '"]').disabled = true;
  $("hold").hidden = true;
  $("native-log").hidden = true;
  $("run").disabled = true;
  $("diff").textContent = "";
  $("planned").textContent = "계획을 다시 생성하세요.";
  if (view !== "guide" && view !== "plan") {
    showView("plan");
    window.history.replaceState(navigationState(), "");
  }
}
function ruleText(side) {
  const r = side?.rule;
  if (!r) return "명시된 수치 규칙 없음";
  return r.kind === "range"
    ? r.min + " ~ " + r.max
    : "{" + r.values.join(", ") + "}";
}
function source(title, lines) {
  const d = document.createElement("details"),
    s = document.createElement("summary"),
    pre = document.createElement("pre");
  d.className = "evidence";
  s.textContent = title;
  pre.textContent = lines || "없음";
  d.append(s, pre);
  return d;
}
function showHold(v) {
  $("hold").hidden = v.decision !== "review";
  if ($("hold").hidden) return;
  const spec = v.after;
  $("hold-spec").textContent = spec.source
    ? spec.source + ":" + (spec.rule_line || spec.line) + " · " + spec.desc
    : v.reason;
  $("hold-hits").replaceChildren();
  for (const hit of v.evidence.slice(0, 3)) {
    const line = source(hit.id + " · " + hit.path + ":" + hit.line, hit.text);
    line.open = true;
    $("hold-hits").append(line);
  }
  const advice = v.model_review;
  const model = advice?.inference?.model;
  $("hold-model").textContent = model
    ? "저장된 로컬 모델 응답 · " +
      model +
      " · " +
      (advice.status === "abstain"
        ? "인용할 근거 선택을 보류했습니다."
        : "검토할 근거로 " +
          advice.evidence_ids.join(", ") +
          "을 제안했습니다.")
    : "위 근거는 소스 검색 결과입니다.";
  $("hold-question").textContent =
    kind === "pll"
      ? "같은 분주값 2라도 쓰기 시점의 pll_locked 상태에 따라 결과가 달라집니다. 기존 기록에는 분주값과 허용 여부만 있습니다. 어느 클록 에지에서 잠금 상태를 읽으며, 잠금이 풀렸을 때 무엇을 관측해야 합니까?"
      : "명세와 현재 검사만으로 기대 동작을 정할 수 없습니다. 실행 전에 확인할 상태, 관측 시점 또는 설계 의도를 기록하세요.";
}
function showIntro(defaultDma, vectors = []) {
  $("review-brief").hidden = !defaultDma;
  $("open-plan").hidden = !defaultDma;
  $("intro-kind").textContent = defaultDma ? "Caliptra DMA · 명세 변경 검토" : "설계 · 검증 / 실행 콘솔";
  $("intro-title").textContent = defaultDma ? "이전 RTL은 금지된 DMA 길이도 허용할까요?" : "RTL 검증 콘솔";
  $("intro-lead").textContent = defaultDma
    ? "기존 검사는 0바이트만 확인해 두 버전 모두 통과했습니다. 새 명세를 기준으로 이전·신규 RTL의 길이 판정식을 비교해 보세요."
    : "요청과 근거를 검토하고, 승인된 계획으로 기대값과 관측값을 대조합니다.";
  if (defaultDma) {
    $("proposal-brief").textContent = `기존 검사에 입력 ${vectors.length}개를 더하는 패치입니다. 새 명세가 거부하는 128·256바이트도 검사합니다.`;
    $("coverage-brief").textContent = vectors.some(row => row.value === 512)
      ? "512바이트가 이번 패치에 포함됐습니다. 검사 목록이 달라졌으므로 새 계획을 승인한 뒤 다시 비교하세요."
      : "기본 패치에서 빠진 값입니다. 전체 입력을 대조해 512바이트에서 차이가 보이면, 다음 검증에서도 잡을 수 있게 검사에 추가하세요.";
  }
}
async function prepare() {
  invalidate();
  notice("명세와 검사 함수를 대조하고 있습니다…");
  if (kind === "fifo") return prepareFifo();
  const v = await rpc("prepare", { contract, extra });
  stage = v.state;
  await refreshAudit();
  plan = v;
  showIntro(kind === "caliptra" && contract === original && Boolean(v.patch), v.vectors);
  showHold(v);
  $("switch-example").textContent =
    kind === "pll" ? "Caliptra 검증 사례 보기" : "PLL 실행 보류 사례 보기";
  $("work").hidden = false;
  $("case-kind").textContent =
    kind === "caliptra"
      ? "Caliptra · 실제 업스트림 변경 #1369"
      : kind === "pll"
        ? "PLL · 조건부 명세 연습 설계"
        : kind === "counter"
          ? "ADC · 의도적 결함을 넣은 연습 설계"
          : "내 프로젝트 · 로컬에서 컴파일한 명세";
  $("case-name").textContent = v.entity;
  $("case-mode").textContent =
    v.decision === "review"
      ? "검증 실행 보류"
      : localToken
        ? "로컬 pytest · RTL 실행"
        : kind === "caliptra"
          ? "RTL 회로 평가"
          : "측정 기록 대조";
  $("scenario").textContent =
    v.decision === "review" && kind !== "pll"
      ? "현재 근거로는 기대 동작을 확정할 수 없습니다. 명세 원문과 관련 소스를 확인하세요."
      : kind === "caliptra"
        ? "이전·신규 RTL에서 추출한 DMA 길이 판정식은 기존 0바이트 검사를 모두 통과했습니다. 새 명세가 금지한 값에서 두 판정식이 어떻게 달라지는지 확인하세요."
        : kind === "pll"
          ? "분주값이 1~4여도 PLL이 잠긴 경우에만 쓸 수 있습니다. 현재 검사에는 잠금 상태 입력이 없습니다."
          : kind === "counter"
            ? "샘플 수의 허용 범위가 2~5에서 2~9로 넓어졌습니다. 새로 허용된 구간 안에서 실제 회로가 거부하는 값을 찾으세요."
            : "가져온 명세에서 테스트를 생성하고, 보유한 RTL 측정 기록과 대조합니다.";
  $("delta").textContent =
    v.decision === "patch"
      ? "새 명세를 기대값으로 사용합니다. 경계값, 인접값, 이전에 허용됐던 입력을 우선 검사합니다."
      : v.decision === "review"
        ? "자동으로 기대값을 정할 수 없습니다. 원문과 관련 코드를 검토하세요."
        : "이 명세와 테스트에는 추가할 검사가 없습니다.";
  $("oldrule").textContent = ruleText(v.before);
  $("newrule").textContent = ruleText(v.after);
  const prior =
    kind === "caliptra" &&
    contract === original &&
    extra.length === 0 &&
    reference;
  $("reference").hidden = !prior;
  if (prior) {
    const cells = $("ref-values");
    cells.replaceChildren();
    for (const [title, counts] of [
      ["기존 검사 · 양쪽 RTL", prior.base.baseline],
      ["패치 후 · 이전 RTL", prior.base.after],
      ["패치 후 · 신규 RTL", prior.head.after],
    ]) {
      const item = document.createElement("div"),
        label = document.createElement("span"),
        value = document.createElement("b");
      label.textContent = title;
      value.textContent = counts.join(" / ") + " 통과";
      item.append(label, value);
      cells.append(item);
    }
  }
  $("edit").hidden = kind !== "caliptra";
  $("method").textContent = localToken
    ? "신뢰한 로컬 테스트 · 신규/이전 각각 기존·패치 후 pytest"
    : kind === "caliptra"
      ? "두 RTL에서 합성한 길이 판정 회로 · 12비트"
      : "로컬 측정 CSV · " + (v.measurement_file || "미제공");
  $("target").textContent = v.file;
  $("planned").textContent = v.patch
    ? v.vectors.length + "건 추가 · 원본 파일 쓰기 없음"
    : $("delta").textContent;
  $("patch-note").textContent = v.patch
    ? v.file + " · SHA-256 " + v.sha.slice(0, 16)
    : v.reason;
  $("diff").textContent = v.patch || v.reason;
  $("hashes").textContent = JSON.stringify(
    { other_changes: v.other, input_sha256: v.inputs },
    null,
    2,
  );
  $("model").hidden = !v.model_review;
  if (v.model_review)
    $("model-data").textContent = JSON.stringify(v.model_review, null, 2);
  const sources = $("sources");
  sources.replaceChildren();
  for (const [label, s] of [
    ["변경 전", v.before],
    ["변경 후", v.after],
  ]) {
    if (s.source)
      sources.append(
        source(
          label + " · " + s.source + ":" + (s.rule_line || s.line),
          s.desc,
        ),
      );
  }
  for (const hit of v.evidence)
    sources.append(
      source(hit.id + " · " + hit.path + ":" + hit.line, hit.text),
    );
  log(
    v.decision === "review"
      ? "자동 판정 보류 · 패치 생성과 실행 차단"
      : "계획 생성",
  );
  notice(
    v.patch
      ? "검증 계획이 준비됐습니다. 입력과 대상을 확인하고 실행하세요."
      : $("delta").textContent,
  );
}
async function openProject(next, text = null) {
  notice("프로젝트를 여는 중…");
  await rpc("new_case");
  const init = next === "fifo" ? {default:""} : await rpc("open", { kind: next, text });
  $("fifo-config").hidden = next !== "fifo";
  $("specs").hidden = next === "fifo";
  $("register-results").hidden = next === "fifo";
  $("fifo-results").hidden = next !== "fifo";
  $("fifo-export").hidden = next !== "fifo";
  for (const id of ["accept","reject","note","receipt"]) $(id).hidden = next === "fifo";
  for (const id of ["note","receipt"]) document.querySelector('label[for="'+id+'"]').hidden = next === "fifo";
  $("handoff-desc").textContent = next === "fifo" ? "검증 요청, 사양 근거, 클록별 비교와 승인 기록을 JSON으로 저장합니다." : "검토한 패치와 입력 해시를 묶어 로컬 테스트 또는 코드 리뷰에 전달합니다.";
  $("handoff-title").textContent = next === "fifo" ? "FIFO 검증 기록" : "패치 채택 판단";
  $("diff-title").textContent = next === "fifo" ? "클록별 입력" : "테스트 패치";
  $("delta-title").textContent = next === "fifo" ? "검증 요청" : "명세 변경";
  if (events.length && !result) startNavigation();
  invalidate();
  $("work").hidden = true;
  events = [];
  extra = [];
  $("note").value = "";
  $("hold-note").value = "";
  $("manual").value = "";
  $("edit").open = false;
  kind = next;
  original = contract = init.default;
  $("contract").value = original;
  let opt = document.querySelector('#project option[value="owned"]');
  if (next === "owned") {
    if (!opt) {
      opt = new Option("내 프로젝트", "owned");
      $("project").add(opt);
    }
    opt.textContent = init.entity;
  } else if (opt) opt.remove();
  $("project").value = next;
  log("프로젝트 열기");
  await prepare();
}
const word = (b) => (b === null ? "미측정" : b ? "허용" : "거부");
function scores() {
  $("scores").replaceChildren();
  for (const [rev, label] of [
    ["base", "이전 RTL"],
    ["head", "신규 RTL"],
  ]) {
    const rows = result.rows,
      measured = rows.filter((r) => r[rev] !== null),
      n = measured.filter((r) => r.accepted === r[rev]).length;
    const baseline = result.baseline?.[rev];
    const d = document.createElement("div"),
      s = document.createElement("small"),
      b = document.createElement("strong"),
      detail = document.createElement("span");
    s.textContent = label;
    b.textContent =
      n +
      (baseline ? Number(baseline.observed === baseline.expected) : 0) +
      " / " +
      (rows.length + (baseline ? 1 : 0)) +
      " 일치";
    detail.textContent =
      "불일치 " +
      (measured.length - n) +
      " · 미측정 " +
      (rows.length - measured.length) +
      (baseline ? " · 기존 검사 1건 포함" : " · 패치 입력 기준");
    d.append(s, b, detail);
    $("scores").append(d);
  }
  $("scope").textContent =
    (kind === "caliptra" ? "회로 평가" : "가져온 측정 기록") +
    " · " +
    result.domain.toLocaleString() +
    "개 가능 입력 중 " +
    result.measured.toLocaleString() +
    "개 값에서 패치 밖 반례도 탐색했습니다.";
  $("gap-text").textContent = result.gaps.length
    ? "선택한 검사 밖에서 불일치 " +
      result.gaps.length +
      "건을 찾았습니다. 값을 선택하면 패치를 다시 생성합니다."
    : "확인한 입력 중 패치 밖에서 발견된 반례가 없습니다.";
  const missing512 = kind === "caliptra" && result.gaps.find(row => row.value === 512);
  if (missing512) {
    const g = missing512;
    $("gap-text").textContent = `512바이트는 현재 패치에 없습니다. 명세 기대는 ${word(g.accepted)}, 이전 회로는 ${word(g.base)}, 신규 회로는 ${word(g.head)}입니다. ‘+ 512’를 누르면 이 차이를 검사에 남기고 새 계획을 검토할 수 있습니다.`;
  }
  $("gap-buttons").replaceChildren();
  for (const g of result.gaps.slice(0, 12)) {
    const b = document.createElement("button");
    b.textContent = "+ " + g.value;
    b.title =
      "명세 " +
      word(g.accepted) +
      " / 이전 " +
      word(g.base) +
      " / 신규 " +
      word(g.head);
    b.onclick = () => action(() => addInput(g.value));
    $("gap-buttons").append(b);
  }
  renderRows();
}
function renderRows() {
  const body = $("rows");
  body.replaceChildren();
  for (const r of result.rows) {
    if ($("filter").checked && r.base === r.accepted && r.head === r.accepted)
      continue;
    const tr = body.insertRow();
    tr.insertCell().textContent = r.value;
    tr.insertCell().textContent = word(r.accepted);
    for (const observed of [r.base, r.head]) {
      const td = tr.insertCell(),
        bad = observed !== null && observed !== r.accepted;
      td.textContent = word(observed) + (bad ? " · 불일치" : "");
      if (bad) td.className = "bad";
    }
  }
  $("emptyrows").hidden = body.rows.length !== 0;
}
function nativeTable(runs) {
  const block = $("native-results");
  block.replaceChildren();
  block.hidden = !runs;
  if (!runs) return;
  const title = document.createElement("h3");
  title.textContent = "로컬 pytest 실행 기록";
  block.append(title);
  for (const [rev, label] of [
    ["base", "이전 RTL"],
    ["head", "신규 RTL"],
  ]) {
    const r = runs[rev].test;
    const count = (stage) =>
      stage
        ? stage.passed.length + "/" + stage.collected.length + " 통과"
        : "실행되지 않음";
    block.append(
      source(
        label +
          " · " +
          r.status +
          " · 기존 " +
          count(r.baseline) +
          " · 패치 후 " +
          count(r.after),
        "단계 " + r.stage + " / 종료 코드 " + r.returncode + "\n" + r.stdout,
      ),
    );
  }
}
async function verify() {
  if (!stage || stage.status !== "approved") return;
  const start = navigationVersion;

  notice("승인한 패치와 명세를 검증하고 있습니다…");
  result = await rpc("verify",{actor:"engineer",digest:stage.digest});
  stage = result.state;
  await refreshAudit();
  if (localToken) {
    notice("로컬 임시 복사본에서 두 RTL의 pytest를 실행 중입니다…");
    const response = await fetch("/api/verify", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Review-Token": localToken,
      },
      body: JSON.stringify({
        format: "rdl-plan/1",
        entity: plan.entity,
        target: plan.file,
        inputs: plan.inputs,
        extra: plan.extra,
        patch_sha256: plan.sha,
        decision: "run-approved",
      }),
    });
    const payload = await response.json();
    if (!response.ok) {
      result = null;
      stage=await rpc("native_error");
      await refreshAudit();
      throw Error(payload.error || "로컬 실행 오류");
    }
    nativeRuns = payload;
  }
  nativeTable(nativeRuns);
  log("검증 완료");
  if (kind === "fifo") fifoResults(); else scores();
  for (const tab of ["result", "deliver"])
    document.querySelector('[data-tab="' + tab + '"]').disabled = false;
  if (start === navigationVersion) selectTab("result");
  notice(kind === "fifo" ? "FIFO 검증을 마쳤습니다. 클록별 기대값과 관측값을 확인하세요." : "검증을 마쳤습니다. 누락된 반례와 미측정 입력을 확인하세요.");
}
async function addInput(n) {
  if (!Number.isSafeInteger(n) || n < 0 || n >= 2 ** plan.after.width)
    throw Error("필드 범위 안의 정수를 입력하세요.");
  if (plan.vectors.some((r) => r.value === n))
    throw Error("이미 검사에 포함된 값입니다.");
  if (extra.length >= 256) throw Error("추가 검사는 256건까지 가능합니다.");
  extra.push(n);
  log("검사 입력 추가 " + n);
  await prepare();
  notice(n + "을 추가했습니다. 변경된 패치를 다시 승인하세요.");
}
function renderEvents() {
  $("events").replaceChildren();
  for (const e of [...events,...auditRows].sort((a,b)=>a.time.localeCompare(b.time))) {
    const li = document.createElement("li");
    li.textContent = e.time.slice(11, 19) + " UTC · " + e.action;
    $("events").append(li);
  }
}
function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
async function handoff(decision) {
  const note = $("note").value.trim();
  if (decision === "rejected" && !note) throw Error("반려 사유를 입력하세요.");
  const entry = {
    time: new Date().toISOString(),
    action: decision === "accepted" ? "패치 채택" : "패치 반려",
    patch_sha256: plan.sha,
  };
  const encoded = await rpc("export", {
    decision,
    note,
    native: nativeRuns,
    events: [...events, ...auditRows, entry],
  });
  const bytes = Uint8Array.from(atob(encoded), (c) => c.charCodeAt(0));
  download(
    new Blob([bytes], { type: "application/zip" }),
    plan.entity + "-" + decision + ".zip",
  );
  events.push(entry);
  renderEvents();
  notice("검토 묶음을 저장했습니다. 로컬 재검증 명령은 사용 안내에 있습니다.");
}
document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = () => selectTab(b.dataset.tab)));
$("open-plan").onclick = () => {
  selectTab("plan");
  $("run-plan").focus({preventScroll:true});
  $("run-plan").scrollIntoView({block:"start"});
};
$("switch-example").onclick = () =>
  action(() => openProject(kind === "pll" ? "caliptra" : "pll"));
$("save-hold").onclick = () =>
  action(async () => {
    const entry = {
      time: new Date().toISOString(),
      action: "담당자 확인 요청 기록",
      patch_sha256: null,
    };
    const record = await rpc("hold", {
      note: $("hold-note").value,
      events: [...events, ...auditRows, entry],
    });
    download(
      new Blob([JSON.stringify(record, null, 2)], { type: "application/json" }),
      plan.entity + "-hold.json",
    );
    events.push(entry);
    notice(
      "보류 사유와 질문을 저장했습니다. 패치 생성과 실행은 보류 상태입니다.",
    );
  });
$("project").onchange = () => action(() => openProject($("project").value));
$("import").onclick = () => $("pack").click();
$("pack").onchange = () =>
  action(async () => {
    const file = $("pack").files[0];
    $("pack").value = "";
    if (!file) return;
    if (file.size > 8 * 1024 * 1024)
      throw Error("검토 패키지는 8 MiB까지 열 수 있습니다.");
    await openProject("owned", await file.text());
  });
$("contract").oninput = () => {
  invalidate();
  notice("명세가 변경됐습니다. 계획을 다시 생성하세요.");
};
$("example128").onclick = () => {
  invalidate();
  $("contract").value = original
    .replace("and 64", "64, and 128")
    .replace("than 64", "than 128");
  notice("128바이트 예시를 불러왔습니다. 계획을 다시 생성하세요.");
};
$("edit-save").onclick = () =>
  action(async () => {
    contract = $("contract").value;
    extra = [];
    await prepare();
  });
$("run").onclick = () => action(verify);
for (const [button, transition, actor] of [["dry","dry_run","engineer"],["approve","approve","reviewer"],["deny","reject","reviewer"]])
  $(button).onclick = () => action(async () => {
    stage = await rpc("gate", {action:transition,actor,digest:stage.digest});
    await refreshAudit();
    notice(labels[stage.status]);
  });
$("restart").onclick = () => action(prepare);
$("fifo-search").onclick = () => action(prepare);
for (const id of ["fifo-query","fifo-variant"]) $(id).oninput = invalidate;
$("fifo-export").onclick = () => download(new Blob([JSON.stringify({manifest:fifoManifest,result,events:auditRows},null,2)],{type:"application/json"}),"fifo-review.json");
$("filter").onchange = renderRows;
$("add").onclick = () =>
  action(() =>
    addInput($("manual").value === "" ? NaN : Number($("manual").value)),
  );
$("accept").onclick = () => action(() => handoff("accepted"));
$("reject").onclick = () => action(() => handoff("rejected"));
$("to-deliver").onclick = () => selectTab("deliver");
$("receipt").onchange = () =>
  action(async () => {
    const f = $("receipt").files[0];
    $("receipt").value = "";
    if (!f) return;
    if (f.size > 8 * 1024 * 1024)
      throw Error("검증 기록이 8 MiB를 초과합니다.");
    const r = JSON.parse(await f.text());
    const sameInputs =
      r.inputs &&
      Object.keys(plan.inputs).length === Object.keys(r.inputs).length &&
      Object.entries(plan.inputs).every(([k, v]) => r.inputs[k] === v);
    if (
      r.format !== "rdl-native/1" ||
      r.patch_sha256 !== plan.sha ||
      !sameInputs ||
      r.entity !== plan.entity
    )
      throw Error("다른 입력 또는 패치의 실행 기록입니다.");
    $("native-log").hidden = false;
    $("native-log").textContent =
      r.test.status + " · " + r.test.stage + "\n" + r.test.stdout;
    log("로컬 pytest 기록 확인 · " + r.test.status);
    renderEvents();
    notice("입력과 패치 해시를 대조했습니다.");
  });
if (new URLSearchParams(location.search).get("team") !== "1") action(async () => {
  const build = await fetch("./build.json");
  if (build.ok) {
    const {revision} = await build.json();
    if (/^[a-f0-9]{40}$/.test(revision)) {
      $("build-revision").textContent = revision.slice(0,7);
      $("build-revision").href = "https://github.com/sokldjs554/rdl-testbridge/commit/"+revision;
      $("build-revision").hidden = false;
    }
  }
  const ref = await fetch("./reference.json");
  if (ref.ok) reference = await ref.json();
  if (new URLSearchParams(location.search).get("local") === "1") {
    const response = await fetch("/api/project");
    if (!response.ok) throw Error("로컬 serve-review 서버를 확인하세요.");
    const { token, project } = await response.json();
    localToken = token;
    await openProject("owned", JSON.stringify(project));
  } else await openProject("caliptra");
});
