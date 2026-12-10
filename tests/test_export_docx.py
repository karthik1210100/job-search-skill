import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from helpers import FIXTURES, run, tmpdir
import ats_check
import export_docx


class ExportDocx(unittest.TestCase):
    def test_export_is_valid_and_parse_ready(self):
        with tmpdir() as d:
            out = Path(d) / "Sam-Rivera-Resume.docx"
            export_docx.build(FIXTURES / "resume.md", out)
            with zipfile.ZipFile(out) as z:
                for name in z.namelist():
                    ElementTree.fromstring(z.read(name))  # every part is well-formed XML
                doc = z.read("word/document.xml").decode()
            self.assertNotIn("<w:tbl", doc)
            self.assertIn('w:numId w:val="1"', doc)        # real bullets
            self.assertIn('w:val="Heading1"', doc)
            res = ats_check.check(str(out))
            self.assertEqual(res["counts"]["critical"], 0, res["findings"])
            self.assertIn("1.2M requests a day", ats_check.read_text(out))

    def test_inline_markup_links_and_tables(self):
        xml = export_docx.runs("**Engineer** at [Acme](https://acme.test) *2024*")
        self.assertIn("<w:b/>", xml)
        self.assertIn("<w:i/>", xml)
        self.assertIn("Acme (https://acme.test)", xml)
        with self.assertRaises(ValueError):
            export_docx.convert("| a | b |\n|---|---|")

    def test_cli_default_name(self):
        with tmpdir() as d:
            src = Path(d) / "resume.md"
            src.write_text((FIXTURES / "resume.md").read_text())
            code, out, _ = run("export_docx.py", src)
            self.assertEqual(code, 0)
            self.assertTrue((Path(d) / "Sam-Rivera-Resume.docx").exists())


if __name__ == "__main__":
    unittest.main()
