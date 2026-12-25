"""The write gate: nothing mutates without approval that came from outside the agent.

A dry run files the exact request as pending. A person reviews it with `tested-mcp approve ID`,
which issues a token. The token works once, expires, and only covers that exact request, so an
agent can neither invent one nor reuse one for something else. The gate assumes the agent can
only reach the MCP tools: one with a shell on this machine could run the approve command itself.
"""
import hashlib
import json
import os
import secrets
import time
from collections.abc import Callable
from pathlib import Path


class ApprovalError(Exception):
    pass


class ApprovalStore:
    def __init__(self, directory: Path, ttl_seconds: float = 600,
                 clock: Callable[[], float] = time.time) -> None:
        self._dir, self._ttl, self._clock = directory, ttl_seconds, clock

    def _write(self, kind: str, name: str, data: dict) -> None:
        folder = self._dir / kind
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder / f"{name}.json"
        path.touch(mode=0o600)
        path.write_text(json.dumps(data))

    def _pending(self, request_id: str) -> dict:
        path = self._dir / "pending" / f"{request_id}.json"
        if not request_id.isalnum() or not path.is_file():
            raise ApprovalError(f"No pending request {request_id!r}")
        return json.loads(path.read_text())

    def request(self, fingerprint: str, preview: dict) -> str:
        """File a request for review and return its id. The id is not a token."""
        request_id = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
        self._write("pending", request_id, {"fingerprint": fingerprint, "preview": preview})
        return request_id

    def pending(self, request_id: str) -> dict:
        return self._pending(request_id)["preview"]

    def approve(self, request_id: str) -> str:
        """Issue a token. Only call this once a person has agreed to the request."""
        fingerprint = self._pending(request_id)["fingerprint"]
        token = secrets.token_urlsafe(16)
        self._write("approved", self._token_name(token), {
            "fingerprint": fingerprint, "expires": self._clock() + self._ttl})
        return token

    @staticmethod
    def _token_name(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def consume(self, token: str, fingerprint: str) -> None:
        """Use up a token, or raise ApprovalError. A failed attempt uses it up too."""
        path = self._dir / "approved" / f"{self._token_name(token)}.json"
        claimed = path.with_suffix(f".{os.getpid()}-{secrets.token_hex(4)}")
        try:
            path.rename(claimed)  # Atomic, so two callers can't both use one token.
        except FileNotFoundError:
            raise ApprovalError("This token was already used or never issued") from None
        grant = json.loads(claimed.read_text())
        claimed.unlink()
        if self._clock() > grant["expires"]:
            raise ApprovalError("This token has expired")
        if grant["fingerprint"] != fingerprint:
            raise ApprovalError("This token was issued for a different request")
