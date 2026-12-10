import csv
import json
import unittest
from pathlib import Path

from helpers import run, tmpdir


class Tracker(unittest.TestCase):
    def setUp(self):
        self._d = tmpdir()
        self.d = Path(self._d.name)
        run("tracker.py", "--today", "2026-12-01", "init", cwd=self.d, check=0)

    def tearDown(self):
        self._d.cleanup()

    def t(self, *args, today="2026-12-01", check=0):
        return run("tracker.py", "--today", today, *args, cwd=self.d, check=check)

    def data(self):
        return json.loads((self.d / "tracker.json").read_text())

    def test_init_creates_workspace_without_overwriting(self):
        for rel in ("tracker.json", "profile/evidence.md", "profile/preferences.json", "targets.json", ".gitignore"):
            self.assertTrue((self.d / rel).exists(), rel)
        (self.d / "profile/evidence.md").write_text("mine")
        self.t("init")
        self.assertEqual((self.d / "profile/evidence.md").read_text(), "mine")

    def test_add_dedupes_by_url_and_company_role(self):
        self.t("add", "--company", "Northwind Labs", "--role", "Senior Backend Engineer", "--url", "https://jobs.lever.co/nw/1?src=x")
        code, _, err = self.t("add", "--company", "X", "--role", "Y", "--url", "https://jobs.lever.co/nw/1/", check=2)
        self.assertIn("same URL", err)
        self.t("add", "--company", "northwind labs", "--role", "senior backend engineer", check=2)
        self.t("add", "--company", "Northwind Labs", "--role", "Senior Backend Engineer", "--allow-duplicate")
        ids = [a["id"] for a in self.data()["applications"]]
        self.assertEqual(ids, ["northwind-labs-senior-backend-engineer", "northwind-labs-senior-backend-engineer-2"])

    def test_status_flow_history_and_follow_up(self):
        self.t("add", "--company", "Acme", "--role", "Backend Engineer")
        self.t("update", "acme", "--status", "applied", "--note", "via referral", today="2026-12-02")
        app = self.data()["applications"][0]
        self.assertEqual(app["applied_on"], "2026-12-02")
        self.assertEqual(app["next_action_due"], "2026-12-09")
        self.assertEqual([e["to"] for e in app["events"] if e["type"] == "status"], ["discovered", "applied"])
        _, err_out, err = self.t("update", "acme", "--status", "discovered", check=2)
        self.assertIn("--force", err)
        self.t("update", "acme", "--status", "skipped", check=2)  # after applying, it is withdrawn, not skipped
        self.t("update", "acme", "--status", "Phone Screen", today="2026-12-05")  # aliases accepted
        self.assertEqual(self.data()["applications"][0]["status"], "screening")

    def test_due_finds_follow_ups_thank_yous_prep_and_stale(self):
        self.t("add", "--company", "Acme", "--role", "Backend Engineer", "--status", "applied")
        self.t("add", "--company", "Beta", "--role", "Engineer", "--status", "screening")
        self.t("log", "beta", "--type", "interview", "--date", "2026-12-08", "--detail", "tech screen")
        self.t("log", "beta", "--type", "interview", "--date", "2026-12-11", "--detail", "onsite")
        self.t("add", "--company", "Gamma", "--role", "Engineer")
        _, out, _ = self.t("--json", "due", today="2026-12-10")
        kinds = {(i["id"].split("-")[0], i["kind"]) for i in json.loads(out)["due"]}
        self.assertIn(("acme", "next-action"), kinds)       # follow-up scheduled when applied
        self.assertIn(("beta", "thank-you"), kinds)          # interview on the 8th, no thank-you logged
        self.assertIn(("beta", "interview-prep"), kinds)     # onsite tomorrow
        self.assertIn(("gamma", "stale"), kinds)
        self.t("log", "beta", "--type", "thank-you", "--detail", "sent", today="2026-12-10")
        _, out, _ = self.t("--json", "due", today="2026-12-10")
        self.assertNotIn(("beta", "thank-you"), {(i["id"].split("-")[0], i["kind"]) for i in json.loads(out)["due"]})

    def test_stats_measure_the_funnel_by_source(self):
        self.t("add", "--company", "A", "--role", "R", "--source", "referral", "--status", "applied")
        self.t("add", "--company", "B", "--role", "R", "--source", "cold", "--status", "applied")
        self.t("update", "a-r", "--status", "interviewing", today="2026-12-04")
        self.t("update", "b-r", "--status", "rejected", today="2026-12-09")
        _, out, _ = self.t("--json", "stats", today="2026-12-10")
        s = json.loads(out)["stats"]
        self.assertEqual(s["applied"], 2)
        self.assertEqual(s["interview_rate"], "50% (1/2)")
        self.assertEqual(s["by_source"]["referral"]["interviews"], 1)
        self.assertEqual(s["median_days_to_first_response"], 5.5)

    def test_import_is_a_dry_run_until_commit_and_export_round_trips(self):
        src = self.d / "old.csv"
        with open(src, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["Company", "Job Title", "Stage", "Date Applied", "Link"])
            w.writerow(["Initech", "Analyst", "Phone screen", "2026-11-20", "https://x.test/1"])
            w.writerow(["Hooli", "Engineer", "Wishlist", "", ""])
        _, out, _ = self.t("import", str(src))
        self.assertIn("Dry run", out)
        self.assertEqual(self.data()["applications"], [])
        self.t("import", str(src), "--commit")
        st = {a["company"]: a["status"] for a in self.data()["applications"]}
        self.assertEqual(st, {"Initech": "screening", "Hooli": "discovered"})
        _, out, _ = self.t("export", "--format", "csv")
        self.assertIn("Initech", out)

    def test_corrupt_file_reports_backup_and_remove_needs_yes(self):
        self.t("add", "--company", "A", "--role", "R")
        self.t("add", "--company", "B", "--role", "R")
        self.assertTrue((self.d / "tracker.json.bak").exists())
        self.t("remove", "a-r", check=2)
        self.t("remove", "a-r", "--yes")
        (self.d / "tracker.json").write_text("{broken")
        _, _, err = self.t("list", check=2)
        self.assertIn("backup", err)

    def test_finds_tracker_from_a_subfolder(self):
        self.t("add", "--company", "A", "--role", "R")
        sub = self.d / "applications" / "a-r"
        sub.mkdir(parents=True)
        _, out, _ = run("tracker.py", "list", cwd=sub, check=0)
        self.assertIn("a-r", out)


if __name__ == "__main__":
    unittest.main()
