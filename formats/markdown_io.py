"""Markdown (.md) importer and exporter mapping headings, quotes, lists, and inline styles."""

from __future__ import annotations

import re

from core.document_model import DocumentModel, ParagraphMeta, RunSpan, Selection
from core.piece_table import PieceTable
from core.properties import CharProps, ParaProps

_INLINE_RE = re.compile(
    r"(\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|`[^`]+`|\*[^*]+\*|_[^_]+_)"
)


def _parse_inline_markdown(line: str) -> list[tuple[str, str | None, CharProps]]:
    """Split a Markdown line into (plain_text, char_style_id, direct_char) chunks."""
    out: list[tuple[str, str | None, CharProps]] = []
    pos = 0
    for m in _INLINE_RE.finditer(line):
        if m.start() > pos:
            out.append((line[pos : m.start()], None, CharProps()))
        tok = m.group(0)
        if tok.startswith("**") or tok.startswith("__"):
            out.append((tok[2:-2], None, CharProps(bold=True)))
        elif tok.startswith("~~"):
            out.append((tok[2:-2], None, CharProps(strikethrough=True)))
        elif tok.startswith("`"):
            out.append((tok[1:-1], "Code", CharProps()))
        elif tok.startswith("*") or tok.startswith("_"):
            out.append((tok[1:-1], None, CharProps(italic=True)))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], None, CharProps()))
    return out or [("", None, CharProps())]


def read_markdown(path: str) -> DocumentModel:
    """Parse a UTF-8 Markdown file into a styled DocumentModel."""
    with open(path, "r", encoding="utf-8-sig") as fh:
        raw_lines = fh.read().replace("\r\n", "\n").replace("\r", "\n").split("\n")

    paragraphs: list[ParagraphMeta] = []
    runs: list[RunSpan] = []
    text_parts: list[str] = []
    cp = 0
    in_code_block = False

    for idx, line in enumerate(raw_lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue

        style_id = "Normal"
        p_props = ParaProps()
        content = line

        if in_code_block:
            chunks = [(line, "Code", CharProps())] if line else [("", None, CharProps())]
        else:
            if line.startswith("### "):
                style_id = "Heading3"
                content = line[4:]
            elif line.startswith("## "):
                style_id = "Heading2"
                content = line[3:]
            elif line.startswith("# "):
                style_id = "Heading1"
                content = line[2:]
            elif line.startswith("> "):
                style_id = "Quote"
                content = line[2:]
            elif re.match(r"^\s*[-*+]\s+", line):
                m_b = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
                assert m_b is not None
                lvl = min(3, len(m_b.group(1)) // 2)
                p_props = ParaProps(list_type="bullet", list_level=lvl)
                content = m_b.group(2)
            elif re.match(r"^\s*\d+[.)]\s+", line):
                m_n = re.match(r"^(\s*)\d+[.)]\s+(.*)$", line)
                assert m_n is not None
                lvl = min(3, len(m_n.group(1)) // 2)
                p_props = ParaProps(list_type="number", list_level=lvl)
                content = m_n.group(2)

            chunks = _parse_inline_markdown(content)

        paragraphs.append(ParagraphMeta(style_id=style_id, direct_para=p_props))
        p_buf: list[str] = []
        for chunk_txt, c_style, c_props in chunks:
            if not chunk_txt:
                continue
            s_cp = cp
            e_cp = cp + len(chunk_txt)
            if c_style is not None or not c_props.is_empty():
                runs.append(RunSpan(s_cp, e_cp, c_style, c_props))
            p_buf.append(chunk_txt)
            cp = e_cp

        text_parts.append("".join(p_buf))
        if idx < len(raw_lines) - 1:
            text_parts.append("\n")
            cp += 1

    # Remove trailing newline if last element was a closing code fence.
    joined = "".join(text_parts)
    if not paragraphs:
        paragraphs = [ParagraphMeta()]
    while len(paragraphs) > joined.count("\n") + 1:
        paragraphs.pop()

    doc = DocumentModel("")
    doc.piece_table = PieceTable(joined)
    doc.paragraphs = paragraphs
    doc.runs = runs
    doc.selection = Selection(0, 0)
    doc._normalize_runs()
    return doc


def write_markdown(doc: DocumentModel, path: str) -> None:
    """Export DocumentModel headings, quotes, lists, and inline styles to Markdown."""
    out_lines: list[str] = []
    list_num = 0
    for p_idx, (p_start, p_end, meta) in enumerate(doc.paragraph_ranges()):
        p_props = doc.resolved_para_props(p_idx)
        run_pieces: list[str] = []
        for _rs, _re, chunk, _resolved, c_style, d_char in doc.iter_paragraph_runs(p_idx):
            txt = chunk
            if c_style == "Code":
                txt = f"`{txt}`"
            else:
                if d_char.bold and d_char.italic:
                    txt = f"***{txt}***"
                elif d_char.bold:
                    txt = f"**{txt}**"
                elif d_char.italic:
                    txt = f"*{txt}*"
                if d_char.strikethrough:
                    txt = f"~~{txt}~~"
            run_pieces.append(txt)
        body = "".join(run_pieces)

        prefix = ""
        if meta.style_id in ("Title", "Heading1"):
            prefix = "# "
            list_num = 0
        elif meta.style_id in ("Subtitle", "Heading2"):
            prefix = "## "
            list_num = 0
        elif meta.style_id == "Heading3":
            prefix = "### "
            list_num = 0
        elif meta.style_id == "Quote":
            prefix = "> "
            list_num = 0
        elif p_props.list_type == "bullet":
            prefix = ("  " * (p_props.list_level or 0)) + "- "
            list_num = 0
        elif p_props.list_type == "number":
            list_num += 1
            prefix = ("  " * (p_props.list_level or 0)) + f"{list_num}. "
        else:
            list_num = 0

        out_lines.append(prefix + body)

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out_lines))
