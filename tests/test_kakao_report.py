"""M-01 / M-02 / M-03: single Kakao sender, token rotation, rerun policy, ledger (all mocked)."""
from __future__ import annotations

import io
import re
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import kakao_daily_report as kr
from microsaas_engine.gh_ops import rerun_failed_once

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 3, 9, 30, tzinfo=timezone.utc)
SECRET_VALUES = ["REFRESH-OLD-abc123", "REFRESH-NEW-xyz789", "ACCESS-tok-555", "PAT-ghp-secret-999", "REST-KEY-111"]


def run_obj(rid, wf, conclusion="success", updated="2026-12-03T06:00:00Z", attempt=1, status="completed"):
    return {"id": rid, "run_number": rid, "path": f".github/workflows/{wf}", "status": status,
            "conclusion": conclusion, "updated_at": updated, "html_url": f"https://github.com/x/runs/{rid}",
            "run_attempt": attempt}


class FakeGH:
    """Routes GET paths to canned data. Unknown paths raise HTTP 404 (-> unknown)."""

    def __init__(self, routes=None, fail_post=False):
        self.routes = routes or {}
        self.posts, self.puts, self.patches = [], [], []
        self.fail_post = fail_post

    def get(self, path, accept="application/vnd.github+json"):
        for key, val in self.routes.items():
            if path.startswith(key):
                if isinstance(val, Exception):
                    raise val
                return val
        raise urllib.error.HTTPError(path, 404, "nf", {}, io.BytesIO(b"{}"))

    def post(self, path, body=None):
        if self.fail_post:
            raise urllib.error.HTTPError(path, 403, "forbidden", {}, io.BytesIO(b"{}"))
        self.posts.append((path, body))
        return {}

    def put(self, path, body):
        self.puts.append((path, body))
        return {}


def healthy_routes():
    routes = {}
    for _label, repo, wfs in kr.MONITORED:
        routes[f"/repos/{repo}/issues"] = []
        for i, (wf, _p) in enumerate(wfs):
            rid = abs(hash((repo, wf))) % 10_000_000
            routes[f"/repos/{repo}/actions/workflows/{wf}/runs"] = {"workflow_runs": [run_obj(rid, wf)]}
            routes[f"/repos/{repo}/actions/workflows/{wf}"] = {"state": "active"}
            routes[f"/repos/{repo}/actions/runs/{rid}/jobs"] = {"jobs": [{"id": rid}]}
            routes[f"/repos/{repo}/check-runs/{rid}/annotations"] = []
    routes[f"/repos/{kr.YT_REPO}/contents/"] = (
        b'{"2026-12-03": [{"timestamp": "2026-12-03T10:00:00+09:00", "live_upload": true, "video_id": "abc"}]}'
    )
    return routes


