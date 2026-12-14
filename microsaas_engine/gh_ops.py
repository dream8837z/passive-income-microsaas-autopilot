"""Small GitHub REST helpers shared by the Kakao ops report (M-01, M-03) and autonomous_ops.

No credential file is read here (M-03 removed the local git credential parsing): the token is passed in
by the caller from the workflow env. Errors never carry request headers; callers report status codes.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

API = "https://api.github.com"

# M-03: re-run failed jobs only for build/deploy workflows whose re-run has no external side effect.
# Uploads, trading, Kakao and committing evolution jobs are never re-run automatically.
RERUN_ALLOW = frozenset({
    "daily-pseo-deploy.yml",
    "daily-toolforge-deploy.yml",
    "daily-microsaas-deploy.yml",
})
RERUN_CONCLUSIONS = frozenset({"failure", "timed_out"})  # cancelled is excluded on purpose


class GitHubClient:
    def __init__(self, token: str, timeout: int = 20) -> None:
        self.token = token
        self.timeout = timeout

    def request(self, method: str, url: str, body: Optional[dict] = None, accept: str = "application/vnd.github+json") -> Any:
        if not url.startswith("http"):
            url = API + url
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "wealthstack-ops-report"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read()
        if accept.endswith(".raw"):
            return raw
        return json.loads(raw.decode("utf-8") or "null")

    def get(self, path: str, accept: str = "application/vnd.github+json") -> Any:
        return self.request("GET", path, accept=accept)

    def post(self, path: str, body: Optional[dict] = None) -> Any:
        return self.request("POST", path, body if body is not None else {})

    def put(self, path: str, body: dict) -> Any:
        return self.request("PUT", path, body)

    def patch(self, path: str, body: dict) -> Any:
        return self.request("PATCH", path, body)


def error_code(exc: BaseException) -> str:
    """Status code or exception class only (never the message, which could echo request data)."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"http_{exc.code}"
    return exc.__class__.__name__


def latest_completed_run(gh: Any, repo: str, workflow: Optional[str] = None, exclude_run_id: str = "") -> Optional[dict]:
    path = f"/repos/{repo}/actions/workflows/{workflow}/runs" if workflow else f"/repos/{repo}/actions/runs"
    try:
        runs = (gh.get(f"{path}?status=completed&per_page=5") or {}).get("workflow_runs", [])
    except Exception:
        return None
    for run in runs:
        if str(run.get("id")) != str(exclude_run_id or ""):
            return run
    return None


def workflow_file(run: dict) -> str:
    return str(run.get("path") or "").rsplit("/", 1)[-1]


def rerun_failed_once(gh: Any, repo: str, run: dict) -> str:
    """POST rerun-failed-jobs at most once per run_id (run_attempt == 1), never for cancelled runs."""
    if run.get("status") != "completed" or run.get("conclusion") not in RERUN_CONCLUSIONS:
        return "not_failed"
    if workflow_file(run) not in RERUN_ALLOW:
        return "not_allowed"
    if int(run.get("run_attempt") or 1) > 1:
        return "already_rerun"
    try:
        gh.post(f"/repos/{repo}/actions/runs/{run['id']}/rerun-failed-jobs")
        return "rerun_requested"
    except Exception as exc:  # noqa: BLE001
        return f"rerun_failed:{error_code(exc)}"
