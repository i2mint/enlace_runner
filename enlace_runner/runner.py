"""The runner: a process on a machine that can do the work, pulling jobs through the door.

It pulls (the server never calls it, so it needs no open port): it sends a heartbeat every
``heartbeat_s`` seconds from a background thread, asks for the next job every ``poll_s``
seconds when idle, runs the job's *handler* and posts the outcome. One job at a time. A
result or a failure is posted again with backoff for up to ``deliver_for`` seconds while
the server is away (a deploy, a timeout), so finished work is not lost to a 502.

A handler is ``handler(job: dict, ctx) -> dict | None``. ``ctx`` offers
``input_names()``, ``input_path(name)`` (the input blob, downloaded to the job's temp folder),
``workdir``, ``progress(text, fraction=None)``, ``put_output(name, path_or_bytes)`` and
``cancelled()``. The returned dict is the job's ``result``; an exception fails the job with
its message.

    from enlace_runner.runner import Runner

    def echo(job, ctx):
        ctx.put_output("out", ctx.input_path("text").read_bytes().upper())
        return {"ok": True}

    Runner("https://example.org/api/door", token, {"echo": echo}).serve()

Needs the ``runner`` extra (requests). The command line is ``python -m enlace_runner run``.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

log = logging.getLogger("enlace_runner")

DFLT_TOKEN_ENV = "ENLACE_RUNNER_TOKEN"
#: Seconds one request to the server may take (an output upload can be large).
REQUEST_TIMEOUT = 120
#: Seconds a result (or a failure) is posted again while the server is away.
DFLT_DELIVER_FOR = 10 * 60.0
#: First and longest wait between two delivery attempts (doubling in between).
DFLT_RETRY_EVERY = 5.0
RETRY_MAX = 60.0

Handler = Callable[[dict, "JobContext"], "dict | None"]


def read_token(*, env: str = DFLT_TOKEN_ENV, token_file=None) -> str:
    """The token from ``$env``, else from the file ``token_file``; ``SystemExit`` if neither."""
    token = os.environ.get(env, "").strip()
    if not token and token_file and Path(token_file).expanduser().is_file():
        token = Path(token_file).expanduser().read_text().strip()
    if not token:
        raise SystemExit(
            f"no runner token: set ${env} or write it to a file and pass --token-file"
        )
    return token


@contextlib.contextmanager
def keep_awake():
    """Hold off idle sleep for the block: macOS ``caffeinate -i -w <pid>`` (it also ends
    if this process dies); nothing where there is no ``caffeinate``."""
    exe = shutil.which("caffeinate")
    if exe is None:
        yield
        return
    proc = subprocess.Popen([exe, "-i", "-w", str(os.getpid())])
    try:
        yield
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def call_in_process(handler: Handler, job: dict, ctx: "JobContext"):
    """The default executor: call the handler in this process."""
    return handler(job, ctx)


class JobContext:
    """What a handler gets besides the job: files, progress, outputs, cancellation."""

    def __init__(self, runner: "Runner", job: dict, workdir: Path):
        self._runner, self.job, self.workdir = runner, job, Path(workdir)

    def input_names(self) -> list[str]:
        """Names of the job's input blobs (from the claimed record)."""
        return list(self.job.get("inputs", []))

    def input_path(self, name: str) -> Path:
        """The input blob ``name``, downloaded (once) into the job's temp folder."""
        path = self.workdir / "inputs" / name
        if not path.exists():
            response = self._runner._get(
                f"/jobs/{self.job['id']}/inputs/{name}",
                params={"runner": self._runner.name},
            )
            response.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(response.content)
        return path

    def progress(self, text: str, fraction: float | None = None) -> None:
        """Tell the server what is happening now (best effort: a failure is only logged)."""
        try:
            self._runner._post(
                f"/jobs/{self.job['id']}/progress",
                json={"runner": self._runner.name, "text": text, "fraction": fraction},
            )
        except Exception as error:  # progress is a courtesy
            log.warning("progress not posted: %s", error)

    def put_output(self, name: str, path_or_bytes) -> None:
        """Post an output blob: bytes, or the path of a file."""
        data = path_or_bytes
        if not isinstance(data, (bytes, bytearray)):
            data = Path(data).read_bytes()
        response = self._runner._post_retrying(
            f"/jobs/{self.job['id']}/outputs/{name}",
            f"job {self.job['id']}: delivering output {name!r}",
            params={"runner": self._runner.name},
            data=bytes(data),
            headers={"Content-Type": "application/octet-stream"},
        )
        response.raise_for_status()

    def cancelled(self) -> bool:
        """Whether the handler should stop: the job was cancelled, given to another
        runner, or taken back for running too long or being dropped.

        A job taken back only because this runner went silent is not a cancel while
        nobody else holds it: the silence may be the server's own (a restart answering
        502 for a minute), and the queue still takes this runner's late report. A server
        that is away (an error, a 5xx) is never read as a cancel either.
        """
        me = self._runner.name
        try:
            response = self._runner._get(
                f"/jobs/{self.job['id']}", params={"runner": me}
            )
        except Exception:
            return False
        if response.status_code == 409:
            return True
        if response.status_code != 200:
            return False
        job = response.json()
        status, holder = job.get("status"), job.get("claimed_by")
        if status == "claimed":
            return holder != me
        lately_mine = (
            status in ("queued", "error")
            and not holder
            and (job.get("last_claimed_by") or "") == me
        )
        return not (lately_mine and job.get("taken_back_for") == "silent")


