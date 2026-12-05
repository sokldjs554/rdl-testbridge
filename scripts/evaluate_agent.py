"""Evaluate the checked-in Korean/English cases and record actual chat tool calls."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import statistics
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

from rdl_testbridge.team import agent


def run_case(case: dict) -> dict:
    trace = {}
    real_call = agent._inference

    def capture(*args, **kwargs):
        response = real_call(*args, **kwargs)
        choices = response.get("choices", [])
        trace["choices"] = [{
            "finish_reason": choice.get("finish_reason"),
            "tool_calls": choice.get("message", {}).get("tool_calls", []),
        } for choice in choices]
        trace["usage"] = response.get("usage")
        return response

    with patch.object(agent, "_inference", capture):
        proposal = agent.propose(case["request"], case["variant"], [])
    cited = next((item["source"] for item in proposal["citations"] if item["kind"] == "spec"), None)
    return {
        "id": case["id"], "expected_suite": case["suite"], "suite": proposal["suite"],
        "expected_source": case["source"], "source": cited, "mode": proposal["model_mode"],
        "tool": proposal["tool"], "notes": proposal["notes"], "inference": proposal.get("inference"),
        "wire_response": trace or None,
    }


def evaluate(cases: list[dict]) -> dict:
    rows = [run_case(case) for case in cases]
    eligible = [row for row in rows if row["expected_suite"]]
    negatives = [row for row in rows if not row["expected_suite"]]
    timings = [row["inference"]["latency_ms"] for row in rows if row["inference"]]
    emitted = [row for row in rows if row["wire_response"]]
    return {"metrics": {
        "cases": len(rows), "positives": len(eligible), "negatives": len(negatives),
        "top1_passage_hits": sum(row["expected_source"] == row["source"] for row in eligible),
        "correct_suite_on_positives": sum(row["expected_suite"] == row["suite"] for row in eligible),
        "correct_abstentions": sum(row["suite"] is None for row in negatives),
        "model_responses": len(emitted), "validated_model_calls": len(timings),
        "median_validated_latency_ms": statistics.median(timings) if timings else None,
    }, "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads((ROOT / "evidence" / "integration" / "retrieval-cases.json").read_text())
    result = evaluate(cases)
    result.update(generated_utc=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
                  model=os.getenv("ADT_LLM_MODEL", "fifo-qwen") if os.getenv("ADT_LLM_BASE_URL") else None)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result["metrics"], indent=2))
