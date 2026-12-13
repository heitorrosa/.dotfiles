"""Durable state for the orchestrator sidecar.

Layout under the state directory (``state/orchestrator`` by default)::

    <board_hash>.lock           cross-process lock file
    <board_hash>.json           status snapshot, always replaced atomically
    <board_hash>.journal.jsonl  append-only event journal
    <board_hash>.control        control file ("stop")
    logs/                       daemon logs
    runs/<run_id>/              per-run artifacts

The board, the journal and the OpenCode session log are authoritative; the
status JSON is only a hint. Locking uses msvcrt byte-range locks on Windows
(no flock), with an fcntl fallback elsewhere.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import secrets
import tempfile
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from . import windows


def utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def board_hash(board_root: str | os.PathLike) -> str:
    """Stable short id for a board root, used for every state file name."""
    normalized = os.path.normcase(os.path.abspath(os.fspath(board_root)))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class StatePaths:
    state_dir: Path
    board_hash: str

    @classmethod
    def for_board(cls, state_dir: str | os.PathLike, board_root: str | os.PathLike) -> "StatePaths":
        return cls(Path(state_dir), board_hash(board_root))

    def _p(self, suffix: str) -> Path:
        return self.state_dir / f"{self.board_hash}{suffix}"

    @property
    def lock(self) -> Path:
        return self._p(".lock")

    @property
    def status(self) -> Path:
        return self._p(".json")

    @property
    def journal(self) -> Path:
        return self._p(".journal.jsonl")

    @property
    def control(self) -> Path:
        return self._p(".control")

    @property
    def logs(self) -> Path:
        return self.state_dir / "logs"

    @property
    def runs(self) -> Path:
        return self.state_dir / "runs"

    def ensure(self) -> "StatePaths":
        self.state_dir.mkdir(parents=True, exist_ok=True)
        return self


class FileLock:
    """Exclusive byte-range lock on a lock file, with a bounded wait."""

    def __init__(self, path: str | os.PathLike, timeout: float = 10.0, poll: float = 0.05):
        self.path = Path(path)
        self.timeout = timeout
        self.poll = poll
        self._fh = None

    def acquire(self) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"\0")
                fh.flush()
            deadline = time.monotonic() + self.timeout
            while True:
                fh.seek(0)
                try:
                    _lock_fh(fh)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"could not lock {self.path} within {self.timeout}s")
                    time.sleep(self.poll)
        except BaseException:
            fh.close()
            raise
        self._fh = fh
        return self

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            fh.seek(0)
            _unlock_fh(fh)
        finally:
            fh.close()

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, *exc) -> bool:
        self.release()
        return False


def _lock_fh(fh) -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_fh(fh) -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        # a reader may hold the old file open; MoveFileEx then fails until it closes
        for attempt in range(50):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.01)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: str | os.PathLike, data) -> None:
    _atomic_write(Path(path), json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_json(path: str | os.PathLike, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError):
        return default


# -- status ------------------------------------------------------------------


def write_status(paths: StatePaths, status: dict, locked: bool = True) -> None:
    ctx = FileLock(paths.lock) if locked else nullcontext()
    with ctx:
        atomic_write_json(paths.status, status)


def update_status(paths: StatePaths, mutate) -> dict:
    """Read-modify-write the status file under the state lock."""
    with FileLock(paths.lock):
        current = read_json(paths.status, {}) or {}
        updated = mutate(dict(current)) or current
        atomic_write_json(paths.status, updated)
        return updated


def read_status(paths: StatePaths) -> dict:
    return read_json(paths.status, {}) or {}


def recover_stale(paths: StatePaths, identity=windows.process_identity) -> dict:
    """Clear a pid that is dead or was reused; returns the recovered status."""
    status = read_status(paths)
    if not status:
        return {"state": "stopped", "pid": None}
    pid = status.get("pid")
    if not pid:
        return status
    ident = identity(int(pid))
    expected = status.get("creation_time")
    if ident is None or (expected is not None and ident[1] != expected):
        stale = dict(status, pid=None, state="stale", stale_pid=pid, recovered_at=utcnow())
        with FileLock(paths.lock):
            current = read_status(paths)
            # a reused pid can carry a newer daemon's status: only reclaim the
            # exact process instance we inspected outside the lock
            if current.get("pid") == pid and current.get("creation_time") == expected:
                atomic_write_json(paths.status, stale)
                _append_line(
                    paths.journal,
                    _journal_line({"event": "stale_pid_reclaimed", "pid": pid,
                                   "expected_creation_time": expected, "actual": ident}),
                )
        return stale
    return status


# -- journal -----------------------------------------------------------------


def _journal_line(entry: dict) -> str:
    record = {"ts": utcnow(), **entry}
    return json.dumps(record, sort_keys=True) + "\n"


def _append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def append_journal(paths: StatePaths, entry: dict, locked: bool = True) -> None:
    """Append one JSON line; the state lock serializes concurrent writers."""
    line = _journal_line(entry)
    if locked:
        with FileLock(paths.lock):
            _append_line(paths.journal, line)
    else:
        _append_line(paths.journal, line)


def read_journal(paths: StatePaths) -> list[dict]:
    entries = []
    try:
        with open(paths.journal, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # a torn tail line from a crash is not an entry
    except FileNotFoundError:
        pass
    return entries


# -- control file and runs ---------------------------------------------------


def write_control(paths: StatePaths, value: str = "stop") -> None:
    _atomic_write(paths.control, value + "\n")


def read_control(paths: StatePaths) -> str | None:
    try:
        return paths.control.read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None


def clear_control(paths: StatePaths) -> None:
    try:
        paths.control.unlink()
    except FileNotFoundError:
        pass


def new_run(paths: StatePaths, run_id: str | None = None) -> Path:
    run_id = run_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)
    run_dir = paths.runs / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir
