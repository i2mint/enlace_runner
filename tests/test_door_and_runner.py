"""The door (token, routes, caps) and a runner end to end, through the door's TestClient."""

import contextlib
import threading

import pytest
from fastapi.testclient import TestClient

from enlace_runner import RunnerQueue
from enlace_runner.door import mk_door_app
from enlace_runner.runner import Runner, keep_awake

TOKEN = "test-token-not-a-secret"
ENV = "TEST_DOOR_TOKEN"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
BEAT = {"runner": "box", "kinds": ["echo"]}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV, TOKEN)
    t = [1_000_000.0]
    queue = RunnerQueue(tmp_path / "jobs", clock=lambda: t[0], fresh_after=60)
    client = TestClient(mk_door_app(lambda: queue, token_env=ENV, max_body_bytes=1000))
    return client, queue, t


def mk_runner(client, handlers, **kwargs):
    kwargs.setdefault("awake", contextlib.nullcontext)
    kwargs.setdefault("retry_every", 0.01)
    return Runner(
        "http://testserver", TOKEN, handlers, name="box", session=client, **kwargs
    )


def test_the_door_refuses_without_the_token(tmp_path, monkeypatch):
    queue = RunnerQueue(tmp_path / "jobs")
    monkeypatch.delenv(ENV, raising=False)
    unset = TestClient(mk_door_app(lambda: queue, token_env=ENV))
    assert unset.post("/heartbeat", json=BEAT, headers=AUTH).status_code == 401
    monkeypatch.setenv(ENV, TOKEN)
    app = TestClient(mk_door_app(lambda: queue, token_env=ENV))
    assert app.post("/heartbeat", json=BEAT).status_code == 401
    assert (
        app.post(
            "/heartbeat", json=BEAT, headers={"Authorization": "Bearer wrong"}
        ).status_code
        == 401
    )
    assert (
        app.post("/claim", json=BEAT, headers={"Authorization": TOKEN}).status_code
        == 401
    )
    assert app.get("/jobs/x/inputs/y", params={"runner": "box"}).status_code == 401
    assert app.get("/nowhere").status_code == 401  # nothing is advertised
    assert app.get("/openapi.json", headers=AUTH).status_code == 404
    assert app.post("/heartbeat", json=BEAT, headers=AUTH).status_code == 200


def test_the_routes(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {"p": 1}, inputs={"text": b"abc"})
    id = job["id"]
    assert (
        client.post(
            "/claim", json={"runner": "box", "kinds": ["other"]}, headers=AUTH
        ).status_code
        == 204
    )
    r = client.post("/claim", json=BEAT, headers=AUTH)
    assert (
        r.status_code == 200 and r.json()["id"] == id and r.json()["params"] == {"p": 1}
    )
    q = {"runner": "box"}
    assert (
        client.get(f"/jobs/{id}/inputs/text", params=q, headers=AUTH).content == b"abc"
    )
    assert (
        client.get(f"/jobs/{id}/inputs/nope", params=q, headers=AUTH).status_code == 404
    )
    assert (
        client.get(
            f"/jobs/{id}/inputs/text", params={"runner": "thief"}, headers=AUTH
        ).status_code
        == 409
    )
    assert client.get("/jobs/missing", params=q, headers=AUTH).status_code == 404
    assert (
        client.post(
            f"/jobs/{id}/progress",
            json={**q, "text": "x", "fraction": 0.25},
            headers=AUTH,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/jobs/{id}/progress", json={**q, "text": "x", "fraction": 2}, headers=AUTH
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/jobs/{id}/outputs/a.b", params=q, content=b"data", headers=AUTH
        ).status_code
        == 200
    )
    assert client.post(
        f"/jobs/{id}/outputs/bad name", params=q, content=b"d", headers=AUTH
    ).status_code in (404, 422)
    assert (
        client.get(f"/jobs/{id}", params=q, headers=AUTH).json()["progress"]["fraction"]
        == 0.25
    )
    assert (
        client.post(
            f"/jobs/{id}/complete", json={**q, "result": {"k": 1}}, headers=AUTH
        ).status_code
        == 200
    )
    assert queue.state(id)["result"] == {"k": 1} and queue.output(id, "a.b") == b"data"
    assert (
        client.post(
            f"/jobs/{id}/error", json={"runner": "thief", "error": "x"}, headers=AUTH
        ).status_code
        == 409
    )


