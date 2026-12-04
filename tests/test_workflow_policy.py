"""§7.4 / §7.6 / L-19 workflow policy: kill switch on every job, own concurrency group, timeout <= 90.

Parses the workflow text directly (no PyYAML) so the check runs under any CI interpreter.
"""
import re
import unittest
from pathlib import Path

WF_DIR = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PAUSED = "vars.AUTOPILOT_PAUSED != 'true'"


def workflows():
    return sorted(WF_DIR.glob("*.yml"))


def top_block(text, key):
    """Lines of a top-level mapping block (`key:` at column 0) up to the next top-level key."""
    out, inside = [], False
    for line in text.splitlines():
        if re.match(rf"^{key}:\s*$", line):
            inside = True
            continue
        if inside:
            if line and not line[0].isspace() and not line.startswith("#"):
                break
            out.append(line)
    return out


def jobs(text):
    """{job_id: [job body lines]} for the top-level `jobs:` block (job ids at 2-space indent)."""
    result, current = {}, None
    for line in top_block(text, "jobs"):
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            current = m.group(1)
            result[current] = []
        elif current is not None:
            result[current].append(line)
    return result


def job_key(body, key):
    for line in body:
        m = re.match(rf"^    {re.escape(key)}:\s*(.*?)\s*$", line)
        if m:
            return m.group(1)
    return None


class TestWorkflowPolicy(unittest.TestCase):
    def test_workflows_exist(self):
        names = {p.name for p in workflows()}
        self.assertIn("daily-microsaas-deploy.yml", names)
        self.assertIn("daily-kakao-report.yml", names)

    def test_every_job_has_kill_switch(self):
        for wf in workflows():
            js = jobs(wf.read_text(encoding="utf-8"))
            self.assertTrue(js, wf.name)
            for job_id, body in js.items():
                cond = job_key(body, "if")
                self.assertIsNotNone(cond, f"{wf.name}:{job_id} has no if:")
                self.assertIn(PAUSED, cond, f"{wf.name}:{job_id}")
                # combined with any other condition only through &&
                self.assertNotIn("||", cond, f"{wf.name}:{job_id}")

    def test_own_concurrency_group(self):
        for wf in workflows():
            block = "\n".join(top_block(wf.read_text(encoding="utf-8"), "concurrency"))
            self.assertRegex(block, r"(?m)^  group: \$\{\{ github\.workflow \}\}\s*$", wf.name)
            self.assertRegex(block, r"(?m)^  cancel-in-progress: false\s*$", wf.name)

    def test_timeouts_at_most_90(self):
        for wf in workflows():
            for job_id, body in jobs(wf.read_text(encoding="utf-8")).items():
                t = job_key(body, "timeout-minutes")
                self.assertIsNotNone(t, f"{wf.name}:{job_id} has no timeout-minutes")
                self.assertLessEqual(int(t), 90, f"{wf.name}:{job_id}")

    def test_parser_sees_both_deploy_jobs(self):
        js = jobs((WF_DIR / "daily-microsaas-deploy.yml").read_text(encoding="utf-8"))
        self.assertEqual(set(js), {"build-and-audit", "deploy-pages"})

    def test_kakao_safe_push_drop_counter_cache(self):
        """§7.2 ⑤: restore before the safe_push step, save with if: always(), same key, workflow-own prefix."""
        text = (WF_DIR / "daily-kakao-report.yml").read_text(encoding="utf-8")
        key = "key: ygg-drops-daily-kakao-report-${{ github.run_id }}"
        restore = text.index("uses: actions/cache/restore@")
        commit = text.index("- name: Commit Kakao sent ledger (safe_push)")
        save = text.index("uses: actions/cache/save@")
        self.assertLess(restore, commit)
        self.assertLess(commit, save)
        self.assertEqual(text.count(key), 2)
        self.assertIn("restore-keys: |\n            ygg-drops-daily-kakao-report-\n", text)
        self.assertRegex(text[commit:save], r"SAFE_PUSH_DROPS_FILE: \$\{\{ runner\.temp \}\}/ygg-drops/count")
        self.assertIn("bash scripts/safe_push.sh", text[commit:save])
        self.assertRegex(text[text.rindex("- name: Save safe_push drop counter"):save], r"if: always\(\)")
        self.assertEqual(text.count("${{ runner.temp }}/ygg-drops\n"), 2)

    def test_no_combined_cache_action_and_repo_own_prefix(self):
        for wf in workflows():
            text = wf.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"uses: actions/cache@", wf.name)   # restore/save split only
            self.assertNotIn("pseo-hashes", text, wf.name)                 # sibling repo's prefix
        text = (WF_DIR / "daily-microsaas-deploy.yml").read_text(encoding="utf-8")
        restore = text.index("uses: actions/cache/restore@v4")
        build = text.index("run: python3 -m microsaas_engine run")
        save = text.index("uses: actions/cache/save@v4")
        self.assertLess(restore, build)
        self.assertLess(build, save)
        self.assertEqual(text.count("key: microsaas-hashes-${{ github.run_id }}"), 2)
        self.assertIn("restore-keys: microsaas-hashes-", text)
        self.assertEqual(text.count("path: data/page_hashes.json"), 2)


if __name__ == "__main__":
    unittest.main()
