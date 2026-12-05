"""Dynamic field evaluation ({PAGE}, {NUMPAGES}, {DATE}, {WORDS}) and Table of Contents."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.document_model import DocumentModel
    from layout.paginator import DocumentLayout


def evaluate_field_tokens(
    template: str,
    *,
    page_num: int = 1,
    total_pages: int = 1,
    word_count: int = 0,
    title: str = "Untitled",
    now: datetime | None = None,
) -> str:
    """Expand Word-style brace field tokens in headers, footers, or inserted templates."""
    if "{" not in template:
        return template
    dt = now or datetime.now()
    replacements = {
        "{PAGE}": str(page_num),
        "{NUMPAGES}": str(total_pages),
        "{WORDS}": str(word_count),
        "{DATE}": dt.strftime("%B %d, %Y"),
        "{TIME}": dt.strftime("%H:%M"),
        "{TITLE}": title,
    }
    out = template
    for token, value in replacements.items():
        if token in out:
            out = out.replace(token, value)
    return out


def build_table_of_contents(doc: DocumentModel, layout: DocumentLayout) -> str:
    """Build a formatted Table of Contents from Heading1..Heading3 and their layout pages."""
    heading_levels = {"Heading1": 0, "Heading2": 1, "Heading3": 2}
    para_to_page: dict[int, int] = {}
    for page in layout.pages:
        for line in page.lines:
            if line.para_idx not in para_to_page:
                para_to_page[line.para_idx] = page.page_index + 1

    entries: list[str] = []
    for p_idx, (p_start, p_end, meta) in enumerate(doc.paragraph_ranges()):
        level = heading_levels.get(meta.style_id)
        if level is None:
            continue
        heading_text = doc.get_text(p_start, p_end).strip()
        if not heading_text:
            continue
        page_num = para_to_page.get(p_idx, 1)
        indent = "  " * level
        entries.append(f"{indent}{heading_text}\tPage {page_num}")

    if not entries:
        return "Table of Contents\n(No Heading 1–3 paragraphs found)"
    return "Table of Contents\n" + "\n".join(entries)
