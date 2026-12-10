import copy
import json
import unittest

from helpers import FIXTURES, run, tmpdir
import fit_score
from common import InputError

BASE = json.loads((FIXTURES / "fit.json").read_text())


class FitScore(unittest.TestCase):
    def test_sample_job_is_a_capped_stretch(self):
        res = fit_score.score(copy.deepcopy(BASE))
        self.assertEqual(res["tier"], "C")
        self.assertEqual(res["decision"], "stretch")
        self.assertEqual(res["must_missing"], ["Operating services on Kubernetes"])
        self.assertIn("compensation", res["unknown_dimensions"])

    def test_met_without_evidence_counts_as_unknown(self):
        fit = copy.deepcopy(BASE)
        fit["requirements"][1]["evidence"] = ""
        res = fit_score.score(fit)
        row = next(r for r in res["requirements"] if r["requirement"] == "Python and PostgreSQL")
        self.assertEqual(row["status"], "unknown")
        self.assertLess(res["score"], fit_score.score(copy.deepcopy(BASE))["score"])
        self.assertTrue(any("no evidence" in n for n in res["notes"]))

    def test_hard_conflict_means_skip_and_unclear_means_hold(self):
        fit = copy.deepcopy(BASE)
        fit["constraints"][1]["status"] = "conflicts"
        self.assertEqual(fit_score.score(fit)["decision"], "skip")
        fit["constraints"][1]["status"] = "unclear"
        self.assertEqual(fit_score.score(fit)["decision"], "hold")
        fit["constraints"][1]["hard"] = False
        self.assertEqual(fit_score.score(fit)["decision"], "stretch")

    def test_one_missing_must_have_caps_at_b(self):
        fit = copy.deepcopy(BASE)
        for r in fit["requirements"]:
            r["status"], r["evidence"] = "met", "resume.md"
        fit["requirements"][2]["status"], fit["requirements"][2]["evidence"] = "missing", ""
        for d in fit["dimensions"].values():
            d["score"] = 5
        res = fit_score.score(fit)
        self.assertEqual(res["tier"], "B")
        self.assertGreaterEqual(res["score"], 80)

    def test_preferences_weights_and_validation(self):
        res = fit_score.score(copy.deepcopy(BASE), {"weights": {"requirements": 1.0, "role_match": 0, "level": 0,
                                                                "location": 0, "growth": 0}})
        self.assertEqual(res["score"], res["parts"]["requirements"])
        bad = copy.deepcopy(BASE)
        bad["requirements"][0]["status"] = "kinda"
        with self.assertRaises(InputError):
            fit_score.score(bad)

    def test_cli_template_round_trips(self):
        code, out, _ = run("fit_score.py", "--template", check=0)
        self.assertIn("requirements", json.loads(out))
        self.assertEqual(run("fit_score.py", FIXTURES / "fit.json")[0], 0)


if __name__ == "__main__":
    unittest.main()
