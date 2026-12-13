"""BoardPort: the sidecar's operator write path to the board via boardctl.

The board files belong to the Node plugin; the Python sidecar never parses
their private schema. It shells out to ``plugins/board/bin/boardctl.js`` (the
root-authorized operator CLI) and consumes only the JSON that CLI prints.

    post(to, type, body, task_id=None)   -> boardctl post
    read(since=None)                    -> boardctl read --json
    verdict(task_id, verdict, evidence)  -> boardctl verdict

``node`` and the boardctl path are configurable so tests can substitute a fake
executable. Standard library only.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Protocol


class BoardError(RuntimeError):
    """boardctl could not be run, failed, or printed something unparseable."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
        payload: Any = None,
    ):
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.payload = payload


class BoardPort(Protocol):
    """What the round loop needs from the board transport."""

    def post(self, to: str, type: str, body: str, task_id: str | None = None) -> dict[str, Any]: ...

    def read(self, since: str | None = None) -> dict[str, Any]: ...

    def verdict(self, task_id: str, verdict: str, evidence: str) -> dict[str, Any]: ...


def default_boardctl_path() -> Path:
    """The operator CLI shipped beside this package: <repo>/plugins/board/bin."""
    return Path(__file__).resolve().parent.parent / "plugins" / "board" / "bin" / "boardctl.js"


class BoardCtl:
    """BoardPort backed by the boardctl subprocess.

    ``board_dir`` points the CLI at a board store (a temporary one in tests);
    ``root`` selects the board root when a command does not name a task.
    """

    def __init__(
        self,
        boardctl: str | Path | None = None,
        node: str = "node",
        board_dir: str | Path | None = None,
        root: str | None = None,
        timeout: float = 60.0,
    ):
        self.boardctl = Path(boardctl) if boardctl is not None else default_boardctl_path()
        self.node = node
        self.board_dir = Path(board_dir) if board_dir is not None else None
        self.root = root
        self.timeout = timeout

    # -- transport ---------------------------------------------------------

    def _globals(self) -> list[str]:
        argv: list[str] = []
        if self.board_dir is not None:
            argv += ["--board-dir", str(self.board_dir)]
        if self.root:
            argv += ["--root", str(self.root)]
        return argv

    def _run(self, *args: str) -> dict[str, Any]:
        argv = [self.node, str(self.boardctl), *args, *self._globals()]
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
        except FileNotFoundError as exc:
            raise BoardError(f"boardctl executable not found: {argv[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BoardError(f"boardctl timed out after {self.timeout}s") from exc

        payload: Any = None
        if proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                raise BoardError(
                    "malformed boardctl output: not JSON",
                    returncode=proc.returncode,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                ) from exc
        if proc.returncode != 0:
            error = payload.get("error") if isinstance(payload, dict) else None
            raise BoardError(
                str(error) if error else f"boardctl exited {proc.returncode}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                payload=payload,
            )
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise BoardError(
                "malformed boardctl output: expected an ok JSON object",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                payload=payload,
            )
        return payload

    def _with_input(self, content: str, suffix: str, call) -> dict[str, Any]:
        # boardctl takes body/evidence as files; the port takes text.
        with tempfile.TemporaryDirectory(prefix="boardctl-") as tmp:
            path = Path(tmp) / f"input{suffix}"
            path.write_text(content, encoding="utf-8")
            return call(path)

    # -- BoardPort ---------------------------------------------------------

    def post(self, to: str, type: str, body: str, task_id: str | None = None) -> dict[str, Any]:
        def call(path: Path) -> dict[str, Any]:
            args = ["post", "--to", to, "--type", type, "--body-file", str(path)]
            if task_id:
                args += ["--task", task_id]
            return self._run(*args)

        return self._with_input(body, ".md", call)

    def read(self, since: str | None = None) -> dict[str, Any]:
        args = ["read", "--json"]
        if since:
            args += ["--since", str(since)]
        return self._run(*args)

    def verdict(self, task_id: str, verdict: str, evidence: str) -> dict[str, Any]:
        def call(path: Path) -> dict[str, Any]:
            return self._run(
                "verdict", "--task", task_id, "--decision", verdict, "--evidence", str(path)
            )

        return self._with_input(evidence, ".md", call)
