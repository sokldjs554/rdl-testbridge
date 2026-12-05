"use strict";

const $ = (id) => document.getElementById(id);
const sessions = new Map();
const PAGE_SIZE = 24;
let data,
  current,
  busy = false,
  pendingRoute = false;
const routedCase = () => (location.hash === "#pll" ? "pll" : "caliptra");

function channel() {
  const worker = new Worker("./worker.js");
  const pending = new Map();
  let next = 0;
  worker.onmessage = ({ data: message }) => {
    const job = pending.get(message.id);
    if (!job) return;
    pending.delete(message.id);
    if (message.error) job.reject(new Error(message.error));
    else job.resolve(message.result);
  };
  worker.onerror = (event) => {
    for (const job of pending.values()) job.reject(new Error(event.message));
    pending.clear();
  };
  return (action, args = {}) =>
    new Promise((resolve, reject) => {
      const id = ++next;
      pending.set(id, { resolve, reject });
      worker.postMessage({ id, action, args });
    });
}

function node(tag, value, cls) {
  const el = document.createElement(tag);
  el.textContent = value;
  if (cls) el.className = cls;
  return el;
}

async function action(work) {
  if (busy) return;
  busy = true;
  $("error").hidden = true;
  controls();
  try {
    await work();
  } catch (error) {
    $("error").textContent = "검토 작업 오류 · " + error.message;
    $("error").hidden = false;
  } finally {
    busy = false;
    render();
    if (pendingRoute) {
      pendingRoute = false;
      route();
    }
  }
}

function route() {
  if (busy) {
    pendingRoute = true;
    return;
  }
  if (current?.kind !== routedCase()) action(() => openCase(routedCase()));
}

async function prepare(s, extra) {
  s.ready = false;
  const view = await s.rpc("prepare", { contract: s.contract, extra });
  s.view = view;
  s.state = view.state;
  s.extra = extra;
  if (view.patch) {
    s.state = await s.rpc("gate", { action: "dry_run", actor: "engineer" });
  }
  s.ready = true;
}

async function openCase(kind) {
  if (sessions.has(kind)) {
    current = sessions.get(kind);
    return;
  }
  const s = {
    kind,
    rpc: channel(),
    filter: "gaps",
    page: 0,
    tab: "observations",
    selected: null,
    highlight: null,
    full: false,
    extra: [],
    events: [],
    ready: false,
    question: $("question").defaultValue,
  };
  const opened = await s.rpc("open", { kind });
  s.contract = opened.default;
  await prepare(s, []);
  if (kind === "caliptra") {
    if (s.view.sha !== data.record.sha)
      throw new Error("기준 기록과 현재 패치의 SHA-256이 다릅니다.");
    s.last = {
      scores: data.record.scores,
      sha: data.record.sha,
      label: "저장된 pytest 기준 실행",
    };
  }
  s.events = await s.rpc("audit");
  if (current?.loading && current.kind === kind) {
    for (const key of ["selected", "tab", "full", "page", "filter"])
      s[key] = current[key];
  }
  sessions.set(kind, s);
  current = s;
}

function controls() {
  const s = current;
  const numeric = s?.kind === "caliptra";
  const status = s?.state.status;
  const editable = !busy && numeric && s.ready;
  $("project").disabled = busy || !data;
  $("approve").disabled = !(editable && status === "awaiting_approval");
  $("run").disabled = !(editable && status === "approved");
  $("export").disabled =
    busy ||
    !s?.ready ||
    !(numeric
      ? status === "completed" && s.last.sha === s.view.sha
      : status === "held");
  $("add").disabled =
    !editable ||
    s.selected === null ||
    s.view.vectors.some((r) => r.value === s.selected) ||
    s.extra.length >= 256;
}

function diffLines(target, lines, selected) {
  let marked;
  target.replaceChildren(
    ...lines.map((line) => {
      const cls =
        line.startsWith("+++") ||
        line.startsWith("---") ||
        line.startsWith("@@")
          ? "meta"
          : line.startsWith("+")
            ? "ins"
            : line.startsWith("-")
              ? "del"
              : "";
      const el = node("span", line, cls);
      if (
        selected !== null &&
        line.startsWith(
          "+    result = check_value(0x" + selected.toString(16) + ",",
        )
      ) {
        el.className = "picked";
        marked = el;
      }
      return el;
    }),
  );
  if (marked && target.clientHeight)
    target.scrollTop +=
      marked.getBoundingClientRect().top -
      target.getBoundingClientRect().top -
      target.clientHeight / 2;
}

