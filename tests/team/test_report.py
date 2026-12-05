from rdl_testbridge.team.report import build_report


def test_names_failure_using_actual_observation():
    result = {"verdict":"FAIL","stdout":"MISMATCH step=4 want=1 got=0\nRESULT suite=reset checks=7 errors=1\n",
              "evidence":{"checks":7,"errors":1,"mismatches":["MISMATCH step=4 want=1 got=0"]}}
    report = build_report(result, [{"source":"corpus/reset.md#L3"}])
    assert "7" in report["summary"] and "1" in report["summary"]
    assert report["evidence_lines"] == result["stdout"].splitlines()
    assert report["sources"] == ["corpus/reset.md#L3"]


def test_no_pass_for_missing_executable():
    report = build_report({"verdict":"ERROR","evidence":{"error":"vvp unavailable"}}, [])
    assert "vvp unavailable" in report["summary"]
    assert report["evidence_lines"] == []
