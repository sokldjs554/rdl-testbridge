"""Create an inspectable report from the runner's validated scoreboard."""

def build_report(result: dict, citations: list[dict]) -> dict:
    evidence = result.get("evidence", {})
    verdict = result["verdict"]
    lines = [line for line in result.get("stdout", "").splitlines()
             if line.startswith(("MISMATCH ", "RESULT "))]
    if verdict == "ERROR":
        reason = result.get("error") or evidence.get("error") or "실행 결과 누락"
        summary = f"도구 실행을 완료하지 못해 RTL 판정을 보류했습니다. {reason}"
    elif verdict == "FAIL":
        summary = (f"검사한 {evidence.get('checks')}개 단계 중 {evidence.get('errors')}개에서 "
                   "기대값과 관측값이 달랐습니다. 첫 차이는 아래 MISMATCH 행에 기록되어 있습니다.")
    else:
        summary = f"실행한 {evidence.get('checks')}개 단계에서 점수판의 기대값과 관측값이 모두 일치했습니다."
    return {"summary": summary, "evidence_lines": lines,
            "sources": [citation["source"] for citation in citations if "source" in citation]}