def test_an_output_is_capped_by_declared_size_and_by_chunks(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    queue.claim("box", ["echo"])
    url = f"/jobs/{job['id']}/outputs/big"
    assert (
        client.post(
            url, params={"runner": "box"}, content=b"x" * 1001, headers=AUTH
        ).status_code
        == 413
    )
    chunks = (b"x" * 600 for _ in range(3))  # no Content-Length
    assert (
        client.post(
            url, params={"runner": "box"}, content=chunks, headers=AUTH
        ).status_code
        == 413
    )
    assert (
        client.post(
            url, params={"runner": "box"}, content=b"x" * 1000, headers=AUTH
        ).status_code
        == 200
    )


def test_the_token_is_checked_before_the_body_is_read(setup):
    client, queue, _ = setup
    consumed = []

    def body():
        consumed.append(1)
        yield b"x"

    r = client.post("/jobs/x/outputs/y", params={"runner": "box"}, content=body())
    assert r.status_code == 401 and not consumed


def upper(job, ctx):
    ctx.progress("working", 0.5)
    ctx.put_output("out", ctx.input_path("text").read_bytes().upper())
    return {"len": len(ctx.input_path("text").read_bytes()), "job_kind": job["kind"]}


def test_an_invented_job_kind_runs_end_to_end(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {}, inputs={"text": b"hello"})
    runner = mk_runner(client, {"echo": upper})
    runner.serve(once=True)
    state = queue.state(job["id"])
    assert state["status"] == "done" and state["result"] == {
        "len": 5,
        "job_kind": "echo",
    }
    assert queue.output(job["id"], "out") == b"HELLO"
    assert state["progress"]["text"] == "working"
    assert queue.online("echo") is True  # the heartbeat reached the queue
    assert runner.busy == ""


def test_a_handler_sees_every_input_params_and_meta(setup):
    client, queue, _ = setup
    job = queue.enqueue(
        "echo", {"p": 1}, inputs={"a": b"1", "b.txt": b"2"}, meta={"m": 2}
    )
    seen = {}

    def handler(job, ctx):
        seen.update(
            names=ctx.input_names(),
            params=job["params"],
            meta=job["meta"],
            files={n: ctx.input_path(n).read_bytes() for n in ctx.input_names()},
        )

    mk_runner(client, {"echo": handler}).serve(once=True)
    assert seen == {
        "names": ["a", "b.txt"],
        "params": {"p": 1},
        "meta": {"m": 2},
        "files": {"a": b"1", "b.txt": b"2"},
    }
    assert queue.state(job["id"])["status"] == "done"


def test_a_handler_that_raises_fails_the_job(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})

    def boom(job, ctx):
        raise RuntimeError("no luck")

    mk_runner(client, {"echo": boom}).serve(once=True)
    state = queue.state(job["id"])
    assert state["status"] == "error" and "RuntimeError: no luck" in state["error"]


