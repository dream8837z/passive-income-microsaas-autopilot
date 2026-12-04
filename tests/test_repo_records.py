"""R-07 record (data/ad_removal_impact.md, plan §10 default) and the gitleaks allowlist (plan §7.3)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestAdRemovalImpact(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "data" / "ad_removal_impact.md").read_text(encoding="utf-8")

    def test_section10_default_recorded(self):
        self.assertIn("R-07", self.text)
        self.assertIn("needs_data", self.text)
        self.assertIn("비중을 0으로 기록하고 일괄 제거", self.text)
        self.assertIn("적용 안 함(데이터 대기)", self.text)
        self.assertRegex(self.text, r"(?m)^## 재심사$")

    def test_referenced_files_exist(self):
        for rel in re.findall(r"`((?:microsaas_engine|tests)/[\w./]+\.py)`", self.text):
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_no_unsourced_figures(self):
        # only the plan's R-07 thresholds and the 28-day window may appear as numbers
        nums = set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"R-07|U-4|§10", "", self.text)))
        self.assertLessEqual(nums, {"20", "80", "28", "2", "0"}, nums)


class TestGitleaksIgnore(unittest.TestCase):
    def test_single_fake_test_value_entry(self):
        lines = (ROOT / ".gitleaksignore").read_text(encoding="utf-8").splitlines()
        entries = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
        self.assertEqual(len(entries), 1)
        commit, path, rule, line = entries[0].split(":")
        self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertEqual((path, rule), ("tests/test_kakao_report.py", "generic-api-key"))
        src = (ROOT / path).read_text(encoding="utf-8").splitlines()[int(line) - 1]
        # the allowlisted line holds fake values only
        self.assertIn('"GH_SECRETS_PAT": ', src)
        self.assertIn("-secret-" + "999", src)   # the fake value (split so this file is not a finding)
        self.assertTrue(any("가짜" in ln for ln in lines if ln.startswith("#")))


if __name__ == "__main__":
    unittest.main()