function drawRows(s) {
  const expected = new Set(data.rule.values);
  const base = new Set(data.observations.base),
    head = new Set(data.observations.head);
  const included = new Set(s.view.vectors.map((r) => r.value));
  const values = [];
  for (let n = 0; n < 2 ** data.width; n++) {
    const gap =
      !included.has(n) &&
      (base.has(n) !== expected.has(n) || head.has(n) !== expected.has(n));
    if (s.filter === "all" || (s.filter === "included" ? included.has(n) : gap))
      values.push(n);
  }
  const pages = Math.max(1, Math.ceil(values.length / PAGE_SIZE));
  s.page = Math.min(s.page, pages - 1);
  $("filter").value = s.filter;
  $("rowcount").textContent = values.length.toLocaleString() + "개";
  $("pager").hidden = pages === 1;
  $("page").textContent = s.page + 1 + " / " + pages;
  $("prev").disabled = s.page === 0;
  $("next").disabled = s.page + 1 === pages;
  $("rows").replaceChildren(
    ...values.slice(s.page * PAGE_SIZE, (s.page + 1) * PAGE_SIZE).map((n) => {
      const row = document.createElement("tr");
      const pick = node("button", String(n));
      pick.setAttribute("aria-pressed", String(n === s.selected));
      pick.onclick = () => {
        s.selected = n;
        render();
      };
      row.classList.toggle("active", n === s.selected);
      const cell = document.createElement("td");
      cell.append(pick);
      row.append(cell);
      for (const bit of [expected.has(n), base.has(n), head.has(n)])
        row.append(
          node(
            "td",
            bit ? "허용" : "거부",
            bit !== expected.has(n) ? "bad" : "",
          ),
        );
      return row;
    }),
  );
  if (!values.length) {
    const td = node("td", "남은 불일치가 없습니다.");
    td.colSpan = 4;
    const tr = document.createElement("tr");
    tr.append(td);
    $("rows").append(tr);
  }
  $("selected").textContent =
    s.selected === null
      ? "검사할 입력을 선택하세요"
      : s.selected +
        " B" +
        (included.has(s.selected) ? " · 패치에 포함됨" : " 선택");
  $("provenance").textContent =
    "빌드 시 Icarus로 측정한 4,096개 입력입니다. 명세와 판정식이 다른 값 중 생성 패치에서 빠진 입력을 보강할 수 있습니다.";
}

function render() {
  const s = current;
  controls();
  if (!s) return;
  const numeric = s.kind === "caliptra";
  $("project").value = s.kind;
  $("entity").textContent = s.view.entity;
  $("origin").textContent = numeric
    ? "DMA 길이 판정식 · 12비트"
    : "조건부 레지스터 쓰기";
  document.querySelector(".panels").dataset.active = s.tab;
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.tab === s.tab)),
    );
  $("specfile").textContent = s.view.after.source;
  $("requirement").textContent = numeric
    ? "변경 명세 · 0은 기본 모드, 허용 길이는 " +
      data.rule.values.filter((v) => v !== 0).join(" · ") +
      " B"
    : "변경 명세 · PLL이 잠긴 상태에서만 1~4 허용";
  diffLines($("rdl"), numeric ? data.diff : data.pll_diff, null);
  $("evidence").replaceChildren(
    ...s.view.evidence.map((e) =>
      node("p", e.path + ":" + e.line + " · " + e.text),
    ),
  );
  $("numeric").hidden = !numeric;
  $("hold").hidden = numeric;
  $("full").checked = s.full;
  $("full").disabled = !numeric;
  $("patchfile").textContent = s.view.file;
  $("patchcount").textContent = numeric
    ? "생성 검사 " + s.view.vectors.length + "개"
    : "생성 보류";
  $("export").textContent = numeric
    ? "채택 · 검토 ZIP 내보내기"
    : "보류 기록 내보내기";
  if (numeric) {
    drawRows(s);
    $("patchsha").textContent = "SHA " + s.view.sha.slice(0, 12);
    $("patchsha").title = s.view.sha;
    const lines = s.view.patch.trimEnd().split("\n");
    diffLines(
      $("gitdiff"),
      s.full ? lines : lines.filter((l) => l.startsWith("+    result = ")),
      s.highlight,
    );
    const dirty = s.last.sha !== s.view.sha;
    $("state").textContent = s.loading
      ? "기준 기록 표시 중 · 검증 엔진 준비 중"
      : !s.ready
        ? "계획 확인 필요"
        : s.state.status === "completed"
          ? "현재 패치 검증 완료"
          : s.state.status === "approved"
            ? "현재 패치 승인됨 · 실행 대기"
            : dirty
              ? "미실행 · 재승인 필요"
              : "Dry-run 완료 · 승인 대기";
    const score = (rec, label = rec.label) =>
      label +
      "　이전 " +
      rec.scores.base.join("/") +
      "　신규 " +
      rec.scores.head.join("/");
    $("scores").textContent = dirty
      ? score(s.last, "이전 패치 실행 결과")
      : (s.previous ? "직전 · " + score(s.previous) + "\n현재 · " : "") +
        score(s.last);
    $("runinfo").textContent =
      (dirty ? "표시된 점수는 수정 전 결과입니다. " : "") +
      "실행 범위는 이전·신규 RTL에서 각각 추출한 DMA 길이 판정식입니다. 공개 세션에서 승인자와 실행자 역할을 체험합니다.";
  } else {
    $("question").value = s.question;
    $("patchsha").textContent = "SHA 없음";
    diffLines(
      $("gitdiff"),
      ["잠금 상태와 쓰기 결과를 함께 관측할 때까지 패치 생성을 보류합니다."],
      null,
    );
    $("state").textContent = "실행 보류";
    $("scores").textContent = "실행 0건";
    $("runinfo").textContent =
      "담당자에게 확인할 조건과 명세 근거를 보류 기록으로 인계할 수 있습니다.";
  }
  $("events").replaceChildren(
    ...s.events.map((e) =>
      node(
        "li",
        [e.time, e.actor, e.action, e.state, e.digest?.slice(0, 12), e.detail]
          .filter(Boolean)
          .join(" · "),
      ),
    ),
  );
}