def test_the_executor_is_a_seam(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    seen = []

    def executor(handler, job, ctx):
        seen.append(job["id"])
        return {"via": "executor", **(handler(job, ctx) or {})}

    mk_runner(client, {"echo": lambda job, ctx: {"a": 1}}, executor=executor).serve(
        once=True
    )
    assert seen == [job["id"]] and queue.state(job["id"])["result"] == {
        "via": "executor",
        "a": 1,
    }


def test_a_handler_sees_a_cancellation(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    seen = []

    def handler(job, ctx):
        seen.append(ctx.cancelled())
        queue.cancel(job["id"])
        seen.append(ctx.cancelled())

    mk_runner(client, {"echo": handler}).serve(once=True)
    assert seen == [False, True] and queue.state(job["id"])["status"] == "cancelled"


class Flaky:
    """A client whose first ``fail`` POSTs to ``match`` answer 502, then go through."""

    def __init__(self, client, match, fail=2):
        self.client, self.match, self.fail = client, match, fail
        self.headers = client.headers

    def post(self, url, **kw):
        if self.match in url and self.fail > 0:
            self.fail -= 1
            raise ConnectionError("server away")
        return self.client.post(url, **kw)

    def get(self, url, **kw):
        return self.client.get(url, **kw)


def test_a_result_is_posted_again_while_the_server_is_away(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    flaky = Flaky(client, "/complete", fail=2)
    Runner(
        "http://testserver",
        TOKEN,
        {"echo": lambda j, c: {"ok": 1}},
        name="box",
        session=flaky,
        retry_every=0.01,
        awake=contextlib.nullcontext,
    ).serve(once=True)
    assert flaky.fail == 0 and queue.state(job["id"])["status"] == "done"


def test_an_undelivered_job_goes_back_to_the_queue_on_the_next_claim(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    flaky = Flaky(client, "/complete", fail=10_000)
    runner = Runner(
        "http://testserver",
        TOKEN,
        {"echo": lambda j, c: {}},
        name="box",
        session=flaky,
        retry_every=0.01,
        deliver_for=0.05,
        awake=contextlib.nullcontext,
    )
    runner.serve(once=True)  # gives up delivering; the job is still ours
    assert queue.state(job["id"])["status"] == "claimed"
    again = queue.claim("box", ["echo"])
    assert again["id"] == job["id"] and again["attempts"] == 2


def test_the_refused_token_stops_the_runner(setup, monkeypatch):
    client, queue, _ = setup
    runner = Runner(
        "http://testserver",
        "wrong",
        {"echo": lambda j, c: {}},
        name="box",
        session=client,
    )
    runner.session.headers["Authorization"] = "Bearer wrong"
    with pytest.raises(SystemExit):
        runner.serve(once=True)
    runner.session.headers["Authorization"] = f"Bearer {TOKEN}"


def test_heartbeats_go_on_while_a_job_runs(setup):
    client, queue, _ = setup
    job = queue.enqueue("echo", {})
    busy_seen = []
    release = threading.Event()

    def slow(job, ctx):
        for _ in range(100):
            rec = [r for r in queue.runners() if r["runner"] == "box"]
            if rec and rec[0]["busy"] == job["id"]:
                busy_seen.append(True)
                return {}
            release.wait(0.02)
        return {}

    mk_runner(client, {"echo": slow}, heartbeat_s=0.01).run_job(
        queue.claim("box", ["echo"])
    )
    assert busy_seen and queue.state(job["id"])["status"] == "done"


def test_keep_awake_is_harmless_without_caffeinate(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _: None)
    with keep_awake():
        pass


def test_the_cli_loads_handlers():
    from enlace_runner.runner import load_handlers

    assert set(load_handlers("tests.test_door_and_runner:HANDLERS")) == {"echo"}
    with pytest.raises(ValueError):
        load_handlers("nocolon")


HANDLERS = {"echo": upper}


def test_a_runner_cut_off_by_the_server_keeps_its_job(setup):
    """The server restarts (502s) for longer than ``fresh_after``: the queue takes the
    job back as "went silent", but the handler is not told to stop, and its result lands."""
    client, queue, t = setup
    job = queue.enqueue("echo", {})
    seen = []

    def handler(job, ctx):
        t[0] += 61  # no heartbeat got through for a minute
        seen.append(ctx.cancelled())
        assert queue.state(job["id"])["taken_back_for"] == "silent"
        return {"done": True}

    mk_runner(client, {"echo": handler}).serve(once=True)
    final = queue.state(job["id"])
    assert (
        seen == [False]
        and final["status"] == "done"
        and final["result"] == {"done": True}
    )


def test_a_job_that_ran_too_long_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV, TOKEN)
    t = [1_000_000.0]
    queue = RunnerQueue(
        tmp_path / "jobs", clock=lambda: t[0], fresh_after=60, max_run=100
    )
    client = TestClient(mk_door_app(lambda: queue, token_env=ENV))
    queue.enqueue("echo", {})
    seen = []

    def handler(job, ctx):
        queue.heartbeat("box", kinds=["echo"], busy=job["id"])
        t[0] += 101
        queue.heartbeat("box", kinds=["echo"], busy=job["id"])
        seen.append(ctx.cancelled())

    mk_runner(client, {"echo": handler}).serve(once=True)
    assert seen == [True]
