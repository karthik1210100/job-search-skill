import unittest

from helpers import FIXTURES, make_docx, p, run, tmpdir
import ats_check


def checks(res):
    return {f["check"]: f["severity"] for f in res["findings"]}


class Markdown(unittest.TestCase):
    def test_clean_resume_is_parse_ready(self):
        res = ats_check.check(str(FIXTURES / "resume.md"))
        self.assertEqual(res["counts"]["critical"], 0, res["findings"])

    def test_risky_resume_flags_layout_and_basics(self):
        res = ats_check.check(str(FIXTURES / "resume-risky.md"))
        c = checks(res)
        self.assertEqual(c["tables"], "critical")
        self.assertEqual(c["heading-experience"], "critical")
        for name in ("icons", "bullet-glyphs", "date-format", "name-first"):
            self.assertIn(name, c)
        self.assertEqual(res["verdict"], "fix before sending")

    def test_exit_code_reflects_critical(self):
        self.assertEqual(run("ats_check.py", FIXTURES / "resume.md")[0], 0)
        self.assertEqual(run("ats_check.py", FIXTURES / "resume-risky.md")[0], 1)


class Docx(unittest.TestCase):
    BASIC = (p("Sam Rivera") + p("sam@example.com +91 98765 43210 Pune, India") + p("Experience", style="Heading1")
             + p("Engineer, Acme, Jan 2020 - Present") + p("Education", style="Heading1") + p("B.E. 2016 - 2020")
             + p("Skills", bold=True) + p("Python"))

    def test_plain_docx_passes_and_headings_come_from_styles(self):
        with tmpdir() as d:
            res = ats_check.check(str(make_docx(f"{d}/Sam-Rivera-Resume.docx", self.BASIC)))
            self.assertEqual(res["counts"]["critical"], 0, res["findings"])

    def test_tables_text_boxes_columns_hidden_text(self):
        body = (self.BASIC + "<w:tbl><w:tr><w:tc>" + p("Python") + "</w:tc></w:tr></w:tbl>"
                + '<w:p><w:r><w:txbxContent>' + p("boxed") + "</w:txbxContent></w:r></w:p>"
                + '<w:p><w:r><w:rPr><w:color w:val="FFFFFF"/></w:rPr><w:t>kubernetes kafka</w:t></w:r></w:p>'
                + '<w:sectPr><w:cols w:num="2"/></w:sectPr>')
        with tmpdir() as d:
            c = checks(ats_check.check(str(make_docx(f"{d}/r.docx", body))))
        for name in ("tables", "text-boxes", "columns", "hidden-text"):
            self.assertEqual(c.get(name), "critical", name)

    def test_contact_in_header_is_critical(self):
        with tmpdir() as d:
            path = make_docx(f"{d}/r.docx", self.BASIC, header_xml=p("sam@example.com"))
            self.assertEqual(checks(ats_check.check(str(path))).get("header-footer"), "critical")


if __name__ == "__main__":
    unittest.main()
