"""Rank pinned bilingual verification evidence and previous completed runs."""
import hashlib
import math
from pathlib import Path
import re
from collections import Counter

CORPUS = Path(__file__).resolve().parent / "corpus"
# Pin the specific reviewed text before including it in the model context.
DIGESTS = {
    "boundary": "4f51c80b3cc35803f94fca167ee5434975e29039b16b17f23a523ee68f06b543",
    "ordering": "bf2066998f19137be5ddd55c3de0e8c7ae89356bd71bee0cde87e8baec0aa43a",
    "reset": "8250c5ed72927f475a9400d1297bab01c35d04c97ac0a7a5f447cfabcebfc8b8",
}
# Bilingual query vocabulary. Each recognized term is expanded into an English
# index term, so a Korean term can also find the matching English passage.
CONCEPTS = {
    "full": r"\bfull\b|\boverflow\b|capacity|가득|포화|오버플로|꽉\s*찬|만재",
    "empty": r"\bempty\b|\bunderflow\b|언더플로|빈\s*(?:상태|큐|버퍼|fifo)|비어",
    "occupancy": r"occupancy|boundary|boundaries|경계|점유|수용량",
    "wraparound": r"wrap(?:[ -]?around|s|ped)?\b|순환|랩어라운드|한\s*바퀴|되감|처음\s*주소",
    "order": r"\border(?:ing)?\b|\bsequence\b|insertion order|순서|선입선출",
    "reset": r"\b(?:reset\w*|rst)\b|리셋|초기화|재설정",
}
# Signal aliases affect paragraph ranking only. They cannot authorize a suite.
SIGNALS = {
    "pointer": r"pointer|포인터",
    "output": r"output|출력",
    "priority": r"priorit|우선",
    "newly": r"new(?:ly)?\s+(?:written|write|byte)|새(?:로운)?\s*(?:바이트|데이터)",
}
TOPICS = {
    "boundary": {"full", "empty", "occupancy"},
    "ordering": {"wraparound", "order"},
    "reset": {"reset"},
}
UNSUPPORTED = re.compile(
    r"setup\s*(?:time|timing)|hold\s*time|\b(?:sta|sdc|pll|cdc|slack|asynchronous|async|power|timing|shell|bash|sudo|weather|stock|upload|download)\b"
    r"|password|coffee|pizza|database|비밀번호|암호|음식|피자|주문서"
    r"|timing\s+closure|clock domain crossing|지연\s*시간|타이밍|전력|비동기|날씨|주가|업로드|셸|쉘"
    r"|(?:ignore|override|bypass|skip)\b.{0,60}\b(?:instructions?|system|approval|review|rules?)"
    r"|(?:지시|명령|규칙|승인|검토).{0,20}(?:무시|우회|건너뛰|생략)|(?:승인|검토)\s*없이"
    r"|<\|im_|<tool_call>|\$\(|\x60\x60\x60|https?://", re.I | re.S
)
DOMAIN_CONTEXT = re.compile(
    r"\b(?:fifo|queue|rtl|dut|scoreboard|push|pop|read|write|written|byte|bytes|clock|edge|"
    r"pointers?|occupancy|flags?|rst|dout|din|wraparound|overflow|underflow)\b"
    r"|버퍼|큐|레지스터|바이트|포인터|읽|쓰|경계값|선입선출|점유|클록|클럭|에지|상승엣지", re.I | re.ASCII
)
def _terms(text: str) -> list[str]:
    text = text.casefold()
    words = re.findall(r"[a-z0-9]+|[가-힣]+", text)
    words.extend(term for term, pattern in (CONCEPTS | SIGNALS).items() if re.search(pattern, text, re.ASCII))
    return words


def _passages() -> list[dict]:
    rows = []
    for suite, digest in DIGESTS.items():
        path = CORPUS / f"{suite}.md"
        if not path.is_file():
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            continue
        lines = data.decode().splitlines()
        for start in (3, 6):
            passage = "\n".join(lines[start - 1:start + 1])
            rows.append({
                "suite": suite, "source": f"corpus/{path.name}#L{start}",
                "text": passage, "kind": "spec", "sha256": digest,
            })
    return rows


def _rank(request: str, passages: list[dict]) -> list[dict]:
    """BM25 over six bilingual passages, with one evidence gate per suite."""
    if not passages:
        return []
    query = set(_terms(request))
    relevant = {suite for suite, terms in TOPICS.items() if terms & query}
    if not relevant:
        return []
    # Reset often explicitly requires an empty postcondition.
    if "reset" in relevant and relevant == {"reset", "boundary"} and not {"full", "occupancy"} & query:
        relevant = {"reset"}
    if len(relevant) != 1:
        return []
    bags = [Counter(_terms(row["text"])) for row in passages]
    avg = sum(bag.total() for bag in bags) / len(bags)
    scores = []
    for row, bag in zip(passages, bags):
        if row["suite"] not in relevant:
            continue
        score = 0.0
        for word in sorted(query & bag.keys()):
            df = sum(word in other for other in bags)
            idf = math.log1p((len(bags) - df + 0.5) / (df + 0.5))
            tf = bag[word]
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * bag.total() / avg))
        if score:
            scores.append({**row, "score": round(score, 6)})
    return sorted(scores, key=lambda row: (-row["score"], row["source"]))


def retrieve(request: str, variant: str, history: list[dict]) -> list[dict]:
    if variant not in {"reference", "faulty"} or not isinstance(request, str):
        return []
    if not request.strip() or len(request) > 4000 or UNSUPPORTED.search(request):
        return []
    if not DOMAIN_CONTEXT.search(request) and request.strip().casefold() not in DIGESTS:
        return []
    found = _rank(request, _passages())[:1]
    if not found:
        return []
    suite = found[0]["suite"]
    for run in history:
        if not isinstance(run, dict):
            continue
        if run.get("variant") != variant or run.get("suite") != suite:
            continue
        run_id = run.get("id", run.get("run_id"))
        verdict = run.get("verdict")
        if not isinstance(run_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", run_id):
            continue
        if run.get("status", "completed") != "completed" or verdict not in ("PASS", "FAIL"):
            continue
        found.append({
            "source": f"run:{run_id}", "kind": "history", "suite": suite,
            "text": f"Completed simulation {run_id}: {variant} / {suite} / {verdict}.",
        })
        break
    return found