class Runner:
    """Pull jobs from a door and do them.

    Args:
        base_url: The door's base URL.
        token: The shared secret (see :func:`read_token`).
        handlers: ``kind -> handler``; the kinds are what this runner serves.
        name: This machine's name in the queue's records (default: the host name).
        executor: ``(handler, job, ctx) -> result``, what actually calls the handler
            (default :func:`call_in_process`). This is the seam for a capped executor
            (slots, nice, memory limit): see reeleehq/songmill#5 (``run_capped``).
        poll_s: Seconds between claims when idle.
        heartbeat_s: Seconds between heartbeats.
        workdir: Parent of the per-job temp folders (default: the system temp folder).
        deliver_for: Seconds a result or failure report is retried while the server is away.
        retry_every: The first wait between two delivery attempts (it doubles, to a minute).
        awake: A context-manager factory held around each job (default :func:`keep_awake`).
        session: A ``requests.Session``-like object (tests).
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        handlers: Mapping[str, Handler],
        *,
        name: str | None = None,
        executor: Callable = call_in_process,
        poll_s: float = 5.0,
        heartbeat_s: float = 20.0,
        workdir=None,
        deliver_for: float = DFLT_DELIVER_FOR,
        retry_every: float = DFLT_RETRY_EVERY,
        awake: Callable[[], contextlib.AbstractContextManager] = keep_awake,
        session=None,
    ):
        if session is None:
            import requests

            session = requests.Session()
        self.base_url = base_url.rstrip("/")
        self.handlers = dict(handlers)
        self.kinds = sorted(self.handlers)
        self.name = (
            name
            or socket.gethostname().split(".")[0].lower().replace(" ", "-")[:64]
            or "runner"
        )
        self.executor = executor
        self.poll_s, self.heartbeat_s = poll_s, heartbeat_s
        self.workdir = Path(workdir) if workdir else None
        self.deliver_for, self.retry_every = deliver_for, retry_every
        self.awake = awake
        self.session = session
        self.session.headers["Authorization"] = f"Bearer {token}"
        self.busy = ""
        self._stop = threading.Event()
        self._beater: threading.Thread | None = None

    # -- http ----------------------------------------------------------------------

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _refused(self, response):
        if response.status_code == 401:
            raise SystemExit(
                "the server refused the runner token (401); check it matches the server's"
            )
        return response

    def _post(self, path: str, **kwargs):
        return self._refused(
            self.session.post(self._url(path), timeout=REQUEST_TIMEOUT, **kwargs)
        )

    def _get(self, path: str, **kwargs):
        return self._refused(
            self.session.get(self._url(path), timeout=REQUEST_TIMEOUT, **kwargs)
        )

    def _post_retrying(self, path: str, what: str, **kwargs):
        """POST until the server answers below 500, retrying with backoff for
        ``deliver_for`` seconds; then raise."""
        deadline = time.monotonic() + self.deliver_for
        delay = self.retry_every
        while True:
            try:
                response = self._post(path, **kwargs)
                if response.status_code < 500:
                    return response
                problem = f"HTTP {response.status_code}"
            except SystemExit:
                raise
            except Exception as error:  # the server is away (a deploy), or slow
                problem = f"{type(error).__name__}: {error}"
            if self._stop.is_set() or time.monotonic() + delay > deadline:
                raise RuntimeError(
                    f"{what}: the server did not take it for {self.deliver_for:.0f} s ({problem})"
                )
            log.warning("%s: %s; trying again in %.0f s", what, problem, delay)
            time.sleep(delay)
            delay = min(delay * 2, RETRY_MAX)

    # -- heartbeat -------------------------------------------------------------------

    def heartbeat(self) -> None:
        """Send one heartbeat now."""
        self._post(
            "/heartbeat",
            json={
                "runner": self.name,
                "kinds": self.kinds,
                "busy": self.busy,
                "info": {},
            },
        ).raise_for_status()

    def _beat_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.heartbeat()
            except SystemExit as error:
                log.error("%s", error)
                stop.set()
                return
            except Exception as error:  # the server is away: keep trying
                log.warning("heartbeat failed: %s", error)
            stop.wait(self.heartbeat_s)

    @contextlib.contextmanager
    def _beating(self):
        """A heartbeat thread for the block, unless ``serve`` already runs one."""
        if self._beater is not None and self._beater.is_alive():
            yield
            return
        stop = threading.Event()
        beater = threading.Thread(target=self._beat_forever, args=(stop,), daemon=True)
        beater.start()
        try:
            yield
        finally:
            stop.set()
            beater.join(timeout=5)

    # -- jobs ------------------------------------------------------------------------

    def claim(self) -> dict | None:
        """The next job record for this runner's kinds, or None."""
        response = self._post("/claim", json={"runner": self.name, "kinds": self.kinds})
        if response.status_code == 204:
            return None
        response.raise_for_status()
        return response.json()

    def _report(self, path: str, what: str, job_id: str, **kwargs) -> None:
        response = self._post_retrying(path, what, **kwargs)
        if response.status_code in (
            404,
            409,
        ):  # given to another runner, cancelled, or released
            log.warning(
                "job %s: the server no longer wants it from this runner; dropped",
                job_id,
            )
        else:
            response.raise_for_status()

    def run_job(self, job: dict) -> None:
        """Do one job and report its result or its failure."""
        with self.awake(), self._beating():
            self._run_job(job)

    def _run_job(self, job: dict) -> None:
        id = job["id"]
        self.busy = id
        base = str(self.workdir) if self.workdir else None
        if base:
            Path(base).mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix="enlace_runner_job_", dir=base))
        started = time.monotonic()
        log.info("job %s: %s", id, job["kind"])
        try:
            try:
                handler = self.handlers[job["kind"]]
                result = self.executor(handler, job, JobContext(self, job, workdir))
                if result is not None and not isinstance(result, dict):
                    raise TypeError(
                        f"a handler returns a dict or None, not {type(result).__name__}"
                    )
            except Exception as error:  # the job failed: final, report it
                log.exception("job %s failed", id)
                self._report(
                    f"/jobs/{id}/error",
                    f"job {id}: reporting the failure",
                    id,
                    json={
                        "runner": self.name,
                        "error": f"{type(error).__name__}: {error}"[:4000],
                    },
                )
                return
            self._report(
                f"/jobs/{id}/complete",
                f"job {id}: delivering the result",
                id,
                json={"runner": self.name, "result": result},
            )
            log.info("job %s: done in %.0f s", id, time.monotonic() - started)
        finally:
            self.busy = ""
            shutil.rmtree(workdir, ignore_errors=True)

    def serve(self, once: bool = False) -> None:
        """Beat and work until stopped (``once``: return after the first job or empty claim)."""
        self._beater = threading.Thread(
            target=self._beat_forever, args=(self._stop,), daemon=True
        )
        self._beater.start()
        backoff = self.poll_s
        log.info("runner %s serving %s at %s", self.name, self.kinds, self.base_url)
        try:
            while not self._stop.is_set():
                try:
                    job = self.claim()
                    backoff = self.poll_s
                except SystemExit:
                    raise
                except (
                    Exception
                ) as error:  # the server is away: wait longer, up to a minute
                    log.warning("claim failed: %s", error)
                    job, backoff = None, min(backoff * 2, 60.0)
                if job is not None:
                    try:
                        self.run_job(job)
                    except SystemExit:
                        raise
                    except Exception as error:
                        # Nothing more to post: the job is still ours on the server, and our
                        # next claim hands it back to the queue, to run again.
                        log.warning("job %s: %s", job.get("id"), error)
                if once:
                    return
                if job is None:
                    self._stop.wait(backoff)
        finally:
            self._stop.set()

    def stop(self) -> None:
        """Ask ``serve`` to return."""
        self._stop.set()


