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

| [`REQUEST_TIMEOUT`](#enlace_runner.runner.REQUEST_TIMEOUT)   | Seconds one request to the server may take (an output upload can be large).   |
|--------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`DFLT_DELIVER_FOR`](#enlace_runner.runner.DFLT_DELIVER_FOR)  | Seconds a result (or a failure) is posted again while the server is away.     |
| [`DFLT_RETRY_EVERY`](#enlace_runner.runner.DFLT_RETRY_EVERY)  | First and longest wait between two delivery attempts (doubling in between).   |

### Functions

| [`call_in_process`](#enlace_runner.runner.call_in_process)(handler, job, ctx)   | The default executor: call the handler in this process.                                                                                        |
|---------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| [`keep_awake`](#enlace_runner.runner.keep_awake)()                         | Hold off idle sleep for the block: macOS `caffeinate -i -w <pid>` (it also ends if this process dies); nothing where there is no `caffeinate`. |
| [`load_handlers`](#enlace_runner.runner.load_handlers)(spec)                  | `"module:attr"` -> the handlers dict (`attr` is a dict, or a function returning one).                                                          |
| [`main`](#enlace_runner.runner.main)([argv])                         | The command line: <br/><br/>```<br/>``<br/>```<br/><br/>python -m enlace_runner run --url .                                                    |
| [`read_token`](#enlace_runner.runner.read_token)(\*[, env, token_file])    | The token from `$env`, else from the file `token_file`; `SystemExit` if neither.                                                               |

### Classes

| [`JobContext`](#enlace_runner.runner.JobContext)(runner, job, workdir)                   | What a handler gets besides the job: files, progress, outputs, cancellation.   |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`Runner`](#enlace_runner.runner.Runner)(base_url, token, handlers, \*[, name, ...]) | Pull jobs from a door and do them.                                             |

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
  * **token** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – The shared secret (see [`read_token()`](#enlace_runner.runner.read_token)).
  * **handlers** ([`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict), [`JobContext`](#enlace_runner.runner.JobContext)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]]) – `kind -> handler`; the kinds are what this runner serves.
  * **name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – This machine’s name in the queue’s records (default: the host name).
  * **executor** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)) – `(handler, job, ctx) -> result`, what actually calls the handler
    (default [`call_in_process()`](#enlace_runner.runner.call_in_process)). This is the seam for a capped executor
    (slots, nice, memory limit): see reeleehq/songmill#5 (`run_capped`).
  * **poll_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds between claims when idle.
  * **heartbeat_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds between heartbeats.
  * **workdir** – Parent of the per-job temp folders (default: the system temp folder).
  * **deliver_for** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds a result or failure report is retried while the server is away.
  * **retry_every** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – The first wait between two delivery attempts (it doubles, to a minute).
  * **awake** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`AbstractContextManager`](https://docs.python.org/3/library/contextlib.html#contextlib.AbstractContextManager)]) – A context-manager factory held around each job (default [`keep_awake()`](#enlace_runner.runner.keep_awake)).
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
