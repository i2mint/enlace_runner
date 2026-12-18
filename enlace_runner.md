> built 2026-12-18 18:48 UTC from b74094e (main) · enlace_runner 0.0.3. Details: build_info.json

# index.html.md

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


# api.html.md

# API reference

| [`enlace_runner`](_autosummary/enlace_runner.html.md#module-enlace_runner)   | A job queue for work done on machines that have no open port.   |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------------|


# _autosummary/enlace_runner.html.md

# enlace_runner

A job queue for work done on machines that have no open port.

Three parts, each usable alone:

- [`enlace_runner.queue`](_autosummary/enlace_runner.queue.html.md#module-enlace_runner.queue): [`RunnerQueue`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue), file-locked JSON job records with named
  input and output blobs (standard library only).
- `enlace_runner.door`: token-checked FastAPI endpoints over a queue (extra `door`).
- [`enlace_runner.runner`](_autosummary/enlace_runner.runner.html.md#module-enlace_runner.runner): `Runner`, which pulls jobs through the door and runs
  handlers (extra `runner`).

### Classes

| [`RunnerQueue`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue)(store, \*[, clock, fresh_after, ...])   | Jobs for runners, over a local folder.   |
|------------------------------------------------------------------------------------------------------|------------------------------------------|

### Exceptions

| [`JobGone`](_autosummary/enlace_runner.html.md#enlace_runner.JobGone)   | The job (or a blob of it) does not exist (released, or never made).    |
|------------------------------------------------------------|------------------------------------------------------------------------|
| [`NotYours`](_autosummary/enlace_runner.html.md#enlace_runner.NotYours)  | The job is not claimed by this runner (it was taken back, or settled). |

### *exception* enlace_runner.JobGone

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

The job (or a blob of it) does not exist (released, or never made).

### *exception* enlace_runner.NotYours

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The job is not claimed by this runner (it was taken back, or settled).

### *class* enlace_runner.RunnerQueue(store, \*, clock=<built-in function time>, fresh_after=60.0, max_attempts=2, max_run=2700.0, max_wait=43200.0, lock_path=None, awake_since=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Jobs for runners, over a local folder.

* **Parameters:**
  * **store** – A folder (path), or a `MutableMapping[str, bytes]` for records and blobs.
  * **clock** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`float`](https://docs.python.org/3/builtins/functions.html#float)]) – Seconds since the epoch (tests).
  * **fresh_after** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a heartbeat keeps a runner online.
  * **max_attempts** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Times a job is handed out before it fails.
  * **max_run** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a claimed job may run before it is taken back.
  * **max_wait** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a job may wait unclaimed before it fails.
  * **lock_path** – The lock file (default `<folder>.lock`). With a mapping and no
    `lock_path` the lock is in-process only.
  * **awake_since** ([`float`](https://docs.python.org/3/builtins/functions.html#float) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – When this server started listening (default: when the queue is
    made, so make it once per process). Silence is counted from no earlier than
    this: while the server itself was down (a deploy, a restart) its runners
    could not reach it, so a runner gets a full `fresh_after` after a restart
    to check in before its job is taken back.

#### cancel(id)

Cancel a queued or claimed job (a settled job is left as it is). A runner
holding it can see this ([`view()`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue.view)) and its late reports are refused.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### claim(runner, kinds=None, `*`, platforms=None)

Hand the oldest queued job of `kinds` to `runner` (None when there is none).

A runner does one job at a time, so a job it still holds when it asks for another
was dropped (the process crashed and was restarted under the same name, its
heartbeat never stopping): that job is taken back first.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### complete(id, runner, `*`, result=None)

Mark a held job done, with its JSON `result`.

A report from a runner whose job was taken back (it went silent, say a laptop
asleep mid-job, then woke and finished) or given up on is still taken while nobody
else holds the job. A second report from the runner that delivered one is a no-op
(an upload retried because its answer was lost).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### enqueue(kind, params, `*`, inputs=None, meta=None)

Queue a job; returns its record (`record["id"]` is its id).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### fail(id, runner, error)

Mark a held job failed (final, not retried). Also taken from the runner that
held it last while nobody else does, so a job taken back meanwhile is not handed
out again to fail the same way.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### heartbeat(runner, `*`, kinds=None, busy='', info=None, platforms=None)

Record that `runner` is alive and serves `kinds` (busy on job `busy`).

`platforms` is accepted as an alias of `kinds`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### input(id, name, runner)

An input blob of a job this runner holds.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### inputs(id)

Names of the job’s input blobs.

* **Return type:**
  [`list`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list(`*`, kind=None, open_only=False)

Records, oldest first, settled now; optionally of one `kind`, only open ones.

* **Return type:**
  [`list`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

#### online(kind)

Whether some runner serving `kind` was heard from recently.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### output(id, name)

An output blob.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### outputs(id)

Names of the job’s output blobs.

* **Return type:**
  [`list`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### progress(id, runner, text, fraction=None)

Post what the runner is doing now (a short text, an optional 0..1 fraction).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### put_output(id, runner, name, data)

Store a named output blob (also accepted from a runner whose claim was taken
back, while nobody else holds the job). Posting a name again replaces it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### release(id)

Forget the job and its blobs (the app has what it needs, or gave up).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### runners()

Every runner’s last heartbeat, with `online` computed now: heard from
recently, and not on one job for longer than `max_run` (a hung process whose
heartbeat goes on must not keep the kind offered).

* **Return type:**
  [`list`](_autosummary/enlace_runner.html.md#enlace_runner.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

#### state(id)

The job’s record, settled now (raises [`JobGone`](_autosummary/enlace_runner.html.md#enlace_runner.JobGone)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### view(id, runner)

The record, for the runner that holds (or held) the job: a runner uses it to
see that the job was cancelled or taken back. Others get [`NotYours`](_autosummary/enlace_runner.html.md#enlace_runner.NotYours).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### Modules

| [`queue`](_autosummary/enlace_runner.queue.html.md#module-enlace_runner.queue)   | The job queue between an app and runners on other machines.                             |
|-------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`runner`](_autosummary/enlace_runner.runner.html.md#module-enlace_runner.runner) | The runner: a process on a machine that can do the work, pulling jobs through the door. |


# _autosummary/enlace_runner.queue.html.md

# enlace_runner.queue

The job queue between an app and runners on other machines.

A *runner* on a machine that can do the work (it has the models, the GPU, the memory)
pulls jobs from here: the server never calls the runner, so the runner needs no open
port. The runner talks to the endpoints of `enlace_runner.door`; the app enqueues
jobs and reads their state.

A job has a `kind` (a string the app chooses, e.g. `"render"`), JSON `params`, any
number of NAMED input blobs and, once done, a JSON `result` and any number of NAMED
output blobs. A job’s life: `queued` -> `claimed` (by one runner) -> `done` |
`error` | `cancelled`.

Like a record in a cache, a job is *settled on read*: a claimed job whose runner has gone
silent (no heartbeat for `fresh_after` seconds), has run longer than `max_run`, or
asks for new work while still holding it (a runner does one job at a time, so it
restarted mid-job) goes back to `queued`, or to `error` once it has been handed out
`max_attempts` times; a job nobody claims within `max_wait` fails. The queue owns
these timeouts. A runner whose claim was taken back may still report on the job (a
result, a failure) while nobody else holds it. A kind is *online* while some runner
serving it has sent a heartbeat within `fresh_after` seconds and is not stuck on one
job for longer than `max_run`.

Storage: one flat folder (any `MutableMapping[str, bytes]` may stand in) holding
`job-<id>.json`, the blobs `job-<id>.in.<name>` and `job-<id>.out.<name>`, and
`runner-<name>.json` for each runner’s last heartbeat. State changes are made under a
lock (`fcntl` on `<folder>.lock`), so several server processes never hand one job to
two runners.

```pycon
>>> import tempfile
>>> q = RunnerQueue(tempfile.mkdtemp())
>>> job = q.enqueue("echo", {"n": 1}, inputs={"text": b"hi"})
>>> q.heartbeat("box", kinds=["echo"])["runner"]
'box'
>>> q.claim("box", ["echo"])["status"]
'claimed'
>>> q.complete(job["id"], "box", result={"ok": True})["status"]
'done'
```

### Module Attributes

| [`DFLT_FRESH_AFTER`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.DFLT_FRESH_AFTER)   | Seconds since a runner's last heartbeat within which it counts as online.               |
|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`DFLT_MAX_ATTEMPTS`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.DFLT_MAX_ATTEMPTS)  | Times a job is handed out before a runner that keeps dying on it fails it for good.     |
| [`DFLT_MAX_RUN`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.DFLT_MAX_RUN)       | Seconds a claimed job may run before it is taken back (a hung runner that still beats). |
| [`DFLT_MAX_WAIT`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.DFLT_MAX_WAIT)      | Seconds a job may wait unclaimed before it fails (a runner may sleep through a night).  |
| [`NAME_PATTERN`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.NAME_PATTERN)       | The pattern runner names, kinds and blob names must match.                              |

### Functions

| [`check_name`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.check_name)(name[, what])   | `name` if it matches [`NAME_PATTERN`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.NAME_PATTERN), else `ValueError`.                                 |
|-----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| [`file_lock`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.file_lock)(path)            | Hold an exclusive lock on `path` for the block, across processes and threads (`flock` on an open of its own each time; not reentrant). |

### Classes

| [`FlatFiles`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.FlatFiles)(folder)                                 | Flat `name -> bytes` files in one folder (created on first write).   |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| [`RunnerQueue`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue)(store, \*[, clock, fresh_after, ...]) | Jobs for runners, over a local folder.                               |

### Exceptions

| [`JobGone`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.JobGone)   | The job (or a blob of it) does not exist (released, or never made).    |
|------------------------------------------------------------|------------------------------------------------------------------------|
| [`NotYours`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.NotYours)  | The job is not claimed by this runner (it was taken back, or settled). |

### enlace_runner.queue.DFLT_FRESH_AFTER *= 60.0*

Seconds since a runner’s last heartbeat within which it counts as online.

### enlace_runner.queue.DFLT_MAX_ATTEMPTS *= 2*

Times a job is handed out before a runner that keeps dying on it fails it for good.

### enlace_runner.queue.DFLT_MAX_RUN *= 2700.0*

Seconds a claimed job may run before it is taken back (a hung runner that still beats).

### enlace_runner.queue.DFLT_MAX_WAIT *= 43200.0*

Seconds a job may wait unclaimed before it fails (a runner may sleep through a night).

### *class* enlace_runner.queue.FlatFiles(folder)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

Flat `name -> bytes` files in one folder (created on first write).

Writes are atomic (temp file, then rename): a reader never sees half a record.

### *exception* enlace_runner.queue.JobGone

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

The job (or a blob of it) does not exist (released, or never made).

### enlace_runner.queue.NAME_PATTERN *= '^[A-Za-z0-9._-]{1,64}$'*

The pattern runner names, kinds and blob names must match.

### *exception* enlace_runner.queue.NotYours

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The job is not claimed by this runner (it was taken back, or settled).

### *class* enlace_runner.queue.RunnerQueue(store, \*, clock=<built-in function time>, fresh_after=60.0, max_attempts=2, max_run=2700.0, max_wait=43200.0, lock_path=None, awake_since=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Jobs for runners, over a local folder.

* **Parameters:**
  * **store** – A folder (path), or a `MutableMapping[str, bytes]` for records and blobs.
  * **clock** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`float`](https://docs.python.org/3/builtins/functions.html#float)]) – Seconds since the epoch (tests).
  * **fresh_after** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a heartbeat keeps a runner online.
  * **max_attempts** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Times a job is handed out before it fails.
  * **max_run** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a claimed job may run before it is taken back.
  * **max_wait** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a job may wait unclaimed before it fails.
  * **lock_path** – The lock file (default `<folder>.lock`). With a mapping and no
    `lock_path` the lock is in-process only.
  * **awake_since** ([`float`](https://docs.python.org/3/builtins/functions.html#float) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – When this server started listening (default: when the queue is
    made, so make it once per process). Silence is counted from no earlier than
    this: while the server itself was down (a deploy, a restart) its runners
    could not reach it, so a runner gets a full `fresh_after` after a restart
    to check in before its job is taken back.

#### cancel(id)

Cancel a queued or claimed job (a settled job is left as it is). A runner
holding it can see this ([`view()`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue.view)) and its late reports are refused.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### claim(runner, kinds=None, `*`, platforms=None)

Hand the oldest queued job of `kinds` to `runner` (None when there is none).

A runner does one job at a time, so a job it still holds when it asks for another
was dropped (the process crashed and was restarted under the same name, its
heartbeat never stopping): that job is taken back first.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### complete(id, runner, `*`, result=None)

Mark a held job done, with its JSON `result`.

A report from a runner whose job was taken back (it went silent, say a laptop
asleep mid-job, then woke and finished) or given up on is still taken while nobody
else holds the job. A second report from the runner that delivered one is a no-op
(an upload retried because its answer was lost).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### enqueue(kind, params, `*`, inputs=None, meta=None)

Queue a job; returns its record (`record["id"]` is its id).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### fail(id, runner, error)

Mark a held job failed (final, not retried). Also taken from the runner that
held it last while nobody else does, so a job taken back meanwhile is not handed
out again to fail the same way.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### heartbeat(runner, `*`, kinds=None, busy='', info=None, platforms=None)

Record that `runner` is alive and serves `kinds` (busy on job `busy`).

`platforms` is accepted as an alias of `kinds`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### input(id, name, runner)

An input blob of a job this runner holds.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### inputs(id)

Names of the job’s input blobs.

* **Return type:**
  [`list`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list(`*`, kind=None, open_only=False)

Records, oldest first, settled now; optionally of one `kind`, only open ones.

* **Return type:**
  [`list`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

#### online(kind)

Whether some runner serving `kind` was heard from recently.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### output(id, name)

An output blob.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### outputs(id)

Names of the job’s output blobs.

* **Return type:**
  [`list`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### progress(id, runner, text, fraction=None)

Post what the runner is doing now (a short text, an optional 0..1 fraction).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### put_output(id, runner, name, data)

Store a named output blob (also accepted from a runner whose claim was taken
back, while nobody else holds the job). Posting a name again replaces it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### release(id)

Forget the job and its blobs (the app has what it needs, or gave up).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### runners()

Every runner’s last heartbeat, with `online` computed now: heard from
recently, and not on one job for longer than `max_run` (a hung process whose
heartbeat goes on must not keep the kind offered).

* **Return type:**
  [`list`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

#### state(id)

The job’s record, settled now (raises [`JobGone`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.JobGone)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### view(id, runner)

The record, for the runner that holds (or held) the job: a runner uses it to
see that the job was cancelled or taken back. Others get [`NotYours`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.NotYours).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace_runner.queue.check_name(name, what='name')

`name` if it matches [`NAME_PATTERN`](_autosummary/enlace_runner.queue.html.md#enlace_runner.queue.NAME_PATTERN), else `ValueError`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### enlace_runner.queue.file_lock(path)

Hold an exclusive lock on `path` for the block, across processes and threads
(`flock` on an open of its own each time; not reentrant).


# _autosummary/enlace_runner.runner.html.md

# enlace_runner.runner

The runner: a process on a machine that can do the work, pulling jobs through the door.

It pulls (the server never calls it, so it needs no open port): it sends a heartbeat every
`heartbeat_s` seconds from a background thread, asks for the next job every `poll_s`
seconds when idle, runs the job’s *handler* and posts the outcome. One job at a time. A
result or a failure is posted again with backoff for up to `deliver_for` seconds while
the server is away (a deploy, a timeout), so finished work is not lost to a 502.

A handler is `handler(job: dict, ctx) -> dict | None`. `ctx` offers
`input_names()`, `input_path(name)` (the input blob, downloaded to the job’s temp folder),
`workdir`, `progress(text, fraction=None)`, `put_output(name, path_or_bytes)` and
`cancelled()`. The returned dict is the job’s `result`; an exception fails the job with
its message.

> from enlace_runner.runner import Runner

> def echo(job, ctx):

> ```default
> ctx.put_output("out", ctx.input_path("text").read_bytes().upper())
> return {"ok": True}
> ```

> Runner(”[https://example.org/api/door](https://example.org/api/door)”, token, {“echo”: echo}).serve()

Needs the `runner` extra (requests). The command line is `python -m enlace_runner run`.

### Module Attributes

| [`REQUEST_TIMEOUT`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.REQUEST_TIMEOUT)   | Seconds one request to the server may take (an output upload can be large).   |
|--------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`DFLT_DELIVER_FOR`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.DFLT_DELIVER_FOR)  | Seconds a result (or a failure) is posted again while the server is away.     |
| [`DFLT_RETRY_EVERY`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.DFLT_RETRY_EVERY)  | First and longest wait between two delivery attempts (doubling in between).   |

### Functions

| [`call_in_process`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.call_in_process)(handler, job, ctx)   | The default executor: call the handler in this process.                                                                                        |
|---------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| [`keep_awake`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.keep_awake)()                         | Hold off idle sleep for the block: macOS `caffeinate -i -w <pid>` (it also ends if this process dies); nothing where there is no `caffeinate`. |
| [`load_handlers`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.load_handlers)(spec)                  | `"module:attr"` -> the handlers dict (`attr` is a dict, or a function returning one).                                                          |
| [`main`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.main)([argv])                         | The command line: <br/><br/>```<br/>``<br/>```<br/><br/>python -m enlace_runner run --url .                                                    |
| [`read_token`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.read_token)(\*[, env, token_file])    | The token from `$env`, else from the file `token_file`; `SystemExit` if neither.                                                               |

### Classes

| [`JobContext`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.JobContext)(runner, job, workdir)                   | What a handler gets besides the job: files, progress, outputs, cancellation.   |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`Runner`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.Runner)(base_url, token, handlers, \*[, name, ...]) | Pull jobs from a door and do them.                                             |

### enlace_runner.runner.DFLT_DELIVER_FOR *= 600.0*

Seconds a result (or a failure) is posted again while the server is away.

### enlace_runner.runner.DFLT_RETRY_EVERY *= 5.0*

First and longest wait between two delivery attempts (doubling in between).

### *class* enlace_runner.runner.JobContext(runner, job, workdir)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a handler gets besides the job: files, progress, outputs, cancellation.

#### cancelled()

Whether the handler should stop: the job was cancelled, given to another
runner, or taken back for running too long or being dropped.

A job taken back only because this runner went silent is not a cancel while
nobody else holds it: the silence may be the server’s own (a restart answering
502 for a minute), and the queue still takes this runner’s late report. A server
that is away (an error, a 5xx) is never read as a cancel either.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### input_names()

Names of the job’s input blobs (from the claimed record).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### input_path(name)

The input blob `name`, downloaded (once) into the job’s temp folder.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

#### progress(text, fraction=None)

Tell the server what is happening now (best effort: a failure is only logged).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_output(name, path_or_bytes)

Post an output blob: bytes, or the path of a file.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace_runner.runner.REQUEST_TIMEOUT *= 120*

Seconds one request to the server may take (an output upload can be large).

### *class* enlace_runner.runner.Runner(base_url, token, handlers, \*, name=None, executor=<function call_in_process>, poll_s=5.0, heartbeat_s=20.0, workdir=None, deliver_for=600.0, retry_every=5.0, awake=<function keep_awake>, session=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Pull jobs from a door and do them.

* **Parameters:**
  * **base_url** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – The door’s base URL.
  * **token** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – The shared secret (see [`read_token()`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.read_token)).
  * **handlers** ([`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict), [`JobContext`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.JobContext)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]]) – `kind -> handler`; the kinds are what this runner serves.
  * **name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – This machine’s name in the queue’s records (default: the host name).
  * **executor** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)) – `(handler, job, ctx) -> result`, what actually calls the handler
    (default [`call_in_process()`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.call_in_process)). This is the seam for a capped executor
    (slots, nice, memory limit): see reeleehq/songmill#5 (`run_capped`).
  * **poll_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds between claims when idle.
  * **heartbeat_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds between heartbeats.
  * **workdir** – Parent of the per-job temp folders (default: the system temp folder).
  * **deliver_for** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a result or failure report is retried while the server is away.
  * **retry_every** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – The first wait between two delivery attempts (it doubles, to a minute).
  * **awake** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`AbstractContextManager`](https://docs.python.org/3/library/contextlib.html#contextlib.AbstractContextManager)]) – A context-manager factory held around each job (default [`keep_awake()`](_autosummary/enlace_runner.runner.html.md#enlace_runner.runner.keep_awake)).
  * **session** – A `requests.Session`-like object (tests).

#### claim()

The next job record for this runner’s kinds, or None.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### heartbeat()

Send one heartbeat now.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### run_job(job)

Do one job and report its result or its failure.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### serve(once=False)

Beat and work until stopped (`once`: return after the first job or empty claim).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### stop()

Ask `serve` to return.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace_runner.runner.call_in_process(handler, job, ctx)

The default executor: call the handler in this process.

### enlace_runner.runner.keep_awake()

Hold off idle sleep for the block: macOS `caffeinate -i -w <pid>` (it also ends
if this process dies); nothing where there is no `caffeinate`.

### enlace_runner.runner.load_handlers(spec)

`"module:attr"` -> the handlers dict (`attr` is a dict, or a function returning one).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### enlace_runner.runner.main(argv=None)

The command line: `python -m enlace_runner run --url ... --handlers module:attr`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### enlace_runner.runner.read_token(`*`, env='ENLACE_RUNNER_TOKEN', token_file=None)

The token from `$env`, else from the file `token_file`; `SystemExit` if neither.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-18 18:48 UTC** from commit b74094e on branch main, for **enlace_runner 0.0.3** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b74094e89075898ea97913ab177dd6abe2d42dc9 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/enlace_runner  |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/enlace_runner                                                          |
| Run          | 50364138514                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b74094e89075898ea97913ab177dd6abe2d42dc9 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #006e60                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.3, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/i2mint/enlace_runner && cd enlace_runner
git checkout b74094e89075898ea97913ab177dd6abe2d42dc9
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


