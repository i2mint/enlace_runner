# enlace_runner

A job queue for work done on machines that have no open port.

Three parts, each usable alone:

- [`enlace_runner.queue`](enlace_runner.queue.html.md#module-enlace_runner.queue): [`RunnerQueue`](#enlace_runner.RunnerQueue), file-locked JSON job records with named
  input and output blobs (standard library only).
- `enlace_runner.door`: token-checked FastAPI endpoints over a queue (extra `door`).
- [`enlace_runner.runner`](enlace_runner.runner.html.md#module-enlace_runner.runner): `Runner`, which pulls jobs through the door and runs
  handlers (extra `runner`).

### Classes

| [`RunnerQueue`](#enlace_runner.RunnerQueue)(store, \*[, clock, fresh_after, ...])   | Jobs for runners, over a local folder.   |
|------------------------------------------------------------------------------------------------------|------------------------------------------|

### Exceptions

| [`JobGone`](#enlace_runner.JobGone)   | The job (or a blob of it) does not exist (released, or never made).    |
|------------------------------------------------------------|------------------------------------------------------------------------|
| [`NotYours`](#enlace_runner.NotYours)  | The job is not claimed by this runner (it was taken back, or settled). |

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
holding it can see this ([`view()`](#enlace_runner.RunnerQueue.view)) and its late reports are refused.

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
  [`list`](#enlace_runner.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list(`*`, kind=None, open_only=False)

Records, oldest first, settled now; optionally of one `kind`, only open ones.

* **Return type:**
  [`list`](#enlace_runner.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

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
  [`list`](#enlace_runner.RunnerQueue.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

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
  [`list`](#enlace_runner.RunnerQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

#### state(id)

The job’s record, settled now (raises [`JobGone`](#enlace_runner.JobGone)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### view(id, runner)

The record, for the runner that holds (or held) the job: a runner uses it to
see that the job was cancelled or taken back. Others get [`NotYours`](#enlace_runner.NotYours).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### Modules

| [`queue`](enlace_runner.queue.html.md#module-enlace_runner.queue)   | The job queue between an app and runners on other machines.                             |
|-------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`runner`](enlace_runner.runner.html.md#module-enlace_runner.runner) | The runner: a process on a machine that can do the work, pulling jobs through the door. |
