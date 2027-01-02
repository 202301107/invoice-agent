"""The run log and its timeline. What these tests write is never saved."""

from invoice_agent.run_log import RunLog, read_run, timeline


def example(writer) -> tuple[RunLog, dict]:
    log = RunLog(writer, "test", "dev-01", {"model": "fake"})
    log.add(
        1,
        "model",
        1.5,
        output={"reasoning": "Check the sums first.", "text": None, "tool_calls": []},
        input_tokens=900,
        cached_tokens=100,
        output_tokens=20,
    )
    log.add(1, "tool", 0.2, tool="check_totals", input={}, output={"printed": 1, "checks": []})
    log.add(2, "tool", 0.1, tool="find_vendor", input="{", error="The input is wrong")
    return log, read_run(writer, log.run_id)


def test_a_run_is_saved_step_by_step_and_then_finished(writer):
    log, run = example(writer)
    assert (run["finished_at"], run["decision"]) == (None, None)
    assert [(s["position"], s["step"], s["kind"], s["tool"]) for s in run["steps"]] == [
        (1, 1, "model", None),
        (2, 1, "tool", "check_totals"),
        (3, 2, "tool", "find_vendor"),
    ]
    assert run["steps"][0]["input_tokens"] == 900

    log.finish(
        decision="HOLD",
        issue_codes=["TOTALS_MISMATCH"],
        policy_ids=["GEN-04"],
        explanation="The total is wrong.",
        forced_reason=None,
    )
    run = read_run(writer, log.run_id)
    assert run["finished_at"]
    assert (run["decision"], run["issue_codes"]) == ("HOLD", ["TOTALS_MISMATCH"])
    assert read_run(writer, -1) is None


def test_timeline_shows_thoughts_calls_results_errors_and_the_end(writer):
    log, run = example(writer)
    text = timeline(run)
    for expected in (
        "900 tokens in (100 cached), 20 out",
        "Check the sums first.",
        "check_totals {}",
        '{"printed": 1, "checks": []}',
        "The input is wrong",
        "NOT FINISHED",
    ):
        assert expected in text
    log.finish(
        decision="HOLD",
        issue_codes=[],
        policy_ids=[],
        explanation=None,
        forced_reason="The agent repeated a call.",
    )
    text = timeline(read_run(writer, log.run_id))
    assert "HOLD  no issues" in text
    assert "FORCED BY OUR CODE" in text
