"""Per-problem research notebook for harness v2.

Layout under ``<board_dir>/notebooks/<slug>/``::

    .lock                        per-slug lock file (pid + token, stale takeover)
    requests.json                request_id -> stored result, for idempotent replay
    records/<record_id>.json     overview/route/conjecture/experience/lead/feedback/report
    facts/<fact_id>.json         content-addressed facts, verified or revoked
    knowledge/proofs/<fact_id>.md

Records carry a display id (``C-0007``) and a revision; an update must name the
revision it expects, and a replayed request id returns the result of the first
call. Facts are content-addressed: the id is the first 16 hex of sha256 over
the problem id, the sorted predecessor ids, the sorted glossary and the
whitespace-collapsed statement and proof, so formatting and predecessor order
never change it. A fact enters the store only through publish, which
revalidates the whole predecessor closure under the per-slug lock. Revoking a
fact revokes every descendant and reopens the conjectures that referenced
them; superseding keeps the old fact verified and links the replacement to it.

The store lives under the board directory, never inside a task worktree.
Nothing is written to a math repository unless :meth:`Notebook.export` is
called explicitly. Stdlib only; no LLM calls.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import secrets
import socket
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import state, windows

DEFAULT_BOARD_DIR = Path("C:/Users/Administrator/.local/share/opencode/board")

# record type -> display-id prefix
RECORD_TYPES: dict[str, str] = {
    "overview": "O",
    "route": "R",
    "conjecture": "C",
    "experience": "E",
    "lead": "L",
    "feedback": "V",
    "report": "P",
}

_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_RECORD_ID_RE = re.compile(r"^([ORCELVP])-(\d{4,})$")
_FACT_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_HOSTNAME = socket.gethostname()


# -- errors ------------------------------------------------------------------


class NotebookError(Exception):
    """Base class for notebook failures."""


class RevisionConflict(NotebookError):
    """An update named an old revision of a record."""

    def __init__(self, record_id: str, expected: int, actual: int):
        self.record_id = record_id
        self.expected = expected
        self.actual = actual
        super().__init__(f"{record_id}: expected revision {expected}, found {actual}")


class FactNotFound(NotebookError):
    pass


class VerificationFailed(NotebookError):
    """A fact's predecessor closure is missing, revoked, or cyclic."""

    def __init__(self, fact_id: str, errors: Iterable[str]):
        self.fact_id = fact_id
        self.errors = list(errors)
        super().__init__(f"fact {fact_id} failed verification: {'; '.join(self.errors)}")


# -- ids and content ---------------------------------------------------------


def _check_slug(slug: str) -> str:
    if not isinstance(slug, str) or not _SLUG_RE.match(slug) or ".." in slug:
        raise ValueError(f"invalid notebook slug {slug!r}")
    return slug


def _check_record_id(record_id: str, record_type: str | None = None) -> str:
    match = _RECORD_ID_RE.match(record_id or "")
    if not match:
        raise ValueError(f"invalid record id {record_id!r}; expected e.g. C-0001")
    if record_type is not None and match.group(1) != RECORD_TYPES[record_type]:
        raise ValueError(f"record id {record_id} does not match type {record_type}")
    return record_id


def _check_fact_id(fact_id: str) -> str:
    if not isinstance(fact_id, str) or not _FACT_ID_RE.match(fact_id):
        raise ValueError(f"invalid fact id {fact_id!r}")
    return fact_id


def collapse(text: Any) -> str:
    """Collapse every whitespace run to one space and strip the ends."""
    return " ".join(str(text).split())


def _normalize_predecessors(ids: Iterable[str] | None) -> list[str]:
    return sorted({str(item) for item in (ids or ()) if str(item)})


def _normalize_glossary(
    glossary: Mapping[str, str] | Iterable[str] | None,
) -> dict[str, str]:
    if not glossary:
        return {}
    if isinstance(glossary, Mapping):
        return dict(sorted({str(k): str(v) for k, v in glossary.items()}.items()))
    return dict(sorted({str(term): "" for term in glossary}.items()))


