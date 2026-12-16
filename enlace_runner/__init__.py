"""A job queue for work done on machines that have no open port.

Three parts, each usable alone:

- :mod:`enlace_runner.queue`: :class:`RunnerQueue`, file-locked JSON job records with named
  input and output blobs (standard library only).
- :mod:`enlace_runner.door`: token-checked FastAPI endpoints over a queue (extra ``door``).
- :mod:`enlace_runner.runner`: :class:`Runner`, which pulls jobs through the door and runs
  handlers (extra ``runner``).
"""

from enlace_runner.queue import JobGone, NotYours, RunnerQueue

__all__ = ["RunnerQueue", "JobGone", "NotYours"]
__version__ = "0.0.1"