class TestCollect(unittest.TestCase):
    def test_all_healthy(self):
        rep = kr.collect(FakeGH(healthy_routes()), NOW)
        self.assertEqual(kr.problems(rep), [])
        self.assertTrue(all(kr.repo_verdict(r) == "OK" for r in rep["repos"]))
        self.assertEqual(rep["youtube"]["status"], "ok")

    def test_failure_cancelled_disabled_inactivity_and_current_run(self):
        routes = healthy_routes()
        hub = "dream8837z/dream8837z.github.io"
        own = kr.OWN_REPO
        # failure
        routes[f"/repos/{hub}/actions/workflows/daily_autopilot_cloud.yml/runs"] = {
            "workflow_runs": [run_obj(11, "daily_autopilot_cloud.yml", "failure")]}
        # cancelled -> unknown (never ok)
        routes["/repos/dream8837z/pseo-revenue-autopilot/actions/workflows/daily-pseo-deploy.yml/runs"] = {
            "workflow_runs": [run_obj(12, "daily-pseo-deploy.yml", "cancelled")]}
        # disabled by 60-day inactivity (dead-man)
        routes["/repos/dream8837z/shopping_shorts_automation/actions/workflows/autopilot.yml"] = {"state": "disabled_inactivity"}
        # vembit disabled manually = paused, not a failure
        routes[f"/repos/{hub}/actions/workflows/vembit_btc_autopilot.yml"] = {"state": "disabled_manually"}
        # current run (in progress / this report) excluded -> previous completed run is used
        routes[f"/repos/{own}/actions/workflows/daily-kakao-report.yml/runs"] = {
            "workflow_runs": [run_obj(999, "daily-kakao-report.yml", "failure"), run_obj(998, "daily-kakao-report.yml")]}
        rep = kr.collect(FakeGH(routes), NOW, current_run_id="999")
        probs = kr.problems(rep)
        self.assertIn("hub daily_autopilot_cloud.yml: failure", probs)
        self.assertIn("pseo daily-pseo-deploy.yml: unknown", probs)
        self.assertIn("shop autopilot.yml: disabled_inactivity", probs)
        self.assertFalse(any("vembit" in p for p in probs))
        self.assertFalse(any("daily-kakao-report" in p for p in probs))
        verdict = {r["label"]: kr.repo_verdict(r) for r in rep["repos"]}
        self.assertEqual(verdict["hub"], "FAIL")
        self.assertEqual(verdict["pseo"], "UNK")
        self.assertEqual(verdict["shop"], "FAIL")
        self.assertEqual(verdict["wealth"], "OK")

    def test_deadman_stale_and_annotations_and_issue(self):
        routes = healthy_routes()
        repo = "dream8837z/devtool-ai-utility-autopilot"
        routes[f"/repos/{repo}/actions/workflows/daily-toolforge-deploy.yml/runs"] = {
            "workflow_runs": [run_obj(21, "daily-toolforge-deploy.yml", updated="2026-11-15T00:00:00Z")]}
        routes[f"/repos/{repo}/actions/runs/21/jobs"] = {"jobs": [{"id": 21}]}
        routes[f"/repos/{repo}/check-runs/21/annotations"] = [{"title": "safe_push_dropped"}, {"title": "needs_reauth"}]
        routes["/repos/dream8837z/youtube-shorts-autopilot/issues"] = [{"number": 1, "title": "autopilot-alert"}]
        routes[f"/repos/{kr.YT_REPO}/contents/"] = (
            b'{"2026-11-29": [{"timestamp": "2026-11-29T10:00:00+09:00", "live_upload": true, "video_id": "v1"}],'
            b' "2026-12-03": [{"timestamp": "2026-12-03T10:00:00+09:00", "live_upload": false, "video_id": "DRYRUN_x"}]}')
        rep = kr.collect(FakeGH(routes), NOW)
        probs = kr.problems(rep)
        self.assertIn("tool daily-toolforge-deploy.yml: stale", probs)
        self.assertEqual(rep["safe_push_dropped"], 1)
        self.assertEqual(rep["needs_reauth"], 1)
        self.assertTrue(any(p.startswith("yt: autopilot-alert issue open") for p in probs))
        self.assertEqual(rep["youtube"]["status"], "stale")
        msg = kr.render_kakao(rep, len(probs))
        self.assertLessEqual(len(msg), 200)
        self.assertIn("tool FAIL", msg)

    def test_api_failure_is_unknown_not_ok(self):
        rep = kr.collect(FakeGH({}), NOW)
        self.assertTrue(all(kr.repo_verdict(r) == "UNK" for r in rep["repos"]))
        self.assertEqual(rep["youtube"]["status"], "unknown")


class TestRerunPolicy(unittest.TestCase):
    def test_once_per_run_id_allowlist_and_cancelled(self):
        gh = FakeGH()
        repo = "dream8837z/pseo-revenue-autopilot"
        self.assertEqual(rerun_failed_once(gh, repo, run_obj(1, "daily-pseo-deploy.yml", "failure")), "rerun_requested")
        self.assertEqual(gh.posts[0][0], f"/repos/{repo}/actions/runs/1/rerun-failed-jobs")
        self.assertEqual(rerun_failed_once(gh, repo, run_obj(1, "daily-pseo-deploy.yml", "failure", attempt=2)), "already_rerun")
        self.assertEqual(rerun_failed_once(gh, repo, run_obj(2, "daily-pseo-deploy.yml", "cancelled")), "not_failed")
        self.assertEqual(rerun_failed_once(gh, "x/hub", run_obj(3, "vembit_btc_autopilot.yml", "failure")), "not_allowed")
        self.assertEqual(rerun_failed_once(gh, "x/yt", run_obj(4, "daily_shorts_autopilot.yml", "failure")), "not_allowed")
        self.assertEqual(len(gh.posts), 1)

    def test_no_credential_file_parsing(self):
        for f in (ROOT / "kakao_daily_report.py", ROOT / "microsaas_engine" / "autonomous_ops.py",
                  ROOT / "microsaas_engine" / "gh_ops.py"):
            self.assertNotIn("git-credentials", f.read_text(encoding="utf-8"), f)
            self.assertNotIn("/dispatches", f.read_text(encoding="utf-8"), f)


