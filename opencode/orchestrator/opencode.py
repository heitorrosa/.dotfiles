"""Client for the external OpenCode HTTP API.

Endpoints used (the OpenCode server is external; this client only probes and
reconnects, it never owns the service):

    POST /session                     create_session(directory, title)
    GET  /session/{id}                get_session(id), wait(id, timeout)
    POST /session/{id}/message        prompt(id, text)
    GET  /session/{id}/message        session_log(id, after, follow)
    POST /session/{id}/abort          interrupt(id)

Retries use exponential backoff. GETs retry on transport errors and 5xx;
POSTs retry only on 5xx (a server-side rejection has no side effect) and carry
a stable Idempotency-Key across attempts, which is the strongest idempotency
the API allows.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class OpenCodeError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class OpenCodeClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        timeout: float = 10.0,
        retries: int = 3,
        backoff: float = 0.2,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.retries = max(0, retries)
        self.backoff = backoff

    # -- transport -----------------------------------------------------------

    def _request(self, method: str, path: str, body: dict | None = None, query: dict | None = None):
        url = self.base_url + path
        if query:
            clean = {k: v for k, v in query.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        idempotency_key = uuid.uuid4().hex if method == "POST" else None
        attempts = self.retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            headers = {"Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            if idempotency_key:
                headers["Idempotency-Key"] = idempotency_key
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                last_error = exc
                payload = _safe_json(exc)
                if exc.code >= 500 and attempt < attempts - 1:
                    self._sleep(attempt)
                    continue
                raise OpenCodeError(
                    f"{method} {path} failed with HTTP {exc.code}", exc.code, payload
                ) from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc
                # a lost POST response may mean the work was done: do not replay it
                if method == "GET" and attempt < attempts - 1:
                    self._sleep(attempt)
                    continue
                raise OpenCodeError(f"{method} {path} failed: {exc}") from exc
        raise OpenCodeError(f"{method} {path} failed after retries: {last_error}")

    def _sleep(self, attempt: int) -> None:
        time.sleep(self.backoff * (2 ** attempt))

    # -- API -----------------------------------------------------------------

    def create_session(self, directory: str, title: str) -> dict:
        return self._request("POST", "/session", {"directory": str(directory), "title": title})

    def get_session(self, session_id: str) -> dict:
        return self._request("GET", f"/session/{urllib.parse.quote(session_id)}")

    def prompt(self, session_id: str, text: str) -> dict:
        return self._request(
            "POST",
            f"/session/{urllib.parse.quote(session_id)}/message",
            {"parts": [{"type": "text", "text": text}]},
        )

    def wait(self, session_id: str, timeout: float = 60.0) -> dict:
        """Poll the session until it leaves busy/running, or raise TimeoutError."""
        deadline = time.monotonic() + timeout
        while True:
            session = self.get_session(session_id)
            if session.get("status") not in ("busy", "running"):
                return session
            if time.monotonic() >= deadline:
                raise TimeoutError(f"session {session_id} still busy after {timeout}s")
            time.sleep(0.2)

    def interrupt(self, session_id: str) -> dict:
        return self._request("POST", f"/session/{urllib.parse.quote(session_id)}/abort", {})

    def session_log(
        self, session_id: str, after: str | None = None, follow: bool = False
    ) -> dict | list:
        return self._request(
            "GET",
            f"/session/{urllib.parse.quote(session_id)}/message",
            query={"after": after, "follow": "true" if follow else None},
        )


def _safe_json(exc: urllib.error.HTTPError):
    try:
        raw = exc.read()
        return json.loads(raw) if raw else None
    except (json.JSONDecodeError, OSError):
        return None