def load_handlers(spec: str) -> dict:
    """``"module:attr"`` -> the handlers dict (``attr`` is a dict, or a function returning one)."""
    module, _, attr = spec.partition(":")
    if not module or not attr:
        raise ValueError(f"--handlers must look like module:attr, got {spec!r}")
    value = getattr(importlib.import_module(module), attr)
    return dict(value() if callable(value) else value)


def main(argv=None) -> None:
    """The command line: ``python -m enlace_runner run --url ... --handlers module:attr``."""
    parser = argparse.ArgumentParser(
        prog="enlace_runner", description="Run jobs pulled from a door."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="serve jobs until stopped")
    run.add_argument("--url", required=True, help="the door's base URL")
    run.add_argument(
        "--handlers", required=True, help="module:attr, a dict kind -> handler"
    )
    run.add_argument(
        "--token-env", default=DFLT_TOKEN_ENV, help="env var holding the token"
    )
    run.add_argument(
        "--token-file", type=Path, default=None, help="file holding the token"
    )
    run.add_argument(
        "--name", default=None, help="this machine's name (default: the host name)"
    )
    run.add_argument("--poll-s", type=float, default=5.0)
    run.add_argument("--heartbeat-s", type=float, default=20.0)
    run.add_argument("--workdir", type=Path, default=None)
    run.add_argument(
        "--once", action="store_true", help="do at most one job, then exit"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    runner = Runner(
        args.url,
        read_token(env=args.token_env, token_file=args.token_file),
        load_handlers(args.handlers),
        name=args.name,
        poll_s=args.poll_s,
        heartbeat_s=args.heartbeat_s,
        workdir=args.workdir,
    )
    try:
        runner.serve(once=args.once)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
