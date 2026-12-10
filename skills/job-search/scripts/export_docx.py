#!/usr/bin/env python3
"""Turn a markdown resume or cover letter into a plain, single-column .docx that every ATS parses.

The output has no tables, text boxes, columns, images, headers or footers: one column of real
paragraphs, real headings and real bullet lists, in a standard font. Word, Google Docs and
LibreOffice open it; save it as PDF from there if the employer asks for PDF.

Markdown it understands:
  # Name                         the name line (large, bold)
  ## Experience                  section headings
  ### Sub-heading                smaller headings
  **Title** · Company · Dates    bold and *italic* inline, [text](url) links as plain text
  - bullet                       bullet points
  plain lines                    paragraphs

Usage:
  export_docx.py resume.md [-o Firstname-Lastname-Resume.docx] [--paper a4|letter] [--font Calibri]
Standard library only.
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
PAPER = {"a4": (11906, 16838), "letter": (12240, 15840)}

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
</Relationships>"""


def styles_xml(font: str, size_pt: float) -> str:
    sz = int(size_pt * 2)
    f = escape(font, {'"': "&quot;"})
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {W}>
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/><w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="60" w:line="259" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:spacing w:after="40"/></w:pPr><w:rPr><w:b/><w:sz w:val="{sz + 12}"/><w:szCs w:val="{sz + 12}"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="200" w:after="60"/><w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="808080"/></w:pBdr><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:b/><w:caps/><w:sz w:val="{sz + 2}"/><w:szCs w:val="{sz + 2}"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/>
<w:pPr><w:spacing w:after="40"/><w:ind w:left="360" w:hanging="270"/></w:pPr></w:style>
</w:styles>"""


NUMBERING = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering {W}>
<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>
<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>
<w:pPr><w:ind w:left="360" w:hanging="270"/></w:pPr></w:lvl></w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>"""


def runs(text: str) -> str:
    """Inline markdown to runs: **bold**, *italic*, [text](url) as plain text."""
    def link(m):
        label, url = m.group(1), m.group(2)
        if url.startswith("mailto:") or url.rstrip("/") in (label.rstrip("/"), "https://" + label, "http://" + label):
            return label
        return f"{label} ({url})"
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, text)
    text = text.replace("`", "")
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_)", text):
        if not part:
            continue
        props = ""
        if (part.startswith("**") and part.endswith("**")) or (part.startswith("__") and part.endswith("__")):
            part, props = part[2:-2], "<w:b/>"
        elif len(part) > 2 and part[0] in "*_" and part[-1] == part[0]:
            part, props = part[1:-1], "<w:i/>"
        rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
        out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(part)}</w:t></w:r>')
    return "".join(out)


def paragraph(text: str, style: str | None = None, bullet: bool = False) -> str:
    ppr = ""
    if style or bullet:
        inner = f'<w:pStyle w:val="{style or "ListParagraph"}"/>'
        if bullet:
            inner += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
        ppr = f"<w:pPr>{inner}</w:pPr>"
    return f"<w:p>{ppr}{runs(text)}</w:p>"


def convert(md: str) -> tuple[list[str], str]:
    paras, name = [], ""
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip() or re.match(r"^\s*(-{3,}|\*{3,})\s*$", line) or line.strip().startswith("<!--"):
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level, text = len(m.group(1)), m.group(2).strip()
            if level == 1 and not name:
                name = re.sub(r"[*_`]", "", text)
                paras.append(paragraph(text, "Title"))
            else:
                paras.append(paragraph(text, "Heading1" if level <= 2 else "Heading2"))
            continue
        m = re.match(r"^\s*[-*+•]\s+(.*)$", line)
        if m:
            paras.append(paragraph(m.group(1).strip(), bullet=True))
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            raise ValueError("tables are not ATS-safe; rewrite the table as headings and bullets first")
        paras.append(paragraph(line.strip()))
    return paras, name


def build(md_path: Path, out_path: Path, paper: str = "a4", font: str = "Calibri", size: float = 10.5) -> Path:
    md = md_path.read_text(encoding="utf-8")
    md = re.sub(r"\A---\n.*?\n---\n", "", md, flags=re.S)  # drop YAML front matter
    paras, name = convert(md)
    w, h = PAPER[paper]
    margin = 1080  # 0.75 inch
    body = "".join(paras) + (f'<w:sectPr><w:pgSz w:w="{w}" w:h="{h}"/>'
                             f'<w:pgMar w:top="{margin}" w:right="{margin}" w:bottom="{margin}" w:left="{margin}" '
                             f'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>')
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {W}><w:body>{body}</w:body></w:document>'
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{escape(name + ' - Resume' if name else 'Resume')}</dc:title><dc:creator>{escape(name)}</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created></cp:coreProperties>')
    app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
           "<Application>job-search-skill</Application></Properties>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles_xml(font, size))
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
    return out_path


def default_name(md_path: Path) -> Path:
    first = next((ln for ln in md_path.read_text(encoding="utf-8").splitlines() if ln.startswith("# ")), "")
    name = re.sub(r"[^A-Za-z0-9]+", "-", re.sub(r"[*_`]", "", first[2:])).strip("-")
    kind = "Cover-Letter" if "letter" in md_path.stem.lower() else "Resume"
    return md_path.with_name(f"{name}-{kind}.docx" if name else md_path.stem + ".docx")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("markdown")
    ap.add_argument("-o", "--out")
    ap.add_argument("--paper", choices=sorted(PAPER), default="a4")
    ap.add_argument("--font", default="Calibri")
    ap.add_argument("--size", type=float, default=10.5, help="body font size in points (10-12)")
    args = ap.parse_args(argv)
    src = Path(args.markdown)
    if not src.exists():
        print(f"error: file not found: {src}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else default_name(src)
    try:
        build(src, out, args.paper, args.font, args.size)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {out}. Check it with: ats_check.py {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
