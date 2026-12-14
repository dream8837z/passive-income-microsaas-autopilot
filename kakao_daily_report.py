#!/usr/bin/env python3
"""Single Kakao sender for all six repositories (plan 7.3, M-01 / M-02 / M-03).

Only this workflow owns `KAKAO_*` secrets. hub and ytshorts write step summaries, annotations and
`autopilot-alert` issues; this report reads them and sends one Kakao message per KST day.

Per monitored workflow it reads (GitHub REST):
  * workflow state (`active`, `disabled_inactivity`, `disabled_manually`)
  * the last *completed* run, excluding the current run; `cancelled` counts as unknown, never ok
  * check-run annotations titled `needs_reauth` / `safe_push_dropped`
  * dead-man: hours since that run vs. the expected schedule period
plus open `autopilot-alert` issues per repository and the last real YouTube upload (ytshorts history).
It also aggregates a rolling 7-day workflow failure rate over the monitored workflows
(completed runs via the Actions API; cancelled/neutral/skipped are excluded from the rate),
shown in the step summary every day and in the Kakao message on Mondays (KST).

M-02 token rotation happens in the same step: when Kakao returns a new refresh token it is written
back to the `KAKAO_REFRESH_TOKEN` repository secret with `GH_SECRETS_PAT` (sealed box, PyNaCl). The new
token stays in memory only. Failures print status codes only, never token or PAT values.

M-03: failed build/deploy runs are re-run once per run_id (`rerun-failed-jobs`), cancelled runs never.

Env: KAKAO_REST_API_KEY, KAKAO_CLIENT_SECRET, KAKAO_REFRESH_TOKEN, GH_SECRETS_PAT, GH_READ_TOKEN
(cross-repo read + rerun), GITHUB_TOKEN (own issues), GITHUB_REPOSITORY, GITHUB_RUN_ID,
GITHUB_STEP_SUMMARY, DRY_RUN.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))

from microsaas_engine.gh_ops import (  # noqa: E402
    GitHubClient,
    error_code,
    latest_completed_run,
    rerun_failed_once,
)

KST = timezone(timedelta(hours=9))
TOKEN_FILE = ROOT_DIR / ".kakao_tokens.json"  # local (non-CI) use only
LEDGER_DIR = ROOT_DIR / "kakao_sent"
OWN_REPO = "dream8837z/passive-income-microsaas-autopilot"
ALERT_LABEL = "autopilot-alert"
ALERT_TITLE = "autopilot-alert: kakao ops report"
SECRET_NAME = "KAKAO_REFRESH_TOKEN"
YT_REPO = "dream8837z/youtube-shorts-autopilot"
YT_HISTORY = "output/history/daily_uploads.json"
YT_STALE_HOURS = 24.0
SELF_WORKFLOW = "daily-kakao-report.yml"
# plan 7.1: the same needs_reauth 3 runs in a row, or for 72h or more -> exit 1
REAUTH_STREAK_RUNS = 3
REAUTH_ESCALATE_HOURS = 72.0
REAUTH_LOOKBACK_RUNS = 20
DEADMAN_SLACK_HOURS = 6.0

# (short label, repo, [(workflow file, expected period in hours)])
MONITORED: list[tuple[str, str, list[tuple[str, float]]]] = [
    ("hub", "dream8837z/dream8837z.github.io", [
        ("daily_autopilot_cloud.yml", 8), ("daily_kakao_report_18kst.yml", 24),
        ("mlops_fleet_evolution.yml", 6), ("weekly_expert_evolution.yml", 12),
        ("vembit_btc_autopilot.yml", 8),
    ]),
    ("pseo", "dream8837z/pseo-revenue-autopilot", [("daily-pseo-deploy.yml", 12)]),
    ("tool", "dream8837z/devtool-ai-utility-autopilot", [("daily-toolforge-deploy.yml", 168)]),
    ("wealth", OWN_REPO, [("daily-microsaas-deploy.yml", 24), ("daily-kakao-report.yml", 24)]),
    ("yt", YT_REPO, [("daily_kakao_report.yml", 24), ("daily_shorts_autopilot.yml", 24)]),
    ("shop", "dream8837z/shopping_shorts_automation", [("autopilot.yml", 24)]),
]

FAIL_STATES = {"failure", "timed_out", "startup_failure", "action_required", "stale", "disabled_inactivity"}
# Rolling weekly failure-rate summary (stage 2): completed runs from the last 7 days.
WEEKLY_WINDOW_DAYS = 7
WEEKLY_RUNS_PER_PAGE = 100
WEEKLY_FAILURE_CONCLUSIONS = {"failure", "timed_out", "startup_failure", "action_required"}


def _parse_ts(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


# --------------------------------------------------------------------------- collection (M-01)
def workflow_state(gh: Any, repo: str, wf: str) -> str:
    try:
        return str((gh.get(f"/repos/{repo}/actions/workflows/{wf}") or {}).get("state") or "unknown")
    except Exception:
        return "unknown"


def run_annotations(gh: Any, repo: str, run: dict) -> Optional[list[dict]]:
    out: list[dict] = []
    try:
        for job in (gh.get(f"/repos/{repo}/actions/runs/{run['id']}/jobs") or {}).get("jobs", []):
            out += gh.get(f"/repos/{repo}/check-runs/{job['id']}/annotations") or []
    except Exception:
        return None
    return out


def collect_workflow(gh: Any, repo: str, wf: str, period_h: float, now: datetime, current_run_id: str) -> dict:
    state = workflow_state(gh, repo, wf)
    entry: dict[str, Any] = {"workflow": wf, "state": state, "status": "unknown", "hours": None,
                             "url": "", "needs_reauth": 0, "safe_push_dropped": 0, "run": None}
    if state == "disabled_manually":
        entry["status"] = "paused"
        return entry
    if state == "disabled_inactivity":
        entry["status"] = "disabled_inactivity"
        return entry
    run = latest_completed_run(gh, repo, wf, exclude_run_id=current_run_id)
    if run is None:
        return entry
    entry["run"] = run
    entry["url"] = str(run.get("html_url") or "")
    concl = str(run.get("conclusion") or "unknown")
    entry["status"] = "unknown" if concl in ("cancelled", "neutral", "stale") else concl
    ts = _parse_ts(run.get("updated_at") or run.get("created_at"))
    if ts is not None:
        entry["hours"] = round((now - ts).total_seconds() / 3600, 1)
        if entry["hours"] > 2 * period_h + DEADMAN_SLACK_HOURS and state == "active":
            entry["status"] = "stale"
    anns = run_annotations(gh, repo, run)
    if anns is None:
        entry["annotations"] = "unknown"
    else:
        titles = [str(a.get("title") or "") for a in anns]
        entry["needs_reauth"] = sum(t.startswith("needs_reauth") for t in titles)
        entry["safe_push_dropped"] = sum(t.startswith("safe_push_dropped") for t in titles)
    return entry


def reauth_history(gh: Any, repo: str, wf: str, exclude_run_id: str, now: datetime,
                   reason: str = "") -> dict:
    """Walk previous completed runs of `wf` (newest first, current run excluded) while each carries a
    `needs_reauth` annotation (with `reason=<reason>` in the message when a reason is given).

    Returns {"status": "ok"|"unknown", "streak": n, "since_hours": h|None}. Any lookup failure
    (runs list or annotations) -> status "unknown" so the caller never escalates on missing data.
    """
    res: dict[str, Any] = {"status": "ok", "streak": 0, "since_hours": None}
    try:
        runs = (gh.get(f"/repos/{repo}/actions/workflows/{wf}/runs?status=completed"
                       f"&per_page={REAUTH_LOOKBACK_RUNS}") or {}).get("workflow_runs")
        if not isinstance(runs, list):
            raise ValueError("schema")
    except Exception:
        res["status"] = "unknown"
        return res
    oldest: Optional[datetime] = None
    for prev in runs:
        if str(prev.get("id")) == str(exclude_run_id or ""):
            continue
        anns = run_annotations(gh, repo, prev)
        if anns is None:
            res["status"] = "unknown"
            break
        same = any(str(a.get("title") or "").startswith("needs_reauth")
                   and (not reason or f"reason={reason}" in str(a.get("message") or "")) for a in anns)
        if not same:
            break
        res["streak"] += 1
        ts = _parse_ts(prev.get("created_at") or prev.get("updated_at"))
        if ts is not None:
            oldest = ts
    if oldest is not None:
        res["since_hours"] = round((now - oldest).total_seconds() / 3600, 1)
    return res


def reauth_escalates(hist: dict, needed_runs: int) -> bool:
    if hist["streak"] >= needed_runs:
        return True
    return hist["since_hours"] is not None and hist["since_hours"] >= REAUTH_ESCALATE_HOURS


def open_alert_issues(gh: Any, repo: str) -> Optional[int]:
    try:
        items = gh.get(f"/repos/{repo}/issues?state=open&labels={ALERT_LABEL}&per_page=50") or []
        return sum(
            1 for it in items
            if "pull_request" not in it and not (repo == OWN_REPO and it.get("title") == ALERT_TITLE)
        )
    except Exception:
        return None


def last_youtube_upload(gh: Any, now: datetime) -> dict:
    """Latest real upload in ytshorts history (dry-run and DRYRUN_ ids excluded)."""
    try:
        raw = gh.get(f"/repos/{YT_REPO}/contents/{YT_HISTORY}", accept="application/vnd.github.raw")
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except Exception:
        return {"status": "unknown", "at": None, "hours": None}
    best: Optional[datetime] = None
    days = data.values() if isinstance(data, dict) else [data]
    for items in days:
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("live_upload"):
                continue
            if str(it.get("video_id") or "").upper().startswith("DRYRUN") or it.get("upload_mode") == "dry_run":
                continue
            ts = _parse_ts(it.get("timestamp"))
            if ts is not None and (best is None or ts > best):
                best = ts
    if best is None:
        return {"status": "none", "at": None, "hours": None}
    hours = round((now - best).total_seconds() / 3600, 1)
    return {"status": "stale" if hours > YT_STALE_HOURS else "ok", "at": best.isoformat(), "hours": hours}


def weekly_failure_summary(gh: Any, now: datetime, current_run_id: str = "") -> dict:
    """Rolling 7-day success/failure counts per monitored workflow (Actions API).

    Only completed runs created within the window count. The failure rate is
    failures / (successes + failures); cancelled/neutral/skipped runs are
    reported as "other" and excluded from the rate. A workflow whose run list
    cannot be read counts as unknown, never as zero failures.
    """
    since = now - timedelta(days=WEEKLY_WINDOW_DAYS)
    weekly: dict[str, Any] = {
        "window_days": WEEKLY_WINDOW_DAYS,
        "is_monday_kst": now.astimezone(KST).weekday() == 0,
        "success": 0, "failure": 0, "other": 0, "total": 0, "decided": 0,
        "failure_rate": None, "unknown_workflows": 0, "truncated_workflows": 0,
        "repos": [],
    }
    for label, repo, wfs in MONITORED:
        entry = {"label": label, "repo": repo, "success": 0, "failure": 0,
                 "other": 0, "total": 0, "unknown_workflows": 0}
        for wf, _period_h in wfs:
            try:
                runs = (gh.get(f"/repos/{repo}/actions/workflows/{wf}/runs"
                               f"?status=completed&per_page={WEEKLY_RUNS_PER_PAGE}") or {}).get("workflow_runs")
                if not isinstance(runs, list):
                    raise ValueError("schema")
            except Exception:
                entry["unknown_workflows"] += 1
                weekly["unknown_workflows"] += 1
                continue
            if len(runs) >= WEEKLY_RUNS_PER_PAGE:
                oldest = _parse_ts(runs[-1].get("created_at") or runs[-1].get("updated_at"))
                if oldest is not None and oldest >= since:
                    weekly["truncated_workflows"] += 1
            for run in runs:
                if str(run.get("id")) == str(current_run_id or ""):
                    continue
                ts = _parse_ts(run.get("created_at") or run.get("updated_at"))
                if ts is None or ts < since or ts > now:
                    continue
                concl = str(run.get("conclusion") or "unknown")
                key = "success" if concl == "success" else (
                    "failure" if concl in WEEKLY_FAILURE_CONCLUSIONS else "other")
                entry[key] += 1
                entry["total"] += 1
                weekly[key] += 1
                weekly["total"] += 1
        weekly["repos"].append(entry)
    weekly["decided"] = weekly["success"] + weekly["failure"]
    if weekly["decided"]:
        weekly["failure_rate"] = weekly["failure"] / weekly["decided"]
    return weekly


def collect(gh: Any, now: Optional[datetime] = None, current_run_id: str = "", heal_gh: Any = None) -> dict:
    now = now or datetime.now(timezone.utc)
    report: dict[str, Any] = {"checked_at": now.astimezone(KST).strftime("%Y-%m-%d %H:%M KST"), "repos": []}
    for label, repo, wfs in MONITORED:
        entries = [collect_workflow(gh, repo, wf, p, now, current_run_id) for wf, p in wfs]
        heals = []
        if heal_gh is not None:
            for e in entries:
                if e["run"] is not None and e["status"] in ("failure", "timed_out"):
                    heals.append(f"{e['workflow']}:{rerun_failed_once(heal_gh, repo, e['run'])}")
        for e in entries:
            e.pop("run", None)
        report["repos"].append({"label": label, "repo": repo, "workflows": entries,
                                "alert_issues": open_alert_issues(gh, repo), "heal": heals})
    report["youtube"] = last_youtube_upload(gh, now)
    report["safe_push_dropped"] = sum(e["safe_push_dropped"] for r in report["repos"] for e in r["workflows"])
    report["needs_reauth"] = sum(e["needs_reauth"] for r in report["repos"] for e in r["workflows"])
    report["weekly"] = weekly_failure_summary(gh, now, current_run_id)
    return report


def repo_verdict(r: dict) -> str:
    sts = [e["status"] for e in r["workflows"]]
    if any(s in FAIL_STATES for s in sts) or any(e["needs_reauth"] or e["safe_push_dropped"] for e in r["workflows"]):
        return "FAIL"
    if r["alert_issues"]:
        return "FAIL"
    if any(s == "unknown" for s in sts) or r["alert_issues"] is None:
        return "UNK"
    return "OK"


def problems(report: dict) -> list[str]:
    out: list[str] = []
    for r in report["repos"]:
        for e in r["workflows"]:
            if e["status"] in FAIL_STATES:
                out.append(f"{r['label']} {e['workflow']}: {e['status']}")
            elif e["status"] == "unknown":
                out.append(f"{r['label']} {e['workflow']}: unknown")
            if e["needs_reauth"]:
                out.append(f"{r['label']} {e['workflow']}: needs_reauth")
            if e["safe_push_dropped"]:
                out.append(f"{r['label']} {e['workflow']}: safe_push_dropped {e['safe_push_dropped']}")
        if r["alert_issues"]:
            out.append(f"{r['label']}: autopilot-alert issue open ({r['alert_issues']})")
    yt = report["youtube"]
    if yt["status"] != "ok":
        out.append(f"youtube last upload: {yt['status']}" + (f" {yt['hours']}h" if yt["hours"] is not None else ""))
    return out


def _hours_short(r: dict) -> str:
    hs = [e["hours"] for e in r["workflows"] if e["hours"] is not None]
    return f"{min(hs):.0f}h" if hs else "-"


def render_kakao(report: dict, problem_count: int) -> str:
    head = f"[운영 리포트] {report['checked_at'][5:16]} " + ("정상" if problem_count == 0 else f"확인 필요 {problem_count}")
    lines = [head]
    for r in report["repos"]:
        lines.append(f"{r['label']} {repo_verdict(r)} {_hours_short(r)}")
    weekly = report.get("weekly") or {}
    if weekly.get("is_monday_kst"):
        if weekly.get("failure_rate") is None:
            lines.append(f"주간(7일) 실패 - (unknown {weekly.get('unknown_workflows', 0)})")
        else:
            lines.append(f"주간(7일) 실패 {weekly['failure']}/{weekly['decided']} "
                         f"({weekly['failure_rate'] * 100:.0f}%)")
    yt = report["youtube"]
    lines.append("업로드 " + (f"{yt['hours']:.0f}h 전" if yt["hours"] is not None else yt["status"]))
    return "\n".join(lines)[:200]


def render_summary(report: dict, probs: list[str]) -> str:
    lines = ["### 6개 저장소 운영 리포트", "", f"확인 시각: {report['checked_at']}", "",
             "| 저장소 | 워크플로 | 상태 | 경과(h) | 링크 |", "|---|---|---|---|---|"]
    for r in report["repos"]:
        for e in r["workflows"]:
            link = f"[run]({e['url']})" if e["url"] else "-"
            lines.append(f"| {r['label']} | {e['workflow']} | {e['status']} | {e['hours'] if e['hours'] is not None else '-'} | {link} |")
    weekly = report.get("weekly") or {}
    if weekly:
        lines += ["", f"### 최근 {weekly.get('window_days', 7)}일 워크플로 실패율", "",
                  "| 저장소 | 성공 | 실패 | 기타 | 실패율 |", "|---|---|---|---|---|"]
        for r in weekly.get("repos", []):
            decided = r["success"] + r["failure"]
            rate = f"{r['failure'] / decided * 100:.0f}%" if decided else "-"
            lines.append(f"| {r['label']} | {r['success']} | {r['failure']} | {r['other']} | {rate} |")
        total_rate = (f"{weekly['failure_rate'] * 100:.0f}%"
                      if weekly.get("failure_rate") is not None else "-")
        lines.append(f"| 전체 | {weekly.get('success', 0)} | {weekly.get('failure', 0)} | "
                     f"{weekly.get('other', 0)} | {total_rate} |")
        lines.append("")
        lines.append("- 실패율 = 실패 / (성공+실패); cancelled/neutral/skipped는 기타로 제외")
        if weekly.get("unknown_workflows"):
            lines.append(f"- 조회 실패 워크플로: {weekly['unknown_workflows']}개 (0으로 세지 않음)")
        if weekly.get("truncated_workflows"):
            lines.append(f"- 최근 {WEEKLY_RUNS_PER_PAGE}건 상한에 걸린 워크플로: "
                         f"{weekly['truncated_workflows']}개 (집계가 일부일 수 있음)")
    yt = report["youtube"]
    lines += ["", f"- YouTube 마지막 업로드: {yt['at'] or yt['status']}",
              f"- safe_push_dropped: {report['safe_push_dropped']}", f"- needs_reauth: {report['needs_reauth']}"]
    heals = [h for r in report["repos"] for h in r["heal"]]
    if heals:
        lines.append(f"- 재실행: {', '.join(heals)}")
    if probs:
        lines += ["", "확인 필요:"] + [f"- {p}" for p in probs]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- Kakao token (M-02)
class KakaoAuthError(Exception):
    """Carries only a reason code (e.g. http_401, invalid_grant)."""


@dataclass
class KakaoTokens:
    rest_api_key: str
    client_secret: str
    refresh_token: str
    access_token: str = ""
    new_refresh_token: str = ""
    source: str = "env"
    extra: dict = field(default_factory=dict)


def load_kakao_credentials(env: dict[str, str]) -> Optional[KakaoTokens]:
    key, ref = env.get("KAKAO_REST_API_KEY", "").strip(), env.get("KAKAO_REFRESH_TOKEN", "").strip()
    if key and ref:
        return KakaoTokens(key, env.get("KAKAO_CLIENT_SECRET", "").strip(), ref)
    if env.get("GITHUB_ACTIONS") != "true" and TOKEN_FILE.exists():
        try:
            d = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            return KakaoTokens(d["rest_api_key"], d.get("client_secret", ""), d["refresh_token"], source="file", extra=d)
        except Exception:
            return None
    return None


def default_post_form(url: str, form: dict[str, str], headers: dict[str, str]) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def refresh_kakao(tokens: KakaoTokens, post_form: Callable[..., dict] = default_post_form) -> KakaoTokens:
    form = {"grant_type": "refresh_token", "client_id": tokens.rest_api_key, "refresh_token": tokens.refresh_token}
    if tokens.client_secret:
        form["client_secret"] = tokens.client_secret
    try:
        res = post_form("https://kauth.kakao.com/oauth/token", form,
                        {"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
    except urllib.error.HTTPError as exc:
        reason = f"http_{exc.code}"
        try:
            body = json.loads(exc.read().decode("utf-8"))
            if body.get("error") in ("invalid_grant", "invalid_client"):
                reason = str(body["error"])
        except Exception:
            pass
        raise KakaoAuthError(reason) from None
    except Exception as exc:  # noqa: BLE001
        raise KakaoAuthError(error_code(exc)) from None
    if not res.get("access_token"):
        raise KakaoAuthError("no_access_token")
    tokens.access_token = str(res["access_token"])
    new_ref = str(res.get("refresh_token") or "")
    if new_ref and new_ref != tokens.refresh_token:
        tokens.new_refresh_token = new_ref
    return tokens


def seal_secret(public_key_b64: str, value: str) -> str:
    from nacl import encoding, public  # PyNaCl; ImportError handled by caller

    box = public.SealedBox(public.PublicKey(public_key_b64.encode("utf-8"), encoding.Base64Encoder()))
    return base64.b64encode(box.encrypt(value.encode("utf-8"))).decode("utf-8")


def rotate_refresh_secret(new_refresh: str, pat: str, repo: str, gh_factory: Callable[[str], Any] = GitHubClient,
                          sealer: Callable[[str, str], str] = seal_secret) -> str:
    """Write the rotated refresh token to the repo secret. Returns "rotated" or raises KakaoAuthError(code)."""
    if not pat:
        raise KakaoAuthError("no_secrets_pat")
    try:
        gh = gh_factory(pat)
        key = gh.get(f"/repos/{repo}/actions/secrets/public-key")
        try:
            encrypted = sealer(key["key"], new_refresh)
        except ImportError:
            raise KakaoAuthError("pynacl_missing") from None
        gh.put(f"/repos/{repo}/actions/secrets/{SECRET_NAME}", {"encrypted_value": encrypted, "key_id": key["key_id"]})
    except KakaoAuthError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise KakaoAuthError(error_code(exc)) from None
    return "rotated"


def send_kakao_memo(access_token: str, text: str, post_form: Callable[..., dict] = default_post_form) -> dict:
    template = {
        "object_type": "text",
        "text": text[:200],
        "link": {"web_url": "https://dream8837z.github.io/", "mobile_web_url": "https://dream8837z.github.io/"},
        "button_title": "사이트 열기",
    }
    try:
        res = post_form("https://kapi.kakao.com/v2/api/talk/memo/default/send",
                        {"template_object": json.dumps(template, ensure_ascii=False)},
                        {"Authorization": f"Bearer {access_token}",
                         "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": error_code(exc)}
    return {"ok": res.get("result_code") == 0, "reason": "" if res.get("result_code") == 0 else "result_code"}


# --------------------------------------------------------------------------- ledger (plan 7.4)
def already_sent_today(day: str, ledger_dir: Path = LEDGER_DIR) -> bool:
    return ledger_dir.is_dir() and any(p.name.startswith(f"{day}_") for p in ledger_dir.glob("*.json"))


def write_ledger(day: str, run_id: str, problem_count: int, ledger_dir: Path = LEDGER_DIR) -> Path:
    ledger_dir.mkdir(parents=True, exist_ok=True)
    path = ledger_dir / f"{day}_{run_id or 'local'}.json"
    path.write_text(json.dumps({"date": day, "run_id": run_id, "problems": problem_count,
                                "sent_at": datetime.now(KST).isoformat(timespec="seconds")}) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------- issue
def upsert_alert_issue(gh: Any, repo: str, body: str) -> str:
    try:
        for it in gh.get(f"/repos/{repo}/issues?state=open&labels={ALERT_LABEL}&per_page=50") or []:
            if it.get("title") == ALERT_TITLE and "pull_request" not in it:
                gh.post(f"/repos/{repo}/issues/{it['number']}/comments", {"body": body})
                return "commented"
        gh.post(f"/repos/{repo}/issues", {"title": ALERT_TITLE, "body": body, "labels": [ALERT_LABEL]})
        return "created"
    except Exception as exc:  # noqa: BLE001
        return f"issue_failed:{error_code(exc)}"


def close_alert_issue(gh: Any, repo: str, body: str) -> str:
    try:
        closed = False
        for it in gh.get(f"/repos/{repo}/issues?state=open&labels={ALERT_LABEL}&per_page=50") or []:
            if it.get("title") == ALERT_TITLE and "pull_request" not in it:
                gh.post(f"/repos/{repo}/issues/{it['number']}/comments", {"body": body})
                gh.patch(f"/repos/{repo}/issues/{it['number']}", {"state": "closed", "state_reason": "completed"})
                closed = True
        return "closed" if closed else "none"
    except Exception as exc:  # noqa: BLE001
        return f"issue_close_failed:{error_code(exc)}"


# --------------------------------------------------------------------------- main flow
@dataclass
class Deps:
    read_gh: Any
    issue_gh: Any
    heal_gh: Any = None
    post_form: Callable[..., dict] = default_post_form
    gh_factory: Callable[[str], Any] = GitHubClient
    sealer: Callable[[str, str], str] = seal_secret
    ledger_dir: Path = LEDGER_DIR
    now: Optional[datetime] = None


def run(env: dict[str, str], deps: Deps, out: Callable[[str], None] = print) -> int:
    dry_run = env.get("DRY_RUN", "false").strip().lower() == "true"
    repo = env.get("GITHUB_REPOSITORY") or OWN_REPO
    run_id = env.get("GITHUB_RUN_ID", "")
    summary_path = env.get("GITHUB_STEP_SUMMARY", "")
    now = deps.now or datetime.now(timezone.utc)
    day = now.astimezone(KST).strftime("%Y-%m-%d")
    exit_code = 0

    report = collect(deps.read_gh, now, run_id, heal_gh=None if dry_run else deps.heal_gh)
    probs = problems(report)

    kakao: dict[str, Any] = {"sent": False, "reason": ""}
    rotation = "not_needed"
    issue_notes: list[str] = []
    tokens = load_kakao_credentials(env)
    self_reauth = ""  # reason of this run's own Kakao needs_reauth, if any
    if dry_run:
        kakao["reason"] = "dry_run"
    elif already_sent_today(day, deps.ledger_dir):
        kakao["reason"] = "already_sent_today"
    elif tokens is None:
        kakao["reason"] = "kakao_unconfigured"
        out("::warning title=needs_reauth::Kakao credentials missing (reason=unconfigured)")
        self_reauth = "unconfigured"
        issue_notes.append("Kakao 자격증명 없음")
    else:
        try:
            refresh_kakao(tokens, deps.post_form)
        except KakaoAuthError as exc:
            kakao["reason"] = f"needs_reauth:{exc}"
            out(f"::warning title=needs_reauth::Kakao token refresh failed (reason={exc})")
            self_reauth = str(exc)
            issue_notes.append(f"Kakao 재인증 필요 ({exc})")
        else:
            if tokens.new_refresh_token:
                if tokens.source == "file":
                    data = dict(tokens.extra, refresh_token=tokens.new_refresh_token)
                    data.pop("access_token", None)
                    TOKEN_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
                    os.chmod(TOKEN_FILE, 0o600)
                    rotation = "rotated_local_file"
                else:
                    try:
                        rotation = rotate_refresh_secret(tokens.new_refresh_token, env.get("GH_SECRETS_PAT", ""),
                                                         repo, deps.gh_factory, deps.sealer)
                    except KakaoAuthError as exc:
                        rotation = f"rotation_failed:{exc}"
                        out(f"::error title=kakao_rotation::refresh token rotation failed (reason={exc})")
                        issue_notes.append(f"Kakao refresh token 회전 실패 ({exc}): 다음 실행 전 시크릿을 수동 갱신하세요")
                        exit_code = 1
                tokens.new_refresh_token = ""
            res = send_kakao_memo(tokens.access_token, render_kakao(report, len(probs)), deps.post_form)
            tokens.access_token = ""
            kakao = {"sent": res["ok"], "reason": res["reason"]}
            if res["ok"]:
                write_ledger(day, run_id, len(probs), deps.ledger_dir)
            else:
                out(f"::warning title=kakao_send::Kakao send failed (reason={res['reason']})")
                issue_notes.append(f"Kakao 발송 실패 ({res['reason']})")

    # plan 7.1 escalation: same needs_reauth 3 runs in a row or >= 72h -> exit 1; lookup failure -> unknown.
    reauth: list[dict] = []
    if self_reauth:
        # this run is the newest occurrence, so 2 previous in a row make 3
        h = reauth_history(deps.read_gh, repo, SELF_WORKFLOW, run_id, now, self_reauth)
        h.update(target=f"{repo}:{SELF_WORKFLOW}", reason=self_reauth,
                 escalate=h["status"] == "ok" and reauth_escalates(h, REAUTH_STREAK_RUNS - 1))
        reauth.append(h)
    for r in report["repos"]:
        for e in r["workflows"]:
            if not e["needs_reauth"] or (self_reauth and r["repo"] == repo and e["workflow"] == SELF_WORKFLOW):
                continue
            # the latest completed run (already counted) is part of the streak
            h = reauth_history(deps.read_gh, r["repo"], e["workflow"], run_id, now)
            h.update(target=f"{r['repo']}:{e['workflow']}", reason="",
                     escalate=h["status"] == "ok" and reauth_escalates(h, REAUTH_STREAK_RUNS))
            reauth.append(h)
    for h in reauth:
        if h["status"] == "unknown":
            out(f"::warning title=needs_reauth_history::{h['target']}: previous runs unreadable, "
                f"escalation status=unknown")
        elif h["escalate"]:
            out(f"::error title=needs_reauth_escalated::{h['target']}: needs_reauth repeated "
                f"(runs={h['streak'] + (1 if h['reason'] else 0)}, since={h['since_hours']}h)")
            issue_notes.append(f"needs_reauth 반복 ({h['target']}): 3회 연속 또는 72시간 이상, 재인증 필요")
            exit_code = 1

    gh_pat_empty = not env.get("GH_READ_TOKEN", "").strip()
    private_unknown = (
        report["youtube"]["status"] == "unknown"
        or any(
            r["label"] in ("yt", "shop")
            and (r["alert_issues"] is None or any(e["status"] == "unknown" for e in r["workflows"]))
            for r in report["repos"]
        )
    )
    if gh_pat_empty and private_unknown:
        out(
            "::warning title=gh_pat_missing::GH_READ_TOKEN missing; private repos (yt/shop) are unreadable with "
            "GITHUB_TOKEN (add GH_PAT repository secret)"
        )
        issue_notes.append(
            "GH_PAT 시크릿 미설정: 비공개 저장소(youtube-shorts-autopilot, shopping_shorts_automation) 조회에는 "
            "fine-grained PAT (`GH_PAT`, Actions: Read + Issues: Read + Contents: Read) 등록이 필요합니다."
        )

    for p in probs:
        out(f"::warning title=autopilot-alert::{p}")
    text = render_summary(report, probs)
    text += f"\n- Kakao: {'sent' if kakao['sent'] else kakao['reason']}\n- token rotation: {rotation}\n"
    for h in reauth:
        state = "unknown" if h["status"] == "unknown" else ("escalated" if h["escalate"] else "warning")
        text += f"- needs_reauth escalation {h['target']}: status={state} streak={h['streak']} since_h={h['since_hours']}\n"
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(text)
    issue = "none"
    if (probs or issue_notes) and not dry_run:
        issue = upsert_alert_issue(deps.issue_gh, repo, text + "".join(f"\n- {n}" for n in issue_notes))
    elif not probs and not issue_notes and not dry_run:
        issue = close_alert_issue(deps.issue_gh, repo, "### 회복 확인 완료\n\n" + text)
    reauth_out = [{"target": h["target"], "status": "unknown" if h["status"] == "unknown" else
                   ("escalated" if h["escalate"] else "warning"), "streak": h["streak"]} for h in reauth]
    out(json.dumps({"problems": len(probs), "kakao": kakao, "rotation": rotation, "issue": issue,
                    "needs_reauth_escalation": reauth_out}, ensure_ascii=False))
    return exit_code


def main() -> int:
    env = dict(os.environ)
    read_token = env.get("GH_READ_TOKEN", "").strip() or env.get("GITHUB_TOKEN", "").strip()
    deps = Deps(read_gh=GitHubClient(read_token), issue_gh=GitHubClient(env.get("GITHUB_TOKEN", "").strip()),
                heal_gh=GitHubClient(env["GH_READ_TOKEN"].strip()) if env.get("GH_READ_TOKEN", "").strip() else None)
    return run(env, deps)


if __name__ == "__main__":
    sys.exit(main())
