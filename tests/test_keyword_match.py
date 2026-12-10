import unittest
from pathlib import Path

from helpers import FIXTURES, run, tmpdir
import keyword_match as km
from common import load_taxonomy, term_pattern


class TermMatching(unittest.TestCase):
    def test_symbols_and_word_boundaries(self):
        self.assertIsNone(term_pattern("Java").search("JavaScript and TypeScript"))
        self.assertIsNone(term_pattern("C", case_sensitive=True).search("C++ and C# only"))
        self.assertIsNone(term_pattern("C", case_sensitive=True).search("presented to the C-suite"))
        self.assertIsNotNone(term_pattern("C", case_sensitive=True).search("embedded C, Rust"))
        self.assertIsNone(term_pattern("Node", case_sensitive=True).search("Node.js services"))
        self.assertIsNotNone(term_pattern("CI/CD").search("built CI/CD pipelines"))
        self.assertIsNotNone(term_pattern("API").search("public APIs"))

    def test_case_sensitive_names_skip_ordinary_words(self):
        terms = {t.name: t for t in load_taxonomy()}
        self.assertIsNone(terms["Go"].search("go-to-market plan, ready to go"))
        self.assertIsNotNone(terms["Go"].search("services in Go and Python"))
        self.assertIsNone(terms["machine learning"].search("dosage of 5 ml"))
        self.assertIsNotNone(terms["Kubernetes"].search("ran k8s clusters"))
        # a company that builds pricing software is not asking for pricing strategy
        self.assertIsNone(terms["pricing strategy"].search("Corvid builds pricing and tracking software"))

    def test_taxonomy_is_consistent(self):
        terms = load_taxonomy()
        names = [t.name.lower() for t in terms]
        self.assertEqual(len(names), len(set(names)), "duplicate taxonomy names")
        for t in terms:
            for target in t.implies:
                self.assertIn(target.lower(), names, f"{t.name} implies unknown term {target}")


class Coverage(unittest.TestCase):
    def setUp(self):
        self.res = km.analyse(str(FIXTURES / "resume.md"), str(FIXTURES / "job.md"), company="Northwind Labs")
        self.by = {r["term"]: r for r in self.res["terms"]}

    def test_required_and_preferred_come_from_the_posting_sections(self):
        self.assertEqual(self.by["Kubernetes"]["importance"], "required")
        self.assertEqual(self.by["Terraform"]["importance"], "preferred")
        self.assertNotIn("401(k)", " ".join(self.by))  # benefits are not requirements

    def test_statuses_cite_evidence(self):
        self.assertEqual(self.by["PostgreSQL"]["status"], "matched")
        self.assertTrue(self.by["PostgreSQL"]["evidence"]["text"])
        self.assertEqual(self.by["Kubernetes"]["status"], "missing")
        self.assertIsNone(self.by["Kubernetes"]["evidence"])
        self.assertEqual(self.by["CI/CD"]["status"], "partial")
        self.assertEqual(self.by["CI/CD"]["via"], "Jenkins")

    def test_coverage_formula_is_printed_and_correct(self):
        c = self.res["coverage_required"]
        self.assertAlmostEqual(c["percent"], round(100 * (c["matched"] + 0.5 * c["partial"]) / c["terms"], 1))
        self.assertIn("0.5 x", c["formula"])

    def test_company_intro_is_context_and_knockouts_are_listed(self):
        self.assertTrue(any("authorized to work" in k for k in self.res["knockout_lines"]))
        self.assertTrue(any("5+ years" in k for k in self.res["knockout_lines"]))

    def test_posting_without_headings_still_counts_every_line(self):
        with tmpdir() as d:
            job = f"{d}/job.txt"
            Path(job).write_text("We need a Python developer with Docker. Kafka is a plus.\n")
            res = km.analyse(str(FIXTURES / "resume.md"), job)
            by = {r["term"]: r for r in res["terms"]}
            self.assertEqual(by["Python"]["importance"], "required")
            self.assertEqual(by["Kafka"]["importance"], "preferred")

    def test_all_caps_list_items_are_requirements_not_headings(self):
        rows = km.classify_lines("## Requirements\n- AWS (EC2, S3)\n- Celery and Redis\n")
        lines = {r["text"]: r for r in rows if r["kind"] == "line"}
        self.assertEqual(lines["AWS (EC2, S3)"]["importance"], "required")
        found = km.extract_terms(rows, load_taxonomy(), None)
        for name in ("AWS", "EC2", "S3", "Celery", "Redis"):
            self.assertEqual(found[name]["importance"], "required", name)

    def test_cli_json_and_missing_file(self):
        code, out, _ = run("keyword_match.py", FIXTURES / "resume.md", FIXTURES / "job.md", "--json", check=0)
        self.assertIn('"coverage_required"', out)
        code, _, err = run("keyword_match.py", FIXTURES / "nope.md", FIXTURES / "job.md")
        self.assertEqual(code, 2)
        self.assertIn("file not found", err)


if __name__ == "__main__":
    unittest.main()
