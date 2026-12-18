# enlace_runner

A job queue for work that has to happen on another machine, one with the models, the GPU or the memory, and no open port. The server keeps file-locked JSON job records; a runner on the other machine pulls jobs through a token-checked HTTP door, heartbeats while it works, and posts progress, named output files and a JSON result back. Stale claims are taken back, jobs time out, and a late report from a runner that lost its claim is still accepted while nobody else holds the job. A job taken back only because its runner went silent (perhaps the server itself was restarting and answered 502) is not a cancel: `ctx.cancelled()` stays false and the runner finishes it; the record says why it was taken back in `taken_back_for` (`silent`, `too_long` or `dropped`). Silence is counted only while the server is up: a queue counts from no earlier than when it was made (`awake_since`), so make it once per process and a restarted server gives its runners a full `fresh_after` to check in.

Extracted from a private app. The queue core is standard library only; the door and the runner are extras.

```default
pip install enlace_runner            # the queue
pip install "enlace_runner[door]"    # + FastAPI door (fastapi, pydantic)
pip install "enlace_runner[runner]"  # + the runner (requests)
```

## The server side: enqueue, read state

```python
from enlace_runner import RunnerQueue

queue = RunnerQueue("/var/data/myapp/jobs")  # a folder; the lock is <folder>.lock
job = queue.enqueue("echo", {"loud": True}, inputs={"text": b"hello"})
queue.online("echo")  # is some runner serving this kind?
queue.state(job["id"])  # queued -> claimed -> done | error | cancelled
queue.output(job["id"], "out")  # a named output blob, once done
queue.release(job["id"])  # forget the record and its blobs
```

## The door: what the runner talks to

```python
from enlace_runner.door import mk_door_app

app = mk_door_app(
    lambda: RunnerQueue("/var/data/myapp/jobs"), token_env="MYAPP_RUNNER_TOKEN"
)
```

Every request needs `Authorization: Bearer <value of $MYAPP_RUNNER_TOKEN>`, checked before any body is read; with no token configured everything answers 401. `mk_router(queue_factory)` gives the routes without the check, to mount under your own.

## The runner

```python
from enlace_runner.runner import Runner


def echo(job, ctx):
    ctx.progress("shouting", 0.5)
    ctx.put_output("out", ctx.input_path("text").read_bytes().upper())
    return {"ok": True}  # becomes the job's `result`


Runner("https://example.org/api/door", token, {"echo": echo}).serve()
```

An exception in a handler fails the job with its message. `executor=` wraps the handler call (default: in this process), the seam for a capped executor. The same from a shell:

```default
python -m enlace_runner run --url https://example.org/api/door --token-file ~/.config/myapp/token --handlers mymodule:HANDLERS
```

## Life cycle

`queued` -> `claimed` (one runner) -> `done` | `error` | `cancelled`. A claimed job whose runner stops heartbeating (`fresh_after`), runs past `max_run`, or restarts mid-job goes back to `queued`, or to `error` after `max_attempts` hand-outs; a job nobody claims within `max_wait` fails. Records settle on read, under a file lock, so several server processes never hand one job to two runners. POSIX only (`fcntl`).