def fact_content_id(
    problem_id: str,
    statement: str,
    proof: str,
    predecessors: Iterable[str] | None = (),
    glossary: Mapping[str, str] | Iterable[str] | None = None,
) -> str:
    """First 16 hex of sha256 over the canonical fact content.

    The canonical form is a JSON list of: problem id, sorted unique
    predecessor ids, sorted glossary pairs, collapsed statement, collapsed
    proof. Duplicate predecessors and formatting therefore do not matter.
    """
    payload = json.dumps(
        [
            str(problem_id or ""),
            _normalize_predecessors(predecessors),
            sorted([key, value] for key, value in _normalize_glossary(glossary).items()),
            collapse(statement),
            collapse(proof),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# -- filesystem helpers ------------------------------------------------------


def _atomic_write_text(path: Path, text: str) -> None:
    """Write text through a same-directory temp file plus os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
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


def _pid_alive(pid: Any) -> bool:
    try:
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if windows.IS_WINDOWS:
        return windows.is_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# -- per-slug lock -----------------------------------------------------------


class SlugLock:
    """Exclusive lock file for one notebook slug, with stale-holder takeover.

    The file holds ``{pid, host, created, token}``. A lock is stale when it is
    older than ``stale_age`` or when it was taken on this host by a dead pid.
    A stale lock is renamed aside before deletion, so exactly one waiter can
    break it; the winner then retries the exclusive create.
    """

    def __init__(
        self,
        path: str | os.PathLike,
        timeout: float = 10.0,
        poll: float = 0.05,
        stale_after: float = 300.0,
    ):
        self.path = Path(path)
        self.timeout = timeout
        self.poll = poll
        self.stale_after = stale_after
        self._token: str | None = None

    def acquire(self) -> "SlugLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout
        token = secrets.token_hex(8)
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                if self._break_stale():
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"could not lock {self.path} within {self.timeout}s")
                time.sleep(self.poll)
            else:
                try:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                        json.dump(
                            {
                                "pid": os.getpid(),
                                "host": _HOSTNAME,
                                "created": time.time(),
                                "token": token,
                            },
                            fh,
                        )
                        fh.flush()
                        os.fsync(fh.fileno())
                except BaseException:
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    raise
                self._token = token
                return self

    def _is_stale(self, info: dict) -> bool:
        try:
            created = float(info.get("created") or 0)
        except (TypeError, ValueError):
            created = 0.0
        if created and time.time() - created > self.stale_after:
            return True
        if info.get("host") == _HOSTNAME and not _pid_alive(info.get("pid")):
            return True
        return False

    def _break_stale(self) -> bool:
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = None
        if info is None:
            # a holder may have created the file but not written it yet
            try:
                age = time.time() - self.path.stat().st_mtime
            except OSError:
                return False
            if age < min(self.stale_after, 5.0):
                return False
        elif not self._is_stale(info):
            return False
        tomb = self.path.with_name(
            f"{self.path.name}.stale.{os.getpid()}.{secrets.token_hex(4)}"
        )
        try:
            os.replace(self.path, tomb)
        except OSError:
            return False  # another waiter broke it first
        try:
            tomb.unlink()
        except OSError:
            pass
        return True

    def release(self) -> None:
        token, self._token = self._token, None
        if token is None:
            return
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if info.get("token") != token:
            return  # the lock was taken over; it is not ours any more
        for attempt in range(100):
            try:
                self.path.unlink()
                return
            except FileNotFoundError:
                return
            except PermissionError:
                # a waiter reading the lock file on Windows blocks the delete
                if attempt == 99:
                    return
                time.sleep(0.01)
            except OSError:
                return

    def __enter__(self) -> "SlugLock":
        return self.acquire()

    def __exit__(self, *exc) -> bool:
        self.release()
        return False


# -- notebook ----------------------------------------------------------------


class Notebook:
    """One slug's research notebook under ``<board_dir>/notebooks/<slug>``.

    All mutations run under :class:`SlugLock`; reads rely on the atomic
    replace of whole files. ``request_id`` is optional but, when given, is
    unique per slug and a replay returns the stored result unchanged.
    """

    def __init__(
        self,
        slug: str,
        board_dir: str | os.PathLike | None = None,
        *,
        lock_timeout: float = 10.0,
        lock_poll: float = 0.05,
        stale_after: float = 300.0,
    ):
        self.slug = _check_slug(slug)
        self.board_dir = Path(board_dir) if board_dir is not None else DEFAULT_BOARD_DIR
        self.root = self.board_dir / "notebooks" / self.slug
        self.records_dir = self.root / "records"
        self.facts_dir = self.root / "facts"
        self.knowledge_dir = self.root / "knowledge"
        self.proofs_dir = self.knowledge_dir / "proofs"
        self.lock_path = self.root / ".lock"
        self.requests_path = self.root / "requests.json"
        self.lock_timeout = lock_timeout
        self.lock_poll = lock_poll
        self.stale_after = stale_after

    # -- paths and locking --

    def _ensure(self) -> None:
        self.records_dir.mkdir(parents=True, exist_ok=True)
        self.facts_dir.mkdir(parents=True, exist_ok=True)
        self.proofs_dir.mkdir(parents=True, exist_ok=True)

    def _lock(self) -> SlugLock:
        return SlugLock(
            self.lock_path,
            timeout=self.lock_timeout,
            poll=self.lock_poll,
            stale_after=self.stale_after,
        )

    def record_path(self, record_id: str) -> Path:
        return self.records_dir / f"{_check_record_id(record_id)}.json"

    def fact_path(self, fact_id: str) -> Path:
        return self.facts_dir / f"{_check_fact_id(fact_id)}.json"

    def proof_path(self, fact_id: str) -> Path:
        return self.proofs_dir / f"{_check_fact_id(fact_id)}.md"

    # -- request ledger --

    def _load_requests(self) -> dict[str, dict]:
        return state.read_json(self.requests_path, {}) or {}

    @staticmethod
    def _replay(requests: dict[str, dict], request_id: str | None) -> dict | None:
        if request_id and request_id in requests:
            return copy.deepcopy(requests[request_id].get("result"))
        return None

    def _remember(
        self, requests: dict[str, dict], request_id: str | None, kind: str, result: dict
    ) -> None:
        if not request_id:
            return
        requests[request_id] = {
            "kind": kind,
            "at": state.utcnow(),
            "result": copy.deepcopy(result),
        }
        state.atomic_write_json(self.requests_path, requests)

    # -- records --

    def _next_record_id(self, record_type: str) -> str:
        prefix = RECORD_TYPES[record_type]
        highest = 0
        if self.records_dir.is_dir():
            for path in self.records_dir.glob(f"{prefix}-*.json"):
                match = _RECORD_ID_RE.match(path.stem)
                if match and match.group(1) == prefix:
                    highest = max(highest, int(match.group(2)))
        return f"{prefix}-{highest + 1:04d}"

    def _read_record(self, record_id: str) -> dict | None:
        return state.read_json(self.record_path(record_id))

    def get_record(self, record_id: str) -> dict | None:
        """Return one record with its body, revision and history, or None."""
        return self._read_record(record_id)

    def list_records(self, record_type: str | None = None) -> list[dict]:
        """All records, optionally only one type, in id order."""
        if not self.records_dir.is_dir():
            return []
        records = []
        for path in sorted(self.records_dir.glob("*.json")):
            record = state.read_json(path)
            if record and (record_type is None or record.get("type") == record_type):
                records.append(record)
        return records

    def save_record(
        self,
        record_type: str,
        body: Mapping[str, Any] | None = None,
        *,
        record_id: str | None = None,
        expected_revision: int | None = None,
        request_id: str | None = None,
    ) -> dict:
        """Create or update one record.

        A new record needs ``expected_revision`` 0 or None; an update needs
        the current revision, otherwise :class:`RevisionConflict` is raised.
        A replayed request id returns the earlier result and writes nothing.
        """
        if record_type not in RECORD_TYPES:
            raise ValueError(
                f"unknown record type {record_type!r}; one of {sorted(RECORD_TYPES)}"
            )
        if body is not None and not isinstance(body, Mapping):
            raise ValueError("record body must be a mapping")
        with self._lock():
            self._ensure()
            requests = self._load_requests()
            replayed = self._replay(requests, request_id)
            if replayed is not None:
                return replayed
            now = state.utcnow()
            if record_id is None:
                record_id = self._next_record_id(record_type)
                current = None
            else:
                _check_record_id(record_id, record_type)
                current = self._read_record(record_id)
            if current is None:
                if expected_revision not in (None, 0):
                    raise RevisionConflict(record_id, expected_revision, 0)
                record = {
                    "id": record_id,
                    "type": record_type,
                    "slug": self.slug,
                    "revision": 1,
                    "request_id": request_id,
                    "created_at": now,
                    "updated_at": now,
                    "revoked": False,
                    "history": [
                        {
                            "revision": 1,
                            "action": "create",
                            "request_id": request_id,
                            "at": now,
                        }
                    ],
                    "body": dict(body or {}),
                }
            else:
                if expected_revision is None:
                    raise ValueError("expected_revision is required to update a record")
                if expected_revision != current.get("revision"):
                    raise RevisionConflict(
                        record_id, expected_revision, int(current.get("revision") or 0)
                    )
                record = dict(current)
                record["revision"] = int(current.get("revision") or 1) + 1
                record["updated_at"] = now
                record["request_id"] = request_id
                record["body"] = dict(
                    body if body is not None else current.get("body") or {}
                )
                record["history"] = list(current.get("history") or []) + [
                    {
                        "revision": record["revision"],
                        "action": "update",
                        "request_id": request_id,
                        "at": now,
                    }
                ]
            state.atomic_write_json(self.record_path(record_id), record)
            self._remember(requests, request_id, "record", record)
            return copy.deepcopy(record)

    # -- facts --

    def _read_fact(self, fact_id: str) -> dict | None:
        return state.read_json(self.fact_path(fact_id))

    def get_fact(self, fact_id: str) -> dict | None:
        """Return one fact, verified or revoked, or None."""
        return self._read_fact(fact_id)

    def list_facts(self, status: str | None = None) -> list[dict]:
        """All facts, optionally filtered by status, in content-id order."""
        if not self.facts_dir.is_dir():
            return []
        facts = []
        for path in sorted(self.facts_dir.glob("*.json")):
            fact = state.read_json(path)
            if fact and (status is None or fact.get("status") == status):
                facts.append(fact)
        return facts

    def _walk_closure(self, predecessors: Iterable[str]) -> tuple[list[str], set[str]]:
        """Validate a predecessor closure; return (errors, reachable ids)."""
        errors: list[str] = []
        seen: set[str] = set()

        def visit(fact_id: str, stack: tuple[str, ...]) -> None:
            if fact_id in stack:
                errors.append("cycle: " + " -> ".join(stack + (fact_id,)))
                return
            if fact_id in seen:
                return
            fact = self._read_fact(fact_id)
            if fact is None:
                errors.append(f"missing predecessor {fact_id}")
                return
            if fact.get("status") != "verified":
                errors.append(f"predecessor {fact_id} is {fact.get('status')}")
                return
            seen.add(fact_id)
            for parent in fact.get("predecessors") or ():
                visit(str(parent), stack + (fact_id,))

        for predecessor in predecessors:
            visit(str(predecessor), ())
        return errors, seen

    def _publish_locked(
        self,
        statement: str,
        proof: str,
        *,
        problem_id: str | None,
        predecessors: Iterable[str] | None,
        glossary: Mapping[str, str] | Iterable[str] | None,
        source_conjecture: str | None,
        request_id: str | None,
    ) -> dict:
        problem_id = str(problem_id or self.slug)
        statement = str(statement)
        proof = str(proof or "")
        preds = _normalize_predecessors(predecessors)
        terms = _normalize_glossary(glossary)
        fact_id = fact_content_id(problem_id, statement, proof, preds, terms)
        existing = self._read_fact(fact_id)
        if existing is not None:
            if existing.get("status") != "verified":
                raise NotebookError(
                    f"fact {fact_id} exists and is {existing.get('status')}; "
                    "supersede it with a new proof instead"
                )
            return copy.deepcopy(existing)
        if not collapse(statement):
            raise NotebookError("statement must not be empty")
        errors, _closure = self._walk_closure(preds)
        if errors:
            raise VerificationFailed(fact_id, errors)
        now = state.utcnow()
        fact = {
            "id": fact_id,
            "slug": self.slug,
            "problem_id": problem_id,
            "statement": statement,
            "proof": proof,
            "predecessors": preds,
            "glossary": terms,
            "status": "verified",
            "revision": 1,
            "proof_path": f"knowledge/proofs/{fact_id}.md",
            "source_conjecture": source_conjecture,
            "superseded_by": None,
            "supersedes": None,
            "created_at": now,
            "updated_at": now,
            "history": [
                {
                    "revision": 1,
                    "action": "publish",
                    "request_id": request_id,
                    "at": now,
                }
            ],
        }
        _atomic_write_text(self.proof_path(fact_id), proof)
        state.atomic_write_json(self.fact_path(fact_id), fact)
        return copy.deepcopy(fact)

    def publish_fact(
        self,
        statement: str,
        proof: str = "",
        *,
        problem_id: str | None = None,
        predecessors: Iterable[str] | None = (),
        glossary: Mapping[str, str] | Iterable[str] | None = None,
        source_conjecture: str | None = None,
        request_id: str | None = None,
    ) -> dict:
        """Validate the predecessor closure under the lock, then store the fact.

        Identical content always yields the same fact id and is returned as-is
        when it is already verified. A revoked fact with the same content is
        never silently revived.
        """
        with self._lock():
            self._ensure()
            requests = self._load_requests()
            replayed = self._replay(requests, request_id)
            if replayed is not None:
                return replayed
            fact = self._publish_locked(
                statement,
                proof,
                problem_id=problem_id,
                predecessors=predecessors,
                glossary=glossary,
                source_conjecture=source_conjecture,
                request_id=request_id,
            )
            self._remember(requests, request_id, "fact", fact)
            return fact

    def verify_fact(self, fact_id: str) -> dict:
        """Check status and the whole predecessor closure; never raises for a bad fact.

        Returns ``{ok, fact_id, errors, closure}`` where closure includes the
        fact itself and every reachable predecessor.
        """
        fact_id = _check_fact_id(fact_id)
        with self._lock():
            fact = self._read_fact(fact_id)
            if fact is None:
                raise FactNotFound(fact_id)
            errors = []
            if fact.get("status") != "verified":
                errors.append(f"fact is {fact.get('status')}")
            closure_errors, closure = self._walk_closure(fact.get("predecessors") or ())
            errors.extend(closure_errors)
            return {
                "ok": not errors,
                "fact_id": fact_id,
                "errors": errors,
                "closure": sorted(closure | {fact_id}),
            }

    @staticmethod
    def _ancestor_ids(fact: dict, facts: dict[str, dict]) -> set[str]:
        seen: set[str] = set()
        stack = [str(item) for item in fact.get("predecessors") or ()]
        while stack:
            fact_id = stack.pop()
            if fact_id in seen:
                continue
            seen.add(fact_id)
            parent = facts.get(fact_id)
            if parent:
                stack.extend(str(item) for item in parent.get("predecessors") or ())
        return seen

    def _reopen_conjectures(self, revoked_ids: set[str], root_id: str) -> list[str]:
        reopened = []
        now = state.utcnow()
        for record in self.list_records("conjecture"):
            body = record.get("body") or {}
            refs = set()
            if body.get("fact_id"):
                refs.add(str(body["fact_id"]))
            for fact_id in body.get("fact_ids") or ():
                refs.add(str(fact_id))
            if not (refs & revoked_ids):
                continue
            if body.get("status") == "open":
                continue
            record = dict(record)
            record["body"] = dict(body, status="open", reopened_by=root_id)
            record["revision"] = int(record.get("revision") or 1) + 1
            record["updated_at"] = now
            record["history"] = list(record.get("history") or []) + [
                {
                    "revision": record["revision"],
                    "action": "reopen",
                    "fact_id": root_id,
                    "at": now,
                }
            ]
            state.atomic_write_json(self.record_path(record["id"]), record)
            reopened.append(record["id"])
        return sorted(reopened)

    def revoke_fact(
        self,
        fact_id: str,
        *,
        reason: str | None = None,
        request_id: str | None = None,
    ) -> dict:
        """Revoke a fact, every descendant, and reopen the affected conjectures.

        Returns ``{fact_id, revoked, reopened}`` with the ids actually changed
        by this call. Re-running it is harmless.
        """
        fact_id = _check_fact_id(fact_id)
        with self._lock():
            self._ensure()
            requests = self._load_requests()
            replayed = self._replay(requests, request_id)
            if replayed is not None:
                return replayed
            facts = {fact["id"]: fact for fact in self.list_facts()}
            if fact_id not in facts:
                raise FactNotFound(fact_id)
            targets = {fact_id}
            for other_id, fact in facts.items():
                if other_id != fact_id and fact_id in self._ancestor_ids(fact, facts):
                    targets.add(other_id)
            now = state.utcnow()
            revoked = []
            for target in sorted(targets):
                fact = facts[target]
                if fact.get("status") == "revoked":
                    continue
                fact = dict(fact)
                fact["status"] = "revoked"
                fact["revision"] = int(fact.get("revision") or 1) + 1
                fact["updated_at"] = now
                fact["revoked_reason"] = reason
                fact["history"] = list(fact.get("history") or []) + [
                    {
                        "revision": fact["revision"],
                        "action": "revoke",
                        "root": fact_id,
                        "reason": reason,
                        "request_id": request_id,
                        "at": now,
                    }
                ]
                state.atomic_write_json(self.fact_path(target), fact)
                revoked.append(target)
            reopened = self._reopen_conjectures(targets, root_id=fact_id)
            result = {
                "fact_id": fact_id,
                "revoked": sorted(revoked),
                "reopened": reopened,
            }
            self._remember(requests, request_id, "revoke", result)
            return result

    def supersede_fact(
        self,
        fact_id: str,
        proof: str,
        *,
        statement: str | None = None,
        glossary: Mapping[str, str] | Iterable[str] | None = None,
        request_id: str | None = None,
    ) -> dict:
        """Publish a replacement fact that builds on the old one.

        The old fact keeps status verified; it only gains ``superseded_by``.
        """
        fact_id = _check_fact_id(fact_id)
        with self._lock():
            self._ensure()
            requests = self._load_requests()
            replayed = self._replay(requests, request_id)
            if replayed is not None:
                return replayed
            old = self._read_fact(fact_id)
            if old is None:
                raise FactNotFound(fact_id)
            if old.get("superseded_by"):
                replacement = self._read_fact(old["superseded_by"])
                if replacement is not None:
                    return copy.deepcopy(replacement)
            if old.get("status") != "verified":
                raise NotebookError(
                    f"cannot supersede {fact_id}: it is {old.get('status')}"
                )
            predecessors = _normalize_predecessors(
                list(old.get("predecessors") or ()) + [fact_id]
            )
            new = self._publish_locked(
                old.get("statement") if statement is None else statement,
                proof,
                problem_id=old.get("problem_id"),
                predecessors=predecessors,
                glossary=old.get("glossary") if glossary is None else glossary,
                source_conjecture=old.get("source_conjecture"),
                request_id=None,
            )
            now = state.utcnow()
            old = dict(old)
            old["revision"] = int(old.get("revision") or 1) + 1
            old["updated_at"] = now
            old["superseded_by"] = new["id"]
            old["history"] = list(old.get("history") or []) + [
                {
                    "revision": old["revision"],
                    "action": "supersede",
                    "new_fact": new["id"],
                    "request_id": request_id,
                    "at": now,
                }
            ]
            state.atomic_write_json(self.fact_path(fact_id), old)
            self._remember(requests, request_id, "supersede", new)
            return copy.deepcopy(new)

    # -- export --

    def _render_notebook(self, records: list[dict], facts: list[dict]) -> str:
        lines = [
            f"# Notebook: {self.slug}",
            "",
            f"_Generated {state.utcnow()} from `{self.root}`._",
            "",
        ]
        for record_type in RECORD_TYPES:
            group = [record for record in records if record.get("type") == record_type]
            if not group:
                continue
            lines += [f"## {record_type.capitalize()}", ""]
            for record in group:
                lines += [
                    f"### {record['id']} (revision {record['revision']})",
                    "",
                    "```json",
                    json.dumps(
                        record.get("body") or {},
                        indent=2,
                        sort_keys=True,
                        ensure_ascii=False,
                    ),
                    "```",
                    "",
                ]
        if facts:
            lines += ["## Facts", ""]
        for fact in sorted(facts, key=lambda item: item["id"]):
            lines += [f"### {fact['id']} ({fact.get('status')})", ""]
            lines.append(f"- proof: `{fact.get('proof_path')}`")
            if fact.get("source_conjecture"):
                lines.append(f"- conjecture: {fact['source_conjecture']}")
            if fact.get("predecessors"):
                lines.append(f"- predecessors: {', '.join(fact['predecessors'])}")
            if fact.get("superseded_by"):
                lines.append(f"- superseded by: {fact['superseded_by']}")
            lines += [
                "",
                f"**Statement.** {fact.get('statement', '')}",
                "",
                "**Proof.**",
                "",
                "```",
                str(fact.get("proof") or ""),
                "```",
                "",
            ]
        return "\n".join(lines).rstrip() + "\n"

    def export(self, target_root: str | os.PathLike, *, copy_proofs: bool = True) -> dict:
        """Render ``results/<slug>/NOTEBOOK.md`` and copy proofs into the target.

        ``target_root`` is the repository root to write under; this only runs
        when called explicitly. Returns the written paths and proof count.
        """
        target = Path(target_root) / "results" / self.slug
        root = self.root.resolve()
        resolved = target.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            pass
        else:
            raise ValueError("export target must not be inside the notebook store")
        with self._lock():
            records = self.list_records()
            facts = self.list_facts()
            proofs = sorted(self.proofs_dir.glob("*.md")) if self.proofs_dir.is_dir() else []
            proof_texts = {path.name: path.read_text(encoding="utf-8") for path in proofs}
        target.mkdir(parents=True, exist_ok=True)
        notebook_path = target / "NOTEBOOK.md"
        _atomic_write_text(notebook_path, self._render_notebook(records, facts))
        knowledge_target = target / "knowledge"
        copied = 0
        if copy_proofs and proof_texts:
            proofs_target = knowledge_target / "proofs"
            proofs_target.mkdir(parents=True, exist_ok=True)
            for name, text in proof_texts.items():
                _atomic_write_text(proofs_target / name, text)
                copied += 1
        return {
            "notebook": str(notebook_path),
            "knowledge": str(knowledge_target),
            "proofs_copied": copied,
        }
