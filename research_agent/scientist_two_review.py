# coding: utf-8
"""Reviewer service adapters for ScientistTwo peer review."""
import json
import os
import urllib.request
from typing import Any, Dict, Optional


class ReviewerError(RuntimeError):
    pass


class HttpReviewer:
    """Explicit opt-in HTTP reviewer service; never sends API keys in URLs."""

    def __init__(self, url: str, *, allow_network: bool = False, timeout: int = 120,
                 token_env: str = "SCIENTIST_TWO_REVIEW_TOKEN", transport=None):
        if not url.startswith("https://") and not url.startswith("http://"):
            raise ReviewerError("reviewer URL must be http(s)")
        self.url = url
        self.allow_network = bool(allow_network)
        self.timeout = max(1, int(timeout))
        self.token_env = token_env
        self._transport = transport or urllib.request.urlopen

    def review(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.allow_network:
            raise ReviewerError("reviewer network access is not authorized")
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "research-agent-scientist-two/0.1"}
        token = os.environ.get(self.token_env)
        if token:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with self._transport(request, timeout=self.timeout) as response:
                raw = response.read()
        except Exception as exc:
            raise ReviewerError("reviewer request failed: %s" % type(exc).__name__)
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ReviewerError("reviewer returned invalid JSON")
        if not isinstance(result, dict) or not isinstance(result.get("score"), (int, float)):
            raise ReviewerError("reviewer response needs a numeric score")
        return result


class ReviewerRouter:
    def __init__(self, in_distribution=None, held_out=None):
        self.in_distribution = in_distribution
        self.held_out = held_out

    def for_style(self, style: str, held_out: bool = False):
        if held_out and self.held_out is not None:
            return self.held_out
        if not held_out and self.in_distribution is not None:
            return self.in_distribution
        return None
