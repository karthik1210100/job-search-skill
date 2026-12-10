import unittest
from pathlib import Path

from helpers import FIXTURES, run, tmpdir
import claim_check


def by_check(res):
    out = {}
    for f in res["findings"]:
        out.setdefault(f["check"], []).append(f)
    return out


class ClaimCheck(unittest.TestCase):
    def run_bad(self):
        return claim_check.run(str(FIXTURES / "tailored-bad.md"), [str(FIXTURES / "resume.md")],
                               retracted=str(FIXTURES / "retracted.md"))

    def test_invented_numbers_skills_dates_and_retracted_claims_are_errors(self):
        c = by_check(self.run_bad())
        self.assertEqual({f["claim"] for f in c["number"]}, {"6", "75%", "30%"})
        self.assertEqual({f["claim"] for f in c["skill"]}, {"Kubernetes", "Kafka", "Datadog"})
        self.assertEqual([f["claim"] for f in c["dates"]], ["Mar 2023 - Present"])
        self.assertEqual(len(c["retracted"]), 1)

    def test_use_is_not_authorship_and_new_names_are_warnings(self):
        c = by_check(self.run_bad())
        self.assertEqual([f["claim"] for f in c["authorship"]], ["Jenkins"])
        self.assertEqual([f["claim"] for f in c["name"]], ["Kestrel Analytics"])
        self.assertTrue(all(f["severity"] == "warn" for f in c["authorship"] + c["name"]))

    def test_honest_rewording_is_traceable(self):
        res = claim_check.run(str(FIXTURES / "tailored-good.md"), [str(FIXTURES / "resume.md")])
        self.assertEqual(res["findings"], [], res["findings"])

    def test_number_words_and_allowed_names(self):
        with tmpdir() as d:
            src, draft = f"{d}/src.md", f"{d}/draft.md"
            Path(src).write_text("Mentored three junior engineers at Paylane.\n")
            Path(draft).write_text("Dear Hiring Team at Northwind Labs,\nI mentored 3 junior engineers at Paylane.\n")
            res = claim_check.run(draft, [src], allow="Northwind Labs")
            self.assertEqual(res["errors"], 0, res["findings"])
            self.assertEqual(res["warnings"], 0, res["findings"])

    def test_exit_codes(self):
        self.assertEqual(run("claim_check.py", FIXTURES / "tailored-bad.md", "--source", FIXTURES / "resume.md")[0], 1)
        self.assertEqual(run("claim_check.py", FIXTURES / "tailored-good.md", "--source", FIXTURES / "resume.md")[0], 0)
        code, _, err = run("claim_check.py", FIXTURES / "tailored-good.md")
        self.assertEqual(code, 2)
        self.assertIn("--source", err)


if __name__ == "__main__":
    unittest.main()
