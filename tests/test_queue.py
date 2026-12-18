"""The queue's life cycle, settle-on-read rules and blobs (no HTTP)."""

import pytest

from enlace_runner import JobGone, NotYours, RunnerQueue


@pytest.fixture
def setup(tmp_path):
    t = [1_000_000.0]
    q = RunnerQueue(
        tmp_path / "jobs", clock=lambda: t[0], fresh_after=60, max_attempts=2
    )
    return q, t


def test_a_job_goes_from_queue_to_done(setup):
    q, _ = setup
    job = q.enqueue(
        "echo", {"a": 1}, inputs={"text": b"hi", "x.json": b"{}"}, meta={"m": 1}
    )
    assert job["status"] == "queued" and job["inputs"] == ["text", "x.json"]
    assert q.claim("r1", ["other"]) is None
    q.heartbeat("r1", kinds=["echo"])
    got = q.claim("r1", ["echo"])
    assert (
        got["id"] == job["id"] and got["status"] == "claimed" and got["attempts"] == 1
    )
    assert q.input(job["id"], "text", "r1") == b"hi"
    assert q.input(job["id"], "x.json", "r1") == b"{}"
    q.progress(job["id"], "r1", "half way", 0.5)
    assert q.state(job["id"])["progress"]["fraction"] == 0.5
    q.put_output(job["id"], "r1", "out", b"HI")
    done = q.complete(job["id"], "r1", result={"n": 2})
    assert done["status"] == "done" and done["result"] == {"n": 2}
    assert q.outputs(job["id"]) == ["out"] and q.output(job["id"], "out") == b"HI"
    assert q.complete(job["id"], "r1", result={"n": 3})["result"] == {
        "n": 2
    }  # retried: no-op
    q.release(job["id"])
    with pytest.raises(JobGone):
        q.state(job["id"])
    assert list(q.store) == ["runner-r1.json"]  # record and every blob are gone


def test_blob_names_are_checked(setup):
    q, _ = setup
    with pytest.raises(ValueError):
        q.enqueue("echo", {}, inputs={"../x": b""})
    with pytest.raises(ValueError):
        q.enqueue("bad kind", {})


def test_availability_follows_the_heartbeat(setup):
    q, t = setup
    assert not q.online("echo")
    q.heartbeat("r1", kinds=["echo"])
    assert q.online("echo") and not q.online("other")
    t[0] += 61
    assert not q.online("echo")
    assert q.runners()[0]["online"] is False
    q.heartbeat("r2", platforms=["echo"])  # the alias
    assert q.online("echo")


def test_a_silent_runner_loses_its_job_and_the_job_gives_up_eventually(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    t[0] += 61
    again = q.state(job["id"])
    assert again["status"] == "queued" and "went silent" in again["error"]
    q.heartbeat("r2", kinds=["echo"])
    assert q.claim("r2", ["echo"])["attempts"] == 2
    t[0] += 61
    final = q.state(job["id"])
    assert final["status"] == "error" and "giving up" in final["error"]


def test_a_runner_restarted_mid_job_gets_its_job_back(setup):
    q, _ = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    again = q.claim("r1", ["echo"])  # asks for work while holding one
    assert again["id"] == job["id"] and again["attempts"] == 2


def test_a_job_that_runs_too_long_is_taken_back_and_the_runner_is_not_offered(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    for _ in range(50):  # the heartbeat goes on, the job does not finish
        t[0] += 60
        q.heartbeat("r1", kinds=["echo"], busy=job["id"])
    assert q.runners()[0]["stuck"] and not q.online("echo")
    assert q.state(job["id"])["status"] in ("queued", "error")


def test_a_job_nobody_claims_fails_after_max_wait(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    t[0] += q.max_wait + 1
    state = q.state(job["id"])
    assert state["status"] == "error" and "no runner took it" in state["error"]


def test_a_runner_that_slept_may_still_deliver_while_nobody_holds_the_job(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    t[0] += 61
    assert q.state(job["id"])["status"] == "queued"
    q.put_output(job["id"], "r1", "out", b"x")
    assert q.complete(job["id"], "r1", result={})["status"] == "done"


def test_a_late_report_is_refused_once_someone_else_holds_the_job(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    t[0] += 61
    q.heartbeat("r2", kinds=["echo"])
    q.claim("r2", ["echo"])
    with pytest.raises(NotYours):
        q.complete(job["id"], "r1", result={})
    with pytest.raises(NotYours):
        q.input(job["id"], "x", "r1")
    with pytest.raises(NotYours):
        q.progress(job["id"], "r1", "x")


def test_a_failed_job_may_be_reported_by_the_runner_it_was_taken_back_from(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    t[0] += 61
    assert q.fail(job["id"], "r1", "boom")["error"] == "boom"
    assert q.state(job["id"])["status"] == "error"


def test_a_result_after_giving_up_is_still_taken(setup):
    q, t = setup
    job = q.enqueue("echo", {})
    for runner in ("r1", "r2"):
        q.heartbeat(runner, kinds=["echo"])
        q.claim(runner, ["echo"])
        t[0] += 61
    assert q.state(job["id"])["status"] == "error"
    assert q.complete(job["id"], "r2", result={"late": True})["status"] == "done"


def test_cancel(setup):
    q, _ = setup
    job = q.enqueue("echo", {})
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    assert q.cancel(job["id"])["status"] == "cancelled"
    assert q.view(job["id"], "r1")["status"] == "cancelled"
    with pytest.raises(NotYours):
        q.view(job["id"], "stranger")
    with pytest.raises(NotYours):
        q.complete(job["id"], "r1", result={})
    assert q.claim("r1", ["echo"]) is None
    assert q.cancel(job["id"])["status"] == "cancelled"


def test_list_filters_and_orders(setup):
    q, t = setup
    a = q.enqueue("echo", {})
    t[0] += 1
    b = q.enqueue("other", {})
    t[0] += 1
    q.heartbeat("r1", kinds=["echo"])
    q.claim("r1", ["echo"])
    q.complete(a["id"], "r1")
    assert [j["id"] for j in q.list()] == [a["id"], b["id"]]
    assert [j["id"] for j in q.list(kind="other")] == [b["id"]]
    assert [j["id"] for j in q.list(open_only=True)] == [b["id"]]


def test_the_oldest_job_of_a_served_kind_goes_first(setup):
    q, t = setup
    first = q.enqueue("echo", {})
    t[0] += 1
    q.enqueue("echo", {})
    assert q.claim("r1", ["echo"])["id"] == first["id"]


def test_a_restarted_server_gives_its_runners_time_to_check_in(tmp_path):
    """The server was down (a deploy) for longer than ``fresh_after``: the queue it starts
    with counts silence only from its own start, so the job its runner kept working on is
    not taken back on the first page view after the restart."""
    t = [1_000_000.0]
    folder = tmp_path / "jobs"
    before = RunnerQueue(folder, clock=lambda: t[0], fresh_after=60)
    job = before.enqueue("echo", {})
    before.heartbeat("r1", kinds=["echo"])
    before.claim("r1", ["echo"])
    t[0] += 300  # five minutes of 502s, then the server is back
    after = RunnerQueue(folder, clock=lambda: t[0], fresh_after=60)
    assert after.state(job["id"])["status"] == "claimed"
    t[0] += 61  # the runner never checks in: now it is silent
    assert after.state(job["id"])["taken_back_for"] == "silent"