function save(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

$("project").onchange = (e) => {
  history.pushState(null, "", "#" + e.target.value);
  route();
};
window.addEventListener("popstate", route);
document.querySelectorAll("[data-tab]").forEach(
  (b) =>
    (b.onclick = () => {
      if (current) {
        current.tab = b.dataset.tab;
        render();
      }
    }),
);
$("filter").onchange = (e) => {
  current.filter = e.target.value;
  current.page = 0;
  render();
};
$("prev").onclick = () => {
  current.page--;
  render();
};
$("next").onclick = () => {
  current.page++;
  render();
};
$("full").onchange = (e) => {
  current.full = e.target.checked;
  render();
};
$("question").oninput = (e) => {
  current.question = e.target.value;
};
$("add").onclick = () =>
  action(async () => {
    const s = current,
      n = s.selected;
    await prepare(s, [...s.extra, n]);
    s.highlight = n;
    s.selected = n;
    if (matchMedia("(max-width:790px)").matches) s.tab = "patch";
    s.events = await s.rpc("audit");
  });
$("approve").onclick = () =>
  action(async () => {
    const s = current;
    s.state = await s.rpc("gate", {
      action: "approve",
      actor: "reviewer",
      digest: s.state.digest,
    });
    s.events = await s.rpc("audit");
  });
$("run").onclick = () =>
  action(async () => {
    const s = current;
    try {
      const result = await s.rpc("verify", {
        actor: "engineer",
        digest: s.state.digest,
      });
      const scores = {};
      for (const rev of ["base", "head"]) {
        const baseline = result.baseline[rev];
        scores[rev] = [
          Number(baseline.observed === baseline.expected) +
            result.rows.filter((r) => r[rev] === r.accepted).length,
          result.rows.length + 1,
        ];
      }
      s.previous = s.last;
      s.last = { sha: s.view.sha, scores, label: "브라우저 실행" };
      s.state = result.state;
    } catch (error) {
      s.ready = false;
      throw error;
    } finally {
      s.events = await s.rpc("audit");
    }
  });
$("export").onclick = () =>
  action(async () => {
    const s = current,
      events = await s.rpc("audit");
    if (s.kind === "pll") {
      const held = await s.rpc("hold", { note: s.question, events });
      save("pll-hold.json", JSON.stringify(held, null, 2), "application/json");
    } else {
      const b64 = await s.rpc("export", {
        decision: "accepted",
        note: "검토자가 관측값과 패치를 확인한 뒤 채택했습니다.",
        events,
      });
      save(
        "caliptra-review.zip",
        Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)),
        "application/zip",
      );
    }
  });

action(async () => {
  const response = await fetch("./reviewer-data.json");
  if (!response.ok) throw new Error("기준 검증 기록을 읽지 못했습니다.");
  data = await response.json();
  const t = data.trace,
    call = t.wire_response.choices[0].tool_calls[0].function;
  for (const [label, value] of [
    ["요청", data.question],
    ["검색 근거", t.source],
    ["모델의 도구 제안", call.name + " " + call.arguments],
    [
      "검증 결과",
      "기대 검사 " +
        t.expected_suite +
        " · " +
        t.notes +
        " · " +
        (t.suite ?? "실행 보류"),
    ],
  ])
    $("trace").append(node("dt", label), node("dd", value));
  if (routedCase() === "caliptra")
    current = {
      kind: "caliptra",
      loading: true,
      ready: false,
      view: data.preview,
      state: { status: "loading" },
      last: {
        scores: data.record.scores,
        sha: data.record.sha,
        label: "저장된 pytest 기준 실행",
      },
      events: [],
      extra: [],
      highlight: null,
      selected: null,
      filter: "gaps",
      tab: "observations",
      page: 0,
      full: false,
    };
  render();
  await openCase(routedCase());
});
