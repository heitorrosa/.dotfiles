"""One research round: plan -> dispatch -> wait -> review -> gate -> verdict -> land -> retro.

The round is a small state machine driven only through two injected ports::

    BoardPort    post/read/verdict on the shared agent board
    SessionPort  create/prompt/wait/interrupt/log on OpenCode sessions

Waiting is semantic. A dispatch is refused while the notebook fingerprint is
unchanged; the fingerprint covers five groups (task, overview, routes, facts,
feedback) and strips volatile fields (timestamps, log/report ids), so a mere
log line never wakes the round. Consecutive wait failures are capped; a wait
timeout resets the counter because it is the normal "session still busy"
signal, not an error.

The round never calls an LLM itself and imports no board or OpenCode client:
everything goes through the ports. Stdlib only.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Mapping, Protocol

from . import verify

PHASES = ("plan", "dispatch", "wait", "review", "gate", "verdict", "land", "retro")

# the five notebook groups that decide whether a round wakes
FINGERPRINT_GROUPS = ("task", "overview", "routes", "facts", "feedback")

# fields that change on every write and must not wake a round by themselves
VOLATILE_KEYS = frozenset(
    {
        "at",
        "created",
        "created_at",
        "log_id",
        "log_ids",
        "mtime",
        "modified_at",
        "report_id",
        "report_ids",
        "request_id",
        "time",
        "timestamp",
        "ts",
        "updated_at",
    }
)

DEFAULT_POLL_INTERVAL = 3.0
DEFAULT_WAIT_TIMEOUT = 60.0
MAX_CONSECUTIVE_FAILURES = 5


# -- ports -------------------------------------------------------------------


class BoardPort(Protocol):
    """The shared agent board, as the round needs it."""

    def post(
        self, to: str, type: str, body: str, task_id: str | None = None
    ) -> Any: ...

    def read(self, since: Any = None) -> list[dict]: ...

    def verdict(self, task_id: str, verdict: str, evidence: str) -> Any: ...


class SessionPort(Protocol):
    """OpenCode sessions, as the round needs them."""

    def create(self, directory: str, title: str) -> str: ...

    def prompt(self, session_id: str, text: str) -> Any: ...

    def wait(self, session_id: str, timeout: float) -> dict: ...

    def interrupt(self, session_id: str) -> Any: ...

    def log(self, session_id: str, after: int = 0) -> list[dict]: ...


# -- errors ------------------------------------------------------------------


class RoundError(Exception):
    """Base class for round failures."""


class DispatchRefused(RoundError):
    """The notebook fingerprint did not change, so no worker was dispatched."""


class RoundBlocked(RoundError):
    """The round cannot continue; see the round state for the blocker."""


# -- semantic waiting --------------------------------------------------------


def _strip_volatile(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _strip_volatile(item)
            for key, item in value.items()
            if str(key) not in VOLATILE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_strip_volatile(item) for item in value]
    return value


def wake_fingerprint(snapshot: Mapping[str, Any]) -> str:
    """Stable hash of the five notebook groups with volatile fields removed.

    Keys outside the five groups are ignored, so log cursors or a poll counter
    in the snapshot cannot fake a wake.
    """
    groups = {name: _strip_volatile(snapshot.get(name)) for name in FINGERPRINT_GROUPS}
    payload = json.dumps(
        groups, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# -- round -------------------------------------------------------------------


class Round:
    """One research round over injected board and session ports.

    ``state`` is a plain dict so it can be journalled as JSON. Status values:
    ``running``, ``waiting``, ``retrying``, ``timeout``, ``blocked``, ``done``,
    ``rework``, ``landed``, ``complete``.
    """

    def __init__(
        self,
        round_id: str,
        board: BoardPort,
        sessions: SessionPort,
        *,
        task_id: str | None = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        max_failures: int = MAX_CONSECUTIVE_FAILURES,
        wait_timeout: float = DEFAULT_WAIT_TIMEOUT,
        gate_runner: Any = None,
        sleep: Any = None,
    ):
        self.round_id = round_id
        self.board = board
        self.sessions = sessions
        self.task_id = task_id
        self.poll_interval = max(0.0, float(poll_interval))
        self.max_failures = max(1, int(max_failures))
        self.wait_timeout = float(wait_timeout)
        self._gate_runner = gate_runner or verify.run_gate
        self._sleep = sleep or time.sleep
        self.objective: str | None = None
        self.state: dict[str, Any] = {
            "round_id": round_id,
            "task_id": task_id,
            "phase": "plan",
            "status": "running",
            "failures": 0,
            "fingerprint": None,
            "worker_session": None,
            "reviewer_session": None,
            "review": None,
            "gate": None,
            "verdict": None,
            "last_error": None,
            "failed_command": None,
        }

    # -- phases --

    def plan(self, objective: str) -> str:
        """Record the round objective and compose the worker prompt."""
        self.state["phase"] = "plan"
        self.objective = str(objective)
        return (
            f"Research round {self.round_id}: {self.objective}\n"
            "Work only from the notebook and the task brief; report back with "
            "the exact commands you ran and their output."
        )

    def dispatch(
        self,
        directory: str,
        title: str,
        prompt: str,
        snapshot: Mapping[str, Any],
    ) -> str:
        """Create and prompt a worker session, unless the notebook is unchanged.

        The first dispatch always goes through; every later one needs the
        fingerprint of the five notebook groups to differ from the last
        dispatched snapshot.
        """
        fingerprint = wake_fingerprint(snapshot)
        if self.state["fingerprint"] is not None and fingerprint == self.state["fingerprint"]:
            raise DispatchRefused(
                "notebook fingerprint unchanged since the last dispatch; refusing to wake a worker"
            )
        self.state["phase"] = "dispatch"
        session_id = self.sessions.create(str(directory), str(title))
        self.sessions.prompt(session_id, str(prompt))
        self.state["fingerprint"] = fingerprint
        self.state["worker_session"] = session_id
        self.board.post(
            "ALL",
            "INFO",
            f"[{self.round_id}] dispatched worker {session_id}: {title}",
            self.task_id,
        )
        return session_id

    def wait(self, session_id: str | None = None) -> dict:
        """Wait for a session to finish, retrying transient failures.

        A raised :class:`TimeoutError` is the normal "still busy" signal: it
        sets status ``timeout`` and resets the consecutive-failure counter. Any
        other exception increments it; reaching ``max_failures`` blocks the
        round with the failing command and the error in ``state``.
        """
        session_id = session_id or self.state.get("worker_session")
        if not session_id:
            raise RoundError("wait needs a session id")
        self.state["phase"] = "wait"
        while True:
            self.state["status"] = "waiting"
            try:
                result = self.sessions.wait(session_id, self.wait_timeout)
            except TimeoutError as exc:
                self.state["status"] = "timeout"
                self.state["failures"] = 0
                self.state["failed_command"] = f"session.wait({session_id})"
                self.state["last_error"] = f"{self.state['failed_command']}: {exc}"
                self._sleep(self.poll_interval)
                continue
            except Exception as exc:
                self.state["failures"] += 1
                self.state["status"] = "retrying"
                self.state["failed_command"] = f"session.wait({session_id})"
                self.state["last_error"] = f"{self.state['failed_command']}: {exc}"
                if self.state["failures"] >= self.max_failures:
                    self.state["status"] = "blocked"
                    raise RoundBlocked(self.state["last_error"]) from exc
                self._sleep(self.poll_interval)
                continue
            self.state["failures"] = 0
            self.state["status"] = "running"
            return result

    def review(
        self, reviewer_session: str, verdict: str, evidence: str = ""
    ) -> dict:
        """Record the reviewer's session, verdict and evidence."""
        self.state["phase"] = "review"
        review = {
            "reviewer_session": str(reviewer_session),
            "verdict": str(verdict),
            "evidence": str(evidence),
        }
        self.state["reviewer_session"] = review["reviewer_session"]
        self.state["review"] = review
        return review

    def gate(self, package: str) -> dict:
        """Run the package gate and keep its structured result in state."""
        self.state["phase"] = "gate"
        result = self._gate_runner(str(package))
        self.state["gate"] = result
        return result

    def verdict(self) -> dict:
        """Decide done or rework from the gate, the review and session identity.

        Done needs a green gate, an APPROVED review, and a reviewer session
        distinct from the worker session. The verdict is posted to the board
        when the round has a task id.
        """
        self.state["phase"] = "verdict"
        gate = self.state.get("gate") or {}
        review = self.state.get("review") or {}
        worker = self.state.get("worker_session")
        reviewer = review.get("reviewer_session") or self.state.get("reviewer_session")
        gate_green = bool(gate.get("green"))
        approved = review.get("verdict") == "APPROVED"
        distinct = bool(reviewer) and reviewer != worker
        done = verify.done_allowed(gate, review.get("verdict"), worker, reviewer)
        reasons: list[str] = []
        if not gate_green:
            failed = gate.get("failed")
            reasons.append(f"gate failed: {failed}" if failed else "gate is not green")
        if not approved:
            reasons.append(f"review is not APPROVED: {review.get('verdict')!r}")
        if not distinct:
            reasons.append("reviewer session is not distinct from the worker session")
        result = {
            "verdict": "done" if done else "rework",
            "gate_green": gate_green,
            "approved": approved,
            "distinct_reviewer": distinct,
            "reasons": reasons,
        }
        self.state["verdict"] = result
        self.state["status"] = result["verdict"]
        if self.task_id:
            self.board.verdict(
                self.task_id,
                result["verdict"],
                json.dumps(
                    {
                        "gate_green": gate_green,
                        "failed_command": gate.get("failed"),
                        "review": review.get("verdict"),
                        "reviewer_session": reviewer,
                        "worker_session": worker,
                        "reasons": reasons,
                    },
                    sort_keys=True,
                ),
            )
        return result

    def land(self) -> dict:
        """Mark the round landed; only a done verdict may land."""
        if (self.state.get("verdict") or {}).get("verdict") != "done":
            raise RoundBlocked("cannot land: the round verdict is not done")
        self.state["phase"] = "land"
        self.state["status"] = "landed"
        return self.state

    def retro(self, notes: str = "") -> dict:
        """Close the round with a short retro summary."""
        self.state["phase"] = "retro"
        summary = {
            "round_id": self.round_id,
            "verdict": (self.state.get("verdict") or {}).get("verdict"),
            "gate_green": bool((self.state.get("gate") or {}).get("green")),
            "failures": self.state["failures"],
            "notes": str(notes),
        }
        self.state["retro"] = summary
        self.state["status"] = "complete"
        return summary