class KakaoStub:
    def __init__(self, new_refresh="REFRESH-NEW-xyz789", refresh_error=None):
        self.calls = []
        self.new_refresh = new_refresh
        self.refresh_error = refresh_error

    def __call__(self, url, form, headers):
        self.calls.append(url)
        if "kauth" in url:
            if self.refresh_error:
                raise self.refresh_error
            res = {"access_token": "ACCESS-tok-555"}
            if self.new_refresh:
                res["refresh_token"] = self.new_refresh
            return res
        return {"result_code": 0}


class TestRunFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "kakao_sent"
        self.summary = Path(self.tmp.name) / "summary.md"
        self.env = {"KAKAO_REST_API_KEY": "REST-KEY-111", "KAKAO_REFRESH_TOKEN": "REFRESH-OLD-abc123",
                    "GH_SECRETS_PAT": "PAT-ghp-secret-999", "GITHUB_REPOSITORY": kr.OWN_REPO,
                    "GITHUB_RUN_ID": "777", "GITHUB_STEP_SUMMARY": str(self.summary), "GITHUB_ACTIONS": "true"}

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, env, kakao, secrets_gh=None, sealer=None, read_routes=None):
        out: list[str] = []
        issue_gh = FakeGH({f"/repos/{kr.OWN_REPO}/issues": []})
        secrets_gh = secrets_gh or FakeGH({f"/repos/{kr.OWN_REPO}/actions/secrets/public-key": {"key": "k", "key_id": "1"}})
        deps = kr.Deps(read_gh=FakeGH(read_routes if read_routes is not None else healthy_routes()), issue_gh=issue_gh, post_form=kakao,
                       gh_factory=lambda pat: secrets_gh, sealer=sealer or (lambda key, val: "sealed"),
                       ledger_dir=self.ledger, now=NOW)
        code = kr.run(env, deps, out=out.append)
        text = "\n".join(out) + (self.summary.read_text() if self.summary.exists() else "")
        return code, text, issue_gh, secrets_gh

    def assertNoSecrets(self, text):
        for v in SECRET_VALUES:
            self.assertNotIn(v, text)

    def test_rotation_success_same_step(self):
        kakao = KakaoStub()
        code, text, issue_gh, sgh = self._run(self.env, kakao)
        self.assertEqual(code, 0)
        self.assertEqual(sgh.puts[0][0], f"/repos/{kr.OWN_REPO}/actions/secrets/KAKAO_REFRESH_TOKEN")
        self.assertEqual(sgh.puts[0][1], {"encrypted_value": "sealed", "key_id": "1"})
        self.assertIn('"rotation": "rotated"', text)
        self.assertEqual(len(list(self.ledger.glob("2026-12-03_777.json"))), 1)
        self.assertNoSecrets(text)

    def test_rotation_pynacl_missing_is_error_and_issue(self):
        def no_nacl(key, val):
            raise ImportError("nacl")
        code, text, issue_gh, sgh = self._run(self.env, KakaoStub(), sealer=no_nacl)
        self.assertEqual(code, 1)
        self.assertIn("::error title=kakao_rotation::", text)
        self.assertIn("pynacl_missing", text)
        self.assertEqual(sgh.puts, [])
        self.assertTrue(any(p[0].endswith("/issues") for p in issue_gh.posts))
        self.assertNoSecrets(text)

    def test_rotation_put_forbidden_reports_status_only(self):
        class Forbidden(FakeGH):
            def put(self, path, body):
                raise urllib.error.HTTPError("https://api.github.com" + path, 403, "PAT-ghp-secret-999", {}, io.BytesIO(b""))
        sgh = Forbidden({f"/repos/{kr.OWN_REPO}/actions/secrets/public-key": {"key": "k", "key_id": "1"}})
        code, text, issue_gh, _ = self._run(self.env, KakaoStub(), secrets_gh=sgh)
        self.assertEqual(code, 1)
        self.assertIn("rotation_failed:http_403", text)
        self.assertNoSecrets(text)

    def test_no_pat(self):
        env = dict(self.env, GH_SECRETS_PAT="")
        code, text, _, _ = self._run(env, KakaoStub())
        self.assertEqual(code, 1)
        self.assertIn("no_secrets_pat", text)

    def test_invalid_grant_is_needs_reauth_exit0(self):
        err = urllib.error.HTTPError("https://kauth.kakao.com/oauth/token", 400, "bad", {},
                                     io.BytesIO(b'{"error":"invalid_grant","error_description":"REFRESH-OLD-abc123"}'))
        code, text, issue_gh, _ = self._run(self.env, KakaoStub(refresh_error=err))
        self.assertEqual(code, 0)
        self.assertIn("::warning title=needs_reauth::", text)
        self.assertIn("invalid_grant", text)
        self.assertEqual(list(self.ledger.glob("*.json")) if self.ledger.exists() else [], [])
        self.assertNoSecrets(text)

    # ---- plan 7.1: same needs_reauth 3 runs in a row or >= 72h -> exit 1 (previous run annotations)
    def _invalid_grant(self):
        return urllib.error.HTTPError("https://kauth.kakao.com/oauth/token", 400, "bad", {},
                                      io.BytesIO(b'{"error":"invalid_grant"}'))

    def _self_history(self, runs, reason="invalid_grant"):
        """runs: [(run_id, updated_iso, has_needs_reauth)] newest first; current run 777 is listed first."""
        routes = healthy_routes()
        wf = kr.SELF_WORKFLOW
        own = kr.OWN_REPO
        items = [run_obj(777, wf, "success", updated="2026-12-03T09:29:00Z")]
        for rid, upd, has in runs:
            items.append(run_obj(rid, wf, updated=upd))
            routes[f"/repos/{own}/actions/runs/{rid}/jobs"] = {"jobs": [{"id": rid}]}
            routes[f"/repos/{own}/check-runs/{rid}/annotations"] = (
                [{"title": "needs_reauth", "message": f"Kakao token refresh failed (reason={reason})"}] if has else [])
        routes[f"/repos/{own}/actions/workflows/{wf}/runs"] = {"workflow_runs": items}
        return routes

    def test_needs_reauth_third_in_a_row_exit1(self):
        routes = self._self_history([(501, "2026-12-02T09:30:00Z", True), (500, "2026-12-01T09:30:00Z", True),
                                     (499, "2026-11-30T09:40:00Z", False)])
        code, text, issue_gh, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 1)
        self.assertIn("::error title=needs_reauth_escalated::", text)
        self.assertIn("status=escalated", text)
        self.assertTrue(any(p[0].endswith("/issues") for p in issue_gh.posts))
        self.assertNoSecrets(text)

    def test_needs_reauth_second_in_a_row_stays_exit0(self):
        routes = self._self_history([(501, "2026-12-02T09:30:00Z", True), (500, "2026-12-01T09:30:00Z", False)])
        code, text, _, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("status=warning streak=1", text)

    def test_needs_reauth_other_reason_does_not_count(self):
        routes = self._self_history([(501, "2026-12-02T09:30:00Z", True), (500, "2026-12-01T09:30:00Z", True)],
                                    reason="insufficient_scope")
        code, text, _, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("streak=0", text)

    def test_needs_reauth_72h_exit1(self):
        # only one earlier occurrence, but it started 72h+ ago (runs in between missing)
        routes = self._self_history([(501, "2026-11-30T09:00:00Z", True), (500, "2026-11-29T09:00:00Z", False)])
        code, text, _, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 1)
        self.assertIn("since=72.5h", text)

    def test_needs_reauth_history_lookup_failure_exit0_unknown(self):
        routes = healthy_routes()
        routes[f"/repos/{kr.OWN_REPO}/actions/workflows/{kr.SELF_WORKFLOW}/runs"] = urllib.error.HTTPError(
            "x", 502, "bad gateway", {}, io.BytesIO(b""))
        code, text, _, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("::warning title=needs_reauth_history::", text)
        self.assertIn("status=unknown", text)
        self.assertNotIn("needs_reauth_escalated", text)

    def test_needs_reauth_annotation_failure_mid_history_is_unknown(self):
        routes = self._self_history([(501, "2026-12-02T09:30:00Z", True)])
        routes[f"/repos/{kr.OWN_REPO}/check-runs/501/annotations"] = urllib.error.HTTPError(
            "x", 403, "forbidden", {}, io.BytesIO(b""))
        code, text, _, _ = self._run(self.env, KakaoStub(refresh_error=self._invalid_grant()), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("status=unknown", text)

    def test_monitored_workflow_needs_reauth_three_runs_exit1(self):
        routes = healthy_routes()
        repo, wf = kr.YT_REPO, "daily_shorts_autopilot.yml"
        items = []
        for rid, upd in [(61, "2026-12-03T01:00:00Z"), (60, "2026-12-02T01:00:00Z"), (59, "2026-12-01T01:00:00Z")]:
            items.append(run_obj(rid, wf, updated=upd))
            routes[f"/repos/{repo}/actions/runs/{rid}/jobs"] = {"jobs": [{"id": rid}]}
            routes[f"/repos/{repo}/check-runs/{rid}/annotations"] = [{"title": "needs_reauth", "message": "reason=invalid_grant"}]
        routes[f"/repos/{repo}/actions/workflows/{wf}/runs"] = {"workflow_runs": items}
        code, text, _, _ = self._run(dict(self.env, DRY_RUN="true"), KakaoStub(), read_routes=routes)
        self.assertEqual(code, 1)
        self.assertIn(f"needs_reauth_escalated::{repo}:{wf}", text)
        # two in a row only -> still a warning
        routes[f"/repos/{repo}/check-runs/59/annotations"] = []
        code, text, _, _ = self._run(dict(self.env, DRY_RUN="true"), KakaoStub(), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("status=warning streak=2", text)

    def test_same_day_second_run_sends_nothing(self):
        kakao = KakaoStub(new_refresh="")
        self._run(self.env, kakao)
        first = len(kakao.calls)
        self.assertEqual(first, 2)  # token refresh + memo send
        self._run(dict(self.env, GITHUB_RUN_ID="778"), kakao)
        self.assertEqual(len(kakao.calls), first)

    def test_dry_run_sends_nothing(self):
        kakao = KakaoStub()
        code, text, issue_gh, _ = self._run(dict(self.env, DRY_RUN="true"), kakao)
        self.assertEqual(kakao.calls, [])
        self.assertEqual(issue_gh.posts, [])

    def test_recovery_closes_open_alert_issue(self):
        class PatchFakeGH(FakeGH):
            def patch(self, path, body):
                self.patches.append((path, body))
                return {}

        out: list[str] = []
        routes = healthy_routes()
        open_issue = [{"number": 3, "title": kr.ALERT_TITLE}]
        routes[f"/repos/{kr.OWN_REPO}/issues"] = open_issue
        issue_gh = PatchFakeGH({f"/repos/{kr.OWN_REPO}/issues": open_issue})
        secrets_gh = FakeGH({f"/repos/{kr.OWN_REPO}/actions/secrets/public-key": {"key": "k", "key_id": "1"}})
        deps = kr.Deps(read_gh=FakeGH(routes), issue_gh=issue_gh, post_form=KakaoStub(),
                       gh_factory=lambda pat: secrets_gh, sealer=lambda key, val: "sealed",
                       ledger_dir=self.ledger, now=NOW)
        code = kr.run(self.env, deps, out=out.append)
        text = "\n".join(out)
        self.assertEqual(code, 0)
        self.assertIn('"issue": "closed"', text)
        self.assertEqual(issue_gh.posts[0][0], f"/repos/{kr.OWN_REPO}/issues/3/comments")
        self.assertIn("회복 확인 완료", issue_gh.posts[0][1]["body"])
        self.assertEqual(issue_gh.patches, [
            (f"/repos/{kr.OWN_REPO}/issues/3", {"state": "closed", "state_reason": "completed"}),
        ])

    def test_gh_pat_missing_emits_warning_and_note(self):
        routes = {
            k: v for k, v in healthy_routes().items()
            if "youtube-shorts-autopilot" not in k and "shopping_shorts_automation" not in k
        }
        code, text, issue_gh, _ = self._run(self.env, KakaoStub(), read_routes=routes)
        self.assertEqual(code, 0)
        self.assertIn("::warning title=gh_pat_missing::", text)
        self.assertTrue(any("GH_PAT 시크릿 미설정" in p[1]["body"] for p in issue_gh.posts))
        # When GH_READ_TOKEN is provided, gh_pat_missing warning does not fire
        code2, text2, issue_gh2, _ = self._run(dict(self.env, GH_READ_TOKEN="pat-read", GITHUB_RUN_ID="778"),
                                               KakaoStub(), read_routes=routes)
        self.assertEqual(code2, 0)
        self.assertNotIn("::warning title=gh_pat_missing::", text2)


class TestCollectReportFixes(unittest.TestCase):
    def test_weekly_tool_and_daily_wealth_not_falsely_stale(self):
        routes = healthy_routes()
        tool = "dream8837z/devtool-ai-utility-autopilot"
        hub = "dream8837z/dream8837z.github.io"
        routes[f"/repos/{tool}/actions/workflows/daily-toolforge-deploy.yml/runs"] = {
            "workflow_runs": [run_obj(201, "daily-toolforge-deploy.yml", updated="2026-12-01T04:30:00Z")]}
        routes[f"/repos/{tool}/actions/runs/201/jobs"] = {"jobs": [{"id": 201}]}
        routes[f"/repos/{tool}/check-runs/201/annotations"] = []
        routes[f"/repos/{kr.OWN_REPO}/actions/workflows/daily-microsaas-deploy.yml/runs"] = {
            "workflow_runs": [run_obj(202, "daily-microsaas-deploy.yml", updated="2026-12-02T19:30:00Z")]}
        routes[f"/repos/{kr.OWN_REPO}/actions/runs/202/jobs"] = {"jobs": [{"id": 202}]}
        routes[f"/repos/{kr.OWN_REPO}/check-runs/202/annotations"] = []
        routes[f"/repos/{hub}/actions/workflows/vembit_btc_autopilot.yml/runs"] = {
            "workflow_runs": [run_obj(203, "vembit_btc_autopilot.yml", updated="2026-12-03T00:30:00Z")]}
        routes[f"/repos/{hub}/actions/runs/203/jobs"] = {"jobs": [{"id": 203}]}
        routes[f"/repos/{hub}/check-runs/203/annotations"] = []
        rep = kr.collect(FakeGH(routes), NOW)
        self.assertEqual(kr.problems(rep), [])
        verdict = {r["label"]: kr.repo_verdict(r) for r in rep["repos"]}
        self.assertEqual(verdict["tool"], "OK")
        self.assertEqual(verdict["wealth"], "OK")
        self.assertEqual(verdict["hub"], "OK")

    def test_own_summary_alert_issue_ignored_other_alert_counted(self):
        routes = healthy_routes()
        routes[f"/repos/{kr.OWN_REPO}/issues"] = [{"number": 3, "title": kr.ALERT_TITLE}]
        rep = kr.collect(FakeGH(routes), NOW)
        self.assertEqual(kr.problems(rep), [])
        verdict = {r["label"]: kr.repo_verdict(r) for r in rep["repos"]}
        self.assertEqual(verdict["wealth"], "OK")
        routes[f"/repos/{kr.OWN_REPO}/issues"] = [
            {"number": 3, "title": kr.ALERT_TITLE},
            {"number": 9, "title": "other alert"},
        ]
        rep2 = kr.collect(FakeGH(routes), NOW)
        self.assertIn("wealth: autopilot-alert issue open (1)", kr.problems(rep2))
        verdict2 = {r["label"]: kr.repo_verdict(r) for r in rep2["repos"]}
        self.assertEqual(verdict2["wealth"], "FAIL")


class TestWeeklyFailureSummary(unittest.TestCase):
    def test_aggregates_last_7_days_excluding_cancelled_and_old(self):
        routes = healthy_routes()
        repo = "dream8837z/pseo-revenue-autopilot"
        wf = "daily-pseo-deploy.yml"
        routes[f"/repos/{repo}/actions/workflows/{wf}/runs"] = {"workflow_runs": [
            run_obj(501, wf, "success", updated="2026-12-03T06:00:00Z"),
            run_obj(502, wf, "failure", updated="2026-12-02T06:00:00Z"),
            run_obj(503, wf, "timed_out", updated="2026-12-01T06:00:00Z"),
            run_obj(504, wf, "cancelled", updated="2026-12-01T05:00:00Z"),
            run_obj(505, wf, "success", updated="2026-11-20T06:00:00Z"),  # outside 7 days
        ]}
        routes[f"/repos/{repo}/actions/runs/501/jobs"] = {"jobs": [{"id": 501}]}
        routes[f"/repos/{repo}/check-runs/501/annotations"] = []
        rep = kr.collect(FakeGH(routes), NOW)
        weekly = rep["weekly"]
        # 11 other monitored workflows contribute 1 success each.
        self.assertEqual((weekly["success"], weekly["failure"], weekly["other"]), (12, 2, 1))
        self.assertEqual(weekly["decided"], 14)
        self.assertAlmostEqual(weekly["failure_rate"], 2 / 14)
        self.assertEqual(weekly["unknown_workflows"], 0)
        summary = kr.render_summary(rep, [])
        self.assertIn("최근 7일 워크플로 실패율", summary)
        # NOW is a Thursday (KST): no weekly line in the daily Kakao message.
        self.assertNotIn("주간(7일)", kr.render_kakao(rep, 0))

    def test_monday_kakao_includes_weekly_and_api_failure_is_unknown(self):
        monday = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)  # Monday 18:30 KST
        rep = kr.collect(FakeGH(healthy_routes()), monday)
        self.assertTrue(rep["weekly"]["is_monday_kst"])
        self.assertIn("주간(7일) 실패 0/12 (0%)", kr.render_kakao(rep, 0))
        rep_unknown = kr.collect(FakeGH({}), monday)
        self.assertIsNone(rep_unknown["weekly"]["failure_rate"])
        self.assertEqual(rep_unknown["weekly"]["unknown_workflows"],
                         sum(len(wfs) for _l, _r, wfs in kr.MONITORED))
        self.assertIn("주간(7일) 실패 -", kr.render_kakao(rep_unknown, 0))


class TestWorkflowYaml(unittest.TestCase):
    def setUp(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        self.wf_text = (ROOT / ".github/workflows/daily-kakao-report.yml").read_text(encoding="utf-8")
        self.wf = yaml.safe_load(self.wf_text)

    def test_single_step_owns_pat_and_pinned_checkout_only(self):
        job = self.wf["jobs"]["send-kakao-report"]
        steps = job["steps"]
        pat_steps = [s for s in steps if "GH_SECRETS_PAT" in str(s)]
        self.assertEqual(len(pat_steps), 1)
        self.assertEqual(self.wf_text.count("secrets.GH_SECRETS_PAT"), 1)
        uses = [s["uses"] for s in steps if "uses" in s]
        self.assertEqual(len(uses), 1)
        self.assertRegex(uses[0], r"^actions/checkout@[0-9a-f]{40}$")
        self.assertEqual(job["environment"], "secrets-rotation")
        self.assertIn("timeout-minutes", job)
        self.assertIn("permissions", self.wf)
        self.assertEqual(self.wf["concurrency"]["group"], "${{ github.workflow }}")
        kakao_steps = [s for s in steps if "KAKAO_REFRESH_TOKEN" in str(s.get("env", {}))]
        self.assertEqual(kakao_steps, pat_steps)

    def test_no_or_true_and_no_direct_input_interpolation(self):
        for wf in (ROOT / ".github/workflows").glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"(push|pull|commit|git add|cp|mv|rsync).*\|\| true", text), wf.name)
        for step in self.wf["jobs"]["send-kakao-report"]["steps"]:
            self.assertNotIn("${{ inputs.", str(step.get("run", "")))
            self.assertNotIn("${{ github.event.", str(step.get("run", "")))


if __name__ == "__main__":
    unittest.main()
