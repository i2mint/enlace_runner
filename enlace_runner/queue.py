"""The job queue between an app and runners on other machines.

A *runner* on a machine that can do the work (it has the models, the GPU, the memory)
pulls jobs from here: the server never calls the runner, so the runner needs no open
port. The runner talks to the endpoints of :mod:`enlace_runner.door`; the app enqueues
jobs and reads their state.

A job has a ``kind`` (a string the app chooses, e.g. ``"render"``), JSON ``params``, any
number of NAMED input blobs and, once done, a JSON ``result`` and any number of NAMED
output blobs. A job's life: ``queued`` -> ``claimed`` (by one runner) -> ``done`` |
``error`` | ``cancelled``.

Like a record in a cache, a job is *settled on read*: a claimed job whose runner has gone
silent (no heartbeat for ``fresh_after`` seconds), has run longer than ``max_run``, or
asks for new work while still holding it (a runner does one job at a time, so it
restarted mid-job) goes back to ``queued``, or to ``error`` once it has been handed out
``max_attempts`` times; a job nobody claims within ``max_wait`` fails. The queue owns
these timeouts. A runner whose claim was taken back may still report on the job (a
result, a failure) while nobody else holds it. A kind is *online* while some runner
serving it has sent a heartbeat within ``fresh_after`` seconds and is not stuck on one
job for longer than ``max_run``.

Storage: one flat folder (any ``MutableMapping[str, bytes]`` may stand in) holding
``job-<id>.json``, the blobs ``job-<id>.in.<name>`` and ``job-<id>.out.<name>``, and
``runner-<name>.json`` for each runner's last heartbeat. State changes are made under a
lock (``fcntl`` on ``<folder>.lock``), so several server processes never hand one job to
two runners.

>>> import tempfile
>>> q = RunnerQueue(tempfile.mkdtemp())
>>> job = q.enqueue("echo", {"n": 1}, inputs={"text": b"hi"})
>>> q.heartbeat("box", kinds=["echo"])["runner"]
'box'
>>> q.claim("box", ["echo"])["status"]
'claimed'
>>> q.complete(job["id"], "box", result={"ok": True})["status"]
'done'
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, MutableMapping
from pathlib import Path

JOB_PREFIX = "job-"
RUNNER_PREFIX = "runner-"
#: Seconds since a runner's last heartbeat within which it counts as online.
DFLT_FRESH_AFTER = 60.0
#: Times a job is handed out before a runner that keeps dying on it fails it for good.
DFLT_MAX_ATTEMPTS = 2
#: Seconds a claimed job may run before it is taken back (a hung runner that still beats).
DFLT_MAX_RUN = 45 * 60.0
#: Seconds a job may wait unclaimed before it fails (a runner may sleep through a night).
DFLT_MAX_WAIT = 12 * 3600.0
#: The pattern runner names, kinds and blob names must match.
NAME_PATTERN = r"^[A-Za-z0-9._-]{1,64}$"
OPEN = frozenset({"queued", "claimed"})

_NAME = re.compile(NAME_PATTERN)
_JOB_RECORD = re.compile(r"^job-[0-9a-f]{16}\.json$")
_RUNNER_RECORD = re.compile(r"^runner-.+\.json$")


class JobGone(LookupError):
    """The job (or a blob of it) does not exist (released, or never made)."""


class NotYours(RuntimeError):
    """The job is not claimed by this runner (it was taken back, or settled)."""


def check_name(name: str, what: str = "name") -> str:
    """``name`` if it matches :data:`NAME_PATTERN`, else ``ValueError``."""
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError(f"{what} {name!r} must match {NAME_PATTERN}")
    return name


class FlatFiles(MutableMapping):
    """Flat ``name -> bytes`` files in one folder (created on first write).

    Writes are atomic (temp file, then rename): a reader never sees half a record.
    """

    def __init__(self, folder):
        self.folder = Path(folder)

    def _path(self, k: str) -> Path:
        if "/" in k or k.startswith(".") or not k:
            raise KeyError(k)
        return self.folder / k

    def __getitem__(self, k: str) -> bytes:
        try:
            return self._path(k).read_bytes()
        except FileNotFoundError:
            raise KeyError(k) from None

    def __setitem__(self, k: str, v: bytes) -> None:
        path = self._path(k)
        self.folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=f"{k}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(v)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def __delitem__(self, k: str) -> None:
        try:
            self._path(k).unlink()
        except FileNotFoundError:
            raise KeyError(k) from None

    def __iter__(self) -> Iterator[str]:
        if self.folder.is_dir():
            yield from (
                p.name for p in self.folder.iterdir() if not p.name.endswith(".tmp")
            )

    def __len__(self) -> int:
        return sum(1 for _ in self)


@contextlib.contextmanager
def file_lock(path):
    """Hold an exclusive lock on ``path`` for the block, across processes and threads
    (``flock`` on an open of its own each time; not reentrant)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _new_id() -> str:
    return uuid.uuid4().hex[:16]


