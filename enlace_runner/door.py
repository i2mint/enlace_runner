"""The HTTP door a runner works through: token-checked endpoints over a :class:`RunnerQueue`.

An app that sits behind a sign-in cannot be reached by a machine, so the door is its own
small app. It authenticates every request itself, in a middleware, before any body is
read: ``Authorization: Bearer <token>``, compared in constant time with the value of an
environment variable (named by the caller, read per request). With no token configured
every request is refused (401, not 5xx: an unconfigured door is healthy, just closed);
without the right token every path answers 401, so none is advertised. Each app keeps its
own door, token variable and queue folder.

Routes (JSON unless noted; ``runner`` names the machine):

- ``POST /heartbeat`` ``{runner, kinds, busy?, info?}``
- ``POST /claim`` ``{runner, kinds}``: the next job record (200), or nothing to do (204)
- ``GET /jobs/{id}?runner=``: the record (a runner can see it was cancelled or taken back)
- ``GET /jobs/{id}/inputs/{name}?runner=``: an input blob (bytes)
- ``POST /jobs/{id}/progress`` ``{runner, text, fraction?}``
- ``POST /jobs/{id}/outputs/{name}?runner=``: an output blob, as the raw request body
- ``POST /jobs/{id}/complete`` ``{runner, result?}``
- ``POST /jobs/{id}/error`` ``{runner, error}``: the job failed (final)

Needs the ``door`` extra (fastapi, pydantic).

>>> from enlace_runner.door import mk_door_app
>>> callable(mk_door_app)
True
"""

from __future__ import annotations

import hmac
import os
from collections.abc import Callable

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from enlace_runner.queue import NAME_PATTERN, JobGone, NotYours, RunnerQueue

#: Largest output blob a runner may post.
DFLT_MAX_BODY_BYTES = 200 * 1024 * 1024


class Heartbeat(BaseModel):
    """A runner's ``POST /heartbeat`` body."""

    runner: str = Field(pattern=NAME_PATTERN)
    kinds: list[str] = Field(default_factory=list, max_length=16)
    busy: str = Field(default="", max_length=64)
    info: dict = Field(default_factory=dict)


class ClaimRequest(BaseModel):
    """A runner's ``POST /claim`` body."""

    runner: str = Field(pattern=NAME_PATTERN)
    kinds: list[str] = Field(default_factory=list, max_length=16)


class ProgressReport(BaseModel):
    """A runner's ``POST /jobs/{id}/progress`` body."""

    runner: str = Field(pattern=NAME_PATTERN)
    text: str = Field(default="", max_length=500)
    fraction: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class CompleteReport(BaseModel):
    """A runner's ``POST /jobs/{id}/complete`` body."""

    runner: str = Field(pattern=NAME_PATTERN)
    result: dict | None = None


class ErrorReport(BaseModel):
    """A runner's ``POST /jobs/{id}/error`` body."""

    runner: str = Field(pattern=NAME_PATTERN)
    error: str = Field(default="", max_length=4000)


def _guard(call):
    try:
        return call()
    except JobGone as error:
        raise HTTPException(404, f"no such job or blob: {error}") from None
    except NotYours as error:
        raise HTTPException(409, str(error)) from None


def mk_router(
    queue_factory: Callable[[], RunnerQueue],
    *,
    max_body_bytes: int = DFLT_MAX_BODY_BYTES,
) -> APIRouter:
    """The door's routes, without authentication (mount it under your own).

    ``queue_factory`` is called once, on the first request.
    """
    router = APIRouter()
    cache: dict = {}

    def queue() -> RunnerQueue:
        if "q" not in cache:
            cache["q"] = queue_factory()
        return cache["q"]

    @router.post("/heartbeat")
    def heartbeat(beat: Heartbeat) -> dict:
        queue().heartbeat(beat.runner, kinds=beat.kinds, busy=beat.busy, info=beat.info)
        return {"ok": True, "kinds": sorted(set(beat.kinds))}

    @router.post("/claim")
    def claim(req: ClaimRequest):
        job = queue().claim(req.runner, req.kinds)
        return Response(status_code=204) if job is None else job

    @router.get("/jobs/{id}")
    def view(id: str, runner: str = Query(pattern=NAME_PATTERN)):
        return _guard(lambda: queue().view(id, runner))

    @router.get("/jobs/{id}/inputs/{name}")
    def get_input(id: str, name: str, runner: str = Query(pattern=NAME_PATTERN)):
        data = _guard(lambda: queue().input(id, name, runner))
        return Response(data, media_type="application/octet-stream")

    @router.post("/jobs/{id}/progress")
    def progress(id: str, report: ProgressReport) -> dict:
        _guard(
            lambda: queue().progress(id, report.runner, report.text, report.fraction)
        )
        return {"ok": True}

    @router.post("/jobs/{id}/outputs/{name}")
    async def put_output(
        request: Request, id: str, name: str, runner: str = Query(pattern=NAME_PATTERN)
    ):
        too_large = HTTPException(
            413, f"larger than {max_body_bytes / (1024 * 1024):g} MB"
        )
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            raise HTTPException(400, "bad Content-Length") from None
        if declared > max_body_bytes:
            raise too_large
        data = bytearray()
        async for chunk in request.stream():  # a chunked body has no Content-Length
            data += chunk
            if len(data) > max_body_bytes:
                raise too_large
        try:
            _guard(lambda: queue().put_output(id, runner, name, bytes(data)))
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return {"ok": True}

    @router.post("/jobs/{id}/complete")
    def complete(id: str, report: CompleteReport) -> dict:
        _guard(lambda: queue().complete(id, report.runner, result=report.result))
        return {"ok": True}

    @router.post("/jobs/{id}/error")
    def error(id: str, report: ErrorReport) -> dict:
        _guard(lambda: queue().fail(id, report.runner, report.error))
        return {"ok": True}

    return router


def mk_door_app(
    queue_factory: Callable[[], RunnerQueue],
    *,
    token_env: str,
    max_body_bytes: int = DFLT_MAX_BODY_BYTES,
) -> FastAPI:
    """A FastAPI app of the door's routes behind the bearer token.

    Args:
        queue_factory: Returns the app's :class:`RunnerQueue` (called on first use).
        token_env: Name of the environment variable holding the shared secret, read per
            request so a rotated secret needs no code change.
        max_body_bytes: The largest output blob accepted.
    """
    # No /docs or /openapi.json: the door is public, and nothing about it needs advertising.
    app = FastAPI(
        title="enlace_runner door", docs_url=None, redoc_url=None, openapi_url=None
    )

    @app.middleware("http")
    async def authorized(request: Request, call_next):
        """Refuse a request without the token before its body is read (or a route is
        matched: an unknown path answers 401 too)."""
        expected = os.environ.get(token_env, "")
        if not expected:
            return JSONResponse(
                {"detail": "no runner token is configured on this server"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            given.strip().encode(), expected.encode()
        ):
            return JSONResponse(
                {"detail": "bad or missing runner token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)

    app.include_router(mk_router(queue_factory, max_body_bytes=max_body_bytes))
    return app
