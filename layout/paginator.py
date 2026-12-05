"""Pagination engine: flows wrapped lines into pages with Word flow rules and hit-testing."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.document_model import DocumentModel
from core.fields import evaluate_field_tokens
from core.properties import ParaProps
from layout.line_breaker import LayoutLine, LayoutRun, break_paragraph
from layout.metrics import TextMeasurer


@dataclass
class LayoutPage:
    """Single paginated sheet with positioned LayoutLines and running header/footer."""

    page_index: int
    width: float
    height: float
    margin_top: float
    margin_bottom: float
    margin_left: float
    margin_right: float
    lines: list[LayoutLine] = field(default_factory=list)
    header_text: str = ""
    footer_text: str = ""


@dataclass
class _ParaBlock:
    para_idx: int
    para_props: ParaProps
    lines: list[LayoutLine]
    space_before: float
    space_after: float


class DocumentLayout:
    """Laid-out document pages plus coordinate <-> character position (cp) mapping."""

    def __init__(self, pages: list[LayoutPage], para_ranges: list[tuple[int, int]]) -> None:
        self.pages = pages
        self.para_ranges = para_ranges

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def _x_for_cp_in_line(self, line: LayoutLine, cp: int, measurer: TextMeasurer) -> float:
        if not line.runs:
            return line.x
        for run in line.runs:
            if cp <= run.start_cp:
                return run.x
            if run.start_cp <= cp <= run.end_cp:
                if cp == run.end_cp:
                    return run.x + run.width
                if run.text == "\t":
                    return run.x
                rel = cp - run.start_cp
                offsets = measurer.char_x_offsets(run.text, run.char_props)
                return run.x + offsets[min(rel, len(offsets) - 1)]
        last = line.runs[-1]
        return last.x + last.width

    def locate_cp(self, cp: int, measurer: TextMeasurer) -> tuple[int, int, float, float, float]:
        """Return (page_idx, line_idx, x_pt, y_pt, height_pt) for caret at character position cp."""
        fallback: tuple[int, int, float, float, float] | None = None
        for p_idx, page in enumerate(self.pages):
            for l_idx, line in enumerate(page.lines):
                if line.start_cp <= cp <= line.end_cp:
                    # If cp sits at the wrap boundary between two lines of the same paragraph,
                    # prefer the start of the next line when cp == next_line.start_cp.
                    is_wrap_split = (
                        cp == line.end_cp
                        and not line.is_last_line
                        and self._next_line_starts_at(p_idx, l_idx, line.para_idx, cp)
                    )
                    if is_wrap_split:
                        fallback = (
                            p_idx,
                            l_idx,
                            self._x_for_cp_in_line(line, cp, measurer),
                            line.y,
                            line.height,
                        )
                        continue
                    x_pt = self._x_for_cp_in_line(line, cp, measurer)
                    return p_idx, l_idx, x_pt, line.y, line.height
                fallback = (p_idx, l_idx, line.x + line.width, line.y, line.height)

        if fallback is not None:
            return fallback
        if self.pages:
            p0 = self.pages[0]
            return 0, 0, p0.margin_left, p0.margin_top, 14.0
        return 0, 0, 72.0, 72.0, 14.0

    def _next_line_starts_at(self, page_idx: int, line_idx: int, para_idx: int, cp: int) -> bool:
        page = self.pages[page_idx]
        if line_idx + 1 < len(page.lines):
            nxt = page.lines[line_idx + 1]
            return nxt.para_idx == para_idx and nxt.start_cp == cp
        if page_idx + 1 < len(self.pages) and self.pages[page_idx + 1].lines:
            nxt = self.pages[page_idx + 1].lines[0]
            return nxt.para_idx == para_idx and nxt.start_cp == cp
        return False

    def _cp_for_x_in_line(self, line: LayoutLine, x_pt: float, measurer: TextMeasurer) -> int:
        if not line.runs:
            return line.start_cp
        if x_pt <= line.runs[0].x:
            return line.start_cp
        for run in line.runs:
            if x_pt <= run.x + run.width:
                if run.text == "\t":
                    mid = run.x + run.width / 2.0
                    return run.start_cp if x_pt < mid else run.end_cp
                offsets = measurer.char_x_offsets(run.text, run.char_props)
                rel_x = x_pt - run.x
                best_idx = 0
                best_dist = abs(offsets[0] - rel_x)
                for i in range(1, len(offsets)):
                    dist = abs(offsets[i] - rel_x)
                    if dist < best_dist:
                        best_dist = dist
                        best_idx = i
                return run.start_cp + best_idx
        return line.end_cp

    def hit_test(self, page_idx: int, x_pt: float, y_pt: float, measurer: TextMeasurer) -> int:
        """Map a click at (x_pt, y_pt) on page_idx to the nearest logical character position."""
        if not self.pages:
            return 0
        page_idx = max(0, min(page_idx, len(self.pages) - 1))
        page = self.pages[page_idx]
        if not page.lines:
            return 0

        chosen = page.lines[-1]
        for line in page.lines:
            if y_pt < line.y:
                chosen = line
                break
            if line.y <= y_pt <= line.y + line.height:
                chosen = line
                break
        return self._cp_for_x_in_line(chosen, x_pt, measurer)

    def move_vertical(
        self, cp: int, delta_lines: int, preferred_x: float | None, measurer: TextMeasurer
    ) -> tuple[int, float]:
        """Move caret up/down by delta_lines preserving preferred horizontal x_pt."""
        flat: list[LayoutLine] = [line for page in self.pages for line in page.lines]
        if not flat:
            return cp, preferred_x or 72.0

        page_idx, line_idx, cur_x, _y, _h = self.locate_cp(cp, measurer)
        target_x = cur_x if preferred_x is None else preferred_x

        global_idx = sum(len(self.pages[i].lines) for i in range(page_idx)) + line_idx
        new_idx = max(0, min(len(flat) - 1, global_idx + delta_lines))
        target_line = flat[new_idx]
        return self._cp_for_x_in_line(target_line, target_x, measurer), target_x

    def line_bounds_for_cp(self, cp: int, measurer: TextMeasurer) -> tuple[int, int]:
        """Return (line_start_cp, line_end_cp) for Home/End keys."""
        p_idx, l_idx, _, _, _ = self.locate_cp(cp, measurer)
        if not self.pages or not self.pages[p_idx].lines:
            return cp, cp
        line = self.pages[p_idx].lines[l_idx]
        return line.start_cp, line.end_cp

    def selection_rects_on_page(
        self, page_idx: int, sel_start: int, sel_end: int, measurer: TextMeasurer
    ) -> list[tuple[float, float, float, float]]:
        """Return (x1, y1, x2, y2) highlight rectangles in points for selection on page_idx."""
        if sel_start >= sel_end or page_idx >= len(self.pages):
            return []
        rects: list[tuple[float, float, float, float]] = []
        page = self.pages[page_idx]
        for line in page.lines:
            if line.end_cp < sel_start or line.start_cp > sel_end:
                continue
            ov_start = max(sel_start, line.start_cp)
            ov_end = min(sel_end, line.end_cp)
            x1 = self._x_for_cp_in_line(line, ov_start, measurer)
            x2 = self._x_for_cp_in_line(line, ov_end, measurer)
            # Highlight newline width slightly when selection spans across the paragraph break.
            if sel_end > line.end_cp and line.is_last_line:
                x2 = max(x2, x1 + 6.0)
            if x2 > x1:
                rects.append((x1, line.y, x2, line.y + line.height))
        return rects


class Paginator:
    """Paginates a DocumentModel into discrete LayoutPages respecting Word flow controls."""

    def paginate(self, doc: DocumentModel, measurer: TextMeasurer) -> DocumentLayout:
        sec = doc.section
        para_ranges_meta = doc.paragraph_ranges()
        blocks: list[_ParaBlock] = []
        para_bounds: list[tuple[int, int]] = []

        # Track numbered list counters by level.
        list_counters: dict[int, int] = {}

        for p_idx, (p_start, p_end, meta) in enumerate(para_ranges_meta):
            para_bounds.append((p_start, p_end))
            p_props = doc.resolved_para_props(p_idx)
            p_char_default = doc.styles.resolve_char_props(meta.style_id)
            p_runs = doc.iter_paragraph_runs(p_idx)

            marker: str | None = None
            l_type = p_props.list_type or "none"
            l_level = p_props.list_level or 0
            if l_type == "bullet":
                marker = "•" if l_level % 2 == 0 else "◦"
                list_counters.clear()
            elif l_type == "number":
                # Reset deeper levels when stepping up.
                for k in list(list_counters.keys()):
                    if k > l_level:
                        del list_counters[k]
                list_counters[l_level] = list_counters.get(l_level, 0) + 1
                marker = f"{list_counters[l_level]}."
            else:
                list_counters.clear()

            lines = break_paragraph(
                para_idx=p_idx,
                p_start=p_start,
                p_end=p_end,
                para_runs=p_runs,
                para_props=p_props,
                default_char_props=p_char_default,
                content_left=sec.margin_left,
                content_width=sec.content_width,
                measurer=measurer,
                list_marker=marker,
            )
            blocks.append(
                _ParaBlock(
                    para_idx=p_idx,
                    para_props=p_props,
                    lines=lines,
                    space_before=p_props.space_before or 0.0,
                    space_after=p_props.space_after or 0.0,
                )
            )

        pages: list[LayoutPage] = []

        def new_page() -> LayoutPage:
            page = LayoutPage(
                page_index=len(pages),
                width=sec.page_width,
                height=sec.page_height,
                margin_top=sec.margin_top,
                margin_bottom=sec.margin_bottom,
                margin_left=sec.margin_left,
                margin_right=sec.margin_right,
            )
            pages.append(page)
            return page

        cur_page = new_page()
        y_cursor = sec.margin_top
        max_y = sec.page_height - sec.margin_bottom

        def start_fresh_page() -> None:
            nonlocal cur_page, y_cursor
            cur_page = new_page()
            y_cursor = sec.margin_top

        for b_idx, block in enumerate(blocks):
            lines = block.lines
            if block.para_props.page_break_before and cur_page.lines:
                start_fresh_page()

            effective_before = block.space_before if cur_page.lines else 0.0
            total_block_h = effective_before + sum(ln.height for ln in lines)

            # keep_together: push entire paragraph to next page if it overflows and fits on one page.
            if (
                block.para_props.keep_together
                and cur_page.lines
                and (y_cursor + total_block_h > max_y)
                and (sum(ln.height for ln in lines) <= sec.content_height)
            ):
                start_fresh_page()
                effective_before = 0.0

            # keep_with_next: if this paragraph fits on current page, ensure next paragraph's
            # first line (or full kept-together block) also fits here; otherwise break before this block.
            if (
                block.para_props.keep_with_next
                and cur_page.lines
                and b_idx + 1 < len(blocks)
            ):
                nxt = blocks[b_idx + 1]
                nxt_req = nxt.lines[0].height
                if nxt.para_props.keep_together and len(nxt.lines) > 1:
                    nxt_req = sum(ln.height for ln in nxt.lines)
                needed = effective_before + sum(ln.height for ln in lines) + block.space_after + nxt.space_before + nxt_req
                if y_cursor + needed > max_y:
                    start_fresh_page()
                    effective_before = 0.0

            y_cursor += effective_before
            idx = 0
            n_lines = len(lines)
            widow_ctrl = bool(block.para_props.widow_control)

            while idx < n_lines:
                ln = lines[idx]
                if y_cursor + ln.height > max_y and cur_page.lines:
                    start_fresh_page()

                # Compute how many lines of this paragraph fit on cur_page from idx onward.
                rem_y = y_cursor
                fit_count = 0
                for j in range(idx, n_lines):
                    if rem_y + lines[j].height <= max_y or (not cur_page.lines and fit_count == 0):
                        rem_y += lines[j].height
                        fit_count += 1
                    else:
                        break

                # Apply Widow/Orphan control when splitting a paragraph >= 4 lines across pages.
                remaining = n_lines - idx
                if widow_ctrl and fit_count < remaining and remaining >= 4 and cur_page.lines:
                    if fit_count == 1:
                        # Orphan prevention: move whole paragraph start to next page.
                        start_fresh_page()
                        continue
                    if remaining - fit_count == 1 and fit_count >= 3:
                        # Widow prevention: hold back 1 extra line so next page gets 2 lines.
                        fit_count -= 1

                for _ in range(fit_count):
                    placed = lines[idx]
                    placed.y = y_cursor
                    cur_page.lines.append(placed)
                    y_cursor += placed.height
                    idx += 1

            y_cursor += block.space_after

        total_pages = len(pages)
        words = doc.word_count()
        title_text = "Untitled"
        ranges_first = doc.paragraph_ranges()
        if ranges_first and ranges_first[0][2].style_id == "Title":
            title_text = doc.get_text(ranges_first[0][0], ranges_first[0][1]).strip() or "Untitled"
        for p in pages:
            p.header_text = evaluate_field_tokens(
                sec.header_text,
                page_num=p.page_index + 1,
                total_pages=total_pages,
                word_count=words,
                title=title_text,
            )
            p.footer_text = evaluate_field_tokens(
                sec.footer_text,
                page_num=p.page_index + 1,
                total_pages=total_pages,
                word_count=words,
                title=title_text,
            )

        return DocumentLayout(pages=pages, para_ranges=para_bounds)