class RunnerQueue:
    """Jobs for runners, over a local folder.

    Args:
        store: A folder (path), or a ``MutableMapping[str, bytes]`` for records and blobs.
        clock: Seconds since the epoch (tests).
        fresh_after: Seconds a heartbeat keeps a runner online.
        max_attempts: Times a job is handed out before it fails.
        max_run: Seconds a claimed job may run before it is taken back.
        max_wait: Seconds a job may wait unclaimed before it fails.
        lock_path: The lock file (default ``<folder>.lock``). With a mapping and no
            ``lock_path`` the lock is in-process only.
        awake_since: When this server started listening (default: when the queue is
            made, so make it once per process). Silence is counted from no earlier than
            this: while the server itself was down (a deploy, a restart) its runners
            could not reach it, so a runner gets a full ``fresh_after`` after a restart
            to check in before its job is taken back.
    """

    def __init__(
        self,
        store,
        *,
        clock: Callable[[], float] = time.time,
        fresh_after: float = DFLT_FRESH_AFTER,
        max_attempts: int = DFLT_MAX_ATTEMPTS,
        max_run: float = DFLT_MAX_RUN,
        max_wait: float = DFLT_MAX_WAIT,
        lock_path=None,
        awake_since: float | None = None,
    ):
        if isinstance(store, (str, os.PathLike)):
            store = FlatFiles(store)
        self.store: MutableMapping = store
        self.clock = clock
        self.fresh_after = fresh_after
        self.max_attempts = max_attempts
        self.max_run = max_run
        self.max_wait = max_wait
        if lock_path is None and isinstance(store, FlatFiles):
            lock_path = store.folder.parent / f"{store.folder.name}.lock"
        self.lock_path = Path(lock_path) if lock_path is not None else None
        self._thread_lock = threading.Lock()
        self.awake_since = self.clock() if awake_since is None else awake_since

    @contextlib.contextmanager
    def _locked(self):
        """Exclusive across threads, and across processes when there is a lock file."""
        if self.lock_path is None:
            with self._thread_lock:
                yield
        else:
            with file_lock(self.lock_path):
                yield

    # -- records -----------------------------------------------------------------

    def _get(self, key: str):
        try:
            return json.loads(self.store[f"{key}.json"])
        except KeyError:
            return None

    def _put(self, key: str, record: dict) -> dict:
        self.store[f"{key}.json"] = json.dumps(record).encode()
        return record

    def _save(self, job: dict) -> dict:
        return self._put(f"{JOB_PREFIX}{job['id']}", job)

    def _job(self, id: str) -> dict:
        record = self._get(f"{JOB_PREFIX}{id}")
        if record is None:
            raise JobGone(id)
        return record

    def _jobs(self) -> list[dict]:
        out = []
        for k in list(self.store):
            if _JOB_RECORD.match(k):
                record = self._get(k[: -len(".json")])
                if record is not None:
                    out.append(record)
        return out

    def _blob_key(self, id: str, direction: str, name: str) -> str:
        return f"{JOB_PREFIX}{id}.{direction}.{check_name(name, 'blob name')}"

    # -- runners -----------------------------------------------------------------

    def heartbeat(
        self,
        runner: str,
        *,
        kinds: Iterable[str] | None = None,
        busy: str = "",
        info: dict | None = None,
        platforms: Iterable[str] | None = None,
    ) -> dict:
        """Record that ``runner`` is alive and serves ``kinds`` (busy on job ``busy``).

        ``platforms`` is accepted as an alias of ``kinds``.
        """
        kinds = kinds if kinds is not None else (platforms or ())
        now = self.clock()
        last = self._get(f"{RUNNER_PREFIX}{runner}") or {}
        busy_since = (
            (last.get("busy_since") or now)
            if busy and last.get("busy") == busy
            else now
        )
        record = {
            "id": f"{RUNNER_PREFIX}{runner}",
            "runner": runner,
            "kinds": sorted(set(kinds)),
            "busy": busy,
            "busy_since": busy_since if busy else 0,
            "info": info or {},
            "ts": now,
        }
        return self._put(record["id"], record)

    def _alive(self, runner: str, now: float) -> bool:
        """Heard from within ``fresh_after``, counting only time this server was awake."""
        record = self._get(f"{RUNNER_PREFIX}{runner}")
        if record is None:
            return False
        return now - max(record.get("ts", 0), self.awake_since) <= self.fresh_after

    def runners(self) -> list[dict]:
        """Every runner's last heartbeat, with ``online`` computed now: heard from
        recently, and not on one job for longer than ``max_run`` (a hung process whose
        heartbeat goes on must not keep the kind offered)."""
        now = self.clock()
        out = []
        for k in list(self.store):
            if _RUNNER_RECORD.match(k):
                record = self._get(k[: -len(".json")])
                if record is not None:
                    fresh = now - record.get("ts", 0) <= self.fresh_after
                    stuck = (
                        bool(record.get("busy"))
                        and now - (record.get("busy_since") or now) > self.max_run
                    )
                    out.append(
                        {**record, "online": fresh and not stuck, "stuck": stuck}
                    )
        return out

    def online(self, kind: str) -> bool:
        """Whether some runner serving ``kind`` was heard from recently."""
        return any(r["online"] and kind in r.get("kinds", ()) for r in self.runners())

    # -- jobs: the app's side ------------------------------------------------------

    def enqueue(
        self,
        kind: str,
        params: dict,
        *,
        inputs: dict[str, bytes] | None = None,
        meta: dict | None = None,
    ) -> dict:
        """Queue a job; returns its record (``record["id"]`` is its id)."""
        check_name(kind, "kind")
        inputs = dict(inputs or {})
        id = _new_id()
        for name, data in inputs.items():
            self.store[self._blob_key(id, "in", name)] = bytes(data)
        now = self.clock()
        job = {
            "id": id,
            "kind": kind,
            "params": params,
            "meta": meta or {},
            "inputs": sorted(inputs),
            "outputs": [],
            "status": "queued",
            "attempts": 0,
            "claimed_by": "",
            "last_claimed_by": "",
            "claimed_ts": 0,
            "created_ts": now,
            "queued_ts": now,
            "updated_ts": now,
            "error": "",
            "result": None,
            "progress": None,
        }
        with self._locked():
            return self._save(job)

    def _take_back(self, job: dict, why: str, now: float, *, cause: str) -> None:
        """Requeue a claimed job, or fail it once it has been tried ``max_attempts`` times.

        ``cause`` (``"silent"``, ``"too_long"`` or ``"dropped"``) is kept as
        ``taken_back_for``: a runner reads it to tell a job it may finish (it only went
        silent, perhaps because the server itself was away) from one it must stop.
        """
        job["taken_back_for"] = cause
        if job["attempts"] >= self.max_attempts:
            job.update(
                status="error",
                claimed_by="",
                error=f"the runner {why} {job['attempts']} times; giving up",
            )
        else:
            job.update(
                status="queued",
                claimed_by="",
                claimed_ts=0,
                queued_ts=now,
                error=f"the runner {why}; queued again",
            )
        job["updated_ts"] = now
        self._save(job)

    def _settle(self, job: dict, now: float) -> bool:
        """Take back a claimed job whose runner went silent or ran too long, or fail one
        nobody claimed in time; True if changed."""
        if job["status"] == "queued":
            if now - job.get("queued_ts", job["created_ts"]) <= self.max_wait:
                return False
            hours = self.max_wait / 3600
            job.update(
                status="error",
                error=f"no runner took it within {hours:g} hours",
                updated_ts=now,
            )
            self._save(job)
            return True
        if job["status"] != "claimed":
            return False
        silent = not self._alive(job["claimed_by"], now)
        too_long = now - job.get("claimed_ts", now) > self.max_run
        if not (silent or too_long):
            return False
        self._take_back(
            job,
            "went silent"
            if silent
            else f"ran longer than {int(self.max_run // 60)} minutes",
            now,
            cause="silent" if silent else "too_long",
        )
        return True

    def state(self, id: str) -> dict:
        """The job's record, settled now (raises :class:`JobGone`)."""
        with self._locked():
            job = self._job(id)
            self._settle(job, self.clock())
            return job

    def list(self, *, kind: str | None = None, open_only: bool = False) -> list[dict]:
        """Records, oldest first, settled now; optionally of one ``kind``, only open ones."""
        with self._locked():
            now = self.clock()
            jobs = [j for j in self._jobs() if kind is None or j["kind"] == kind]
            for job in jobs:
                self._settle(job, now)
            if open_only:
                jobs = [j for j in jobs if j["status"] in OPEN]
            return sorted(jobs, key=lambda j: j["created_ts"])

    def cancel(self, id: str) -> dict:
        """Cancel a queued or claimed job (a settled job is left as it is). A runner
        holding it can see this (:meth:`view`) and its late reports are refused."""
        with self._locked():
            job = self._job(id)
            if job["status"] in OPEN:
                job.update(
                    status="cancelled",
                    claimed_by="",
                    error="cancelled",
                    updated_ts=self.clock(),
                )
                self._save(job)
            return job

    def release(self, id: str) -> None:
        """Forget the job and its blobs (the app has what it needs, or gave up)."""
        with self._locked():
            job = self._get(f"{JOB_PREFIX}{id}")
            if job is None:
                return
            prefix = f"{JOB_PREFIX}{id}."
            for key in [k for k in self.store if k.startswith(prefix)]:
                with contextlib.suppress(KeyError):
                    del self.store[key]

    # -- jobs: the runner's side -----------------------------------------------------

    def claim(
        self,
        runner: str,
        kinds: Iterable[str] | None = None,
        *,
        platforms: Iterable[str] | None = None,
    ) -> dict | None:
        """Hand the oldest queued job of ``kinds`` to ``runner`` (None when there is none).

        A runner does one job at a time, so a job it still holds when it asks for another
        was dropped (the process crashed and was restarted under the same name, its
        heartbeat never stopping): that job is taken back first.
        """
        kinds = set(kinds if kinds is not None else (platforms or ()))
        with self._locked():
            now = self.clock()
            jobs = [j for j in self._jobs() if j["status"] in OPEN]
            for job in jobs:
                if job["status"] == "claimed" and job["claimed_by"] == runner:
                    self._take_back(
                        job, "dropped it (restarted mid-job)", now, cause="dropped"
                    )
                else:
                    self._settle(job, now)
            queued = sorted(
                (j for j in jobs if j["status"] == "queued" and j["kind"] in kinds),
                key=lambda j: j["created_ts"],
            )
            if not queued:
                return None
            job = queued[0]
            job.update(
                status="claimed",
                claimed_by=runner,
                last_claimed_by=runner,
                claimed_ts=now,
                updated_ts=now,
                taken_back_for="",
            )
            job["attempts"] += 1
            job["progress"] = None
            self._save(job)
            return job

    def _mine(self, id: str, runner: str) -> dict:
        job = self._job(id)
        if job["status"] != "claimed" or job["claimed_by"] != runner:
            raise NotYours(f"job {id} is {job['status']}, not claimed by {runner}")
        return job

    @staticmethod
    def _lately_mine(job: dict, runner: str) -> bool:
        """Whether ``runner`` claimed ``job`` last and nobody holds it now (it was taken
        back from ``runner``, or given up on). A cancelled job is nobody's."""
        last = job.get("last_claimed_by") or job.get("claimed_by")
        return (
            job["status"] in ("queued", "error")
            and not job["claimed_by"]
            and last == runner
        )

    def _reportable(self, id: str, runner: str) -> dict:
        job = self._job(id)
        return job if self._lately_mine(job, runner) else self._mine(id, runner)

    def view(self, id: str, runner: str) -> dict:
        """The record, for the runner that holds (or held) the job: a runner uses it to
        see that the job was cancelled or taken back. Others get :class:`NotYours`."""
        job = self.state(id)
        last = job.get("last_claimed_by") or job.get("claimed_by")
        if runner not in (job["claimed_by"], last):
            raise NotYours(f"job {id} was never claimed by {runner}")
        return job

    def inputs(self, id: str) -> list[str]:
        """Names of the job's input blobs."""
        return list(self._job(id)["inputs"])

    def input(self, id: str, name: str, runner: str) -> bytes:
        """An input blob of a job this runner holds."""
        job = self._mine(id, runner)
        if name not in job["inputs"]:
            raise JobGone(f"{id} has no input {name!r}")
        return self.store[self._blob_key(id, "in", name)]

    def progress(
        self, id: str, runner: str, text: str, fraction: float | None = None
    ) -> dict:
        """Post what the runner is doing now (a short text, an optional 0..1 fraction)."""
        with self._locked():
            job = self._mine(id, runner)
            now = self.clock()
            job.update(
                progress={"text": text, "fraction": fraction, "ts": now}, updated_ts=now
            )
            return self._save(job)

    def put_output(self, id: str, runner: str, name: str, data: bytes) -> dict:
        """Store a named output blob (also accepted from a runner whose claim was taken
        back, while nobody else holds the job). Posting a name again replaces it."""
        with self._locked():
            job = self._reportable(id, runner)
            self.store[self._blob_key(id, "out", name)] = bytes(data)
            if name not in job["outputs"]:
                job["outputs"] = sorted({*job["outputs"], name})
                job["updated_ts"] = self.clock()
                self._save(job)
            return job

    def outputs(self, id: str) -> list[str]:
        """Names of the job's output blobs."""
        return list(self._job(id)["outputs"])

    def output(self, id: str, name: str) -> bytes:
        """An output blob."""
        job = self._job(id)
        if name not in job["outputs"]:
            raise JobGone(f"{id} has no output {name!r}")
        return self.store[self._blob_key(id, "out", name)]

    def complete(self, id: str, runner: str, *, result: dict | None = None) -> dict:
        """Mark a held job done, with its JSON ``result``.

        A report from a runner whose job was taken back (it went silent, say a laptop
        asleep mid-job, then woke and finished) or given up on is still taken while nobody
        else holds the job. A second report from the runner that delivered one is a no-op
        (an upload retried because its answer was lost).
        """
        with self._locked():
            job = self._job(id)
            last = job.get("last_claimed_by") or job.get("claimed_by")
            if job["status"] == "done" and last == runner:
                return job
            job = self._reportable(id, runner)
            job.update(
                status="done",
                claimed_by="",
                result=result or {},
                error="",
                updated_ts=self.clock(),
            )
            return self._save(job)

    def fail(self, id: str, runner: str, error: str) -> dict:
        """Mark a held job failed (final, not retried). Also taken from the runner that
        held it last while nobody else does, so a job taken back meanwhile is not handed
        out again to fail the same way."""
        with self._locked():
            job = self._reportable(id, runner)
            job.update(
                status="error",
                claimed_by="",
                error=error or "the runner failed",
                updated_ts=self.clock(),
            )
            return self._save(job)
