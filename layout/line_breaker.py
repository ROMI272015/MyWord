"""Paragraph line-breaking, indentation, alignment, and list marker layout."""

from __future__ import annotations

from dataclasses import dataclass

from core.properties import CharProps, ParaProps
from layout.metrics import TextMeasurer


@dataclass(frozen=True)
class LayoutRun:
    """Positioned inline text run inside a single LayoutLine."""

    start_cp: int
    end_cp: int
    text: str
    char_props: CharProps
    x: float
    width: float
    ascent: float
    descent: float


@dataclass
class LayoutLine:
    """Single wrapped visual line belonging to one logical paragraph."""

    para_idx: int
    start_cp: int
    end_cp: int
    runs: list[LayoutRun]
    x: float
    y: float
    width: float
    height: float
    ascent: float
    is_first_line: bool
    is_last_line: bool
    list_marker: str | None = None
    list_marker_x: float = 0.0
    list_marker_props: CharProps | None = None


@dataclass
class _Atom:
    """Atomic token (word, whitespace run, or tab) produced from styled paragraph runs."""

    start_cp: int
    end_cp: int
    text: str
    char_props: CharProps
    width: float
    ascent: float
    descent: float
    line_height: float
    is_space: bool
    is_tab: bool = False


def _tokenize_runs(
    para_runs: list[tuple[int, int, str, CharProps, str | None, CharProps]],
    measurer: TextMeasurer,
) -> list[_Atom]:
    """Split styled paragraph runs into word/space/tab atoms without merging differing styles."""
    atoms: list[_Atom] = []
    for start_cp, _end_cp, text, cprops, _cstyle, _dchar in para_runs:
        metrics = measurer.font_metrics(cprops)
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch == "\t":
                j = i + 1
                atoms.append(
                    _Atom(
                        start_cp=start_cp + i,
                        end_cp=start_cp + j,
                        text="\t",
                        char_props=cprops,
                        width=36.0,
                        ascent=metrics.ascent,
                        descent=metrics.descent,
                        line_height=metrics.line_height,
                        is_space=True,
                        is_tab=True,
                    )
                )
                i = j
            elif ch == " ":
                j = i + 1
                while j < n and text[j] == " ":
                    j += 1
                piece = text[i:j]
                atoms.append(
                    _Atom(
                        start_cp=start_cp + i,
                        end_cp=start_cp + j,
                        text=piece,
                        char_props=cprops,
                        width=measurer.measure_width(piece, cprops),
                        ascent=metrics.ascent,
                        descent=metrics.descent,
                        line_height=metrics.line_height,
                        is_space=True,
                    )
                )
                i = j
            else:
                j = i + 1
                while j < n and text[j] not in (" ", "\t"):
                    j += 1
                piece = text[i:j]
                atoms.append(
                    _Atom(
                        start_cp=start_cp + i,
                        end_cp=start_cp + j,
                        text=piece,
                        char_props=cprops,
                        width=measurer.measure_width(piece, cprops),
                        ascent=metrics.ascent,
                        descent=metrics.descent,
                        line_height=metrics.line_height,
                        is_space=False,
                    )
                )
                i = j
    return atoms


def _split_oversized_word(atom: _Atom, max_width: float, measurer: TextMeasurer) -> list[_Atom]:
    """Break a single word that exceeds max_width into character-level fitting chunks."""
    if atom.width <= max_width or len(atom.text) <= 1:
        return [atom]
    parts: list[_Atom] = []
    offsets = measurer.char_x_offsets(atom.text, atom.char_props)
    start_idx = 0
    n = len(atom.text)
    while start_idx < n:
        base_x = offsets[start_idx]
        end_idx = start_idx + 1
        while end_idx < n and (offsets[end_idx + 1] - base_x) <= max_width:
            end_idx += 1
        sub = atom.text[start_idx:end_idx]
        parts.append(
            _Atom(
                start_cp=atom.start_cp + start_idx,
                end_cp=atom.start_cp + end_idx,
                text=sub,
                char_props=atom.char_props,
                width=offsets[end_idx] - base_x,
                ascent=atom.ascent,
                descent=atom.descent,
                line_height=atom.line_height,
                is_space=False,
            )
        )
        start_idx = end_idx
    return parts


def _build_line(
    para_idx: int,
    atoms: list[_Atom],
    line_start_x: float,
    avail_width: float,
    para_props: ParaProps,
    is_first: bool,
    is_last: bool,
    list_marker: str | None,
    list_marker_x: float,
    list_marker_props: CharProps | None,
) -> LayoutLine:
    """Position atoms horizontally according to alignment and compute vertical line height."""
    # Trim trailing whitespace width for alignment calculation (keep cp span intact).
    visible_atoms = list(atoms)
    while visible_atoms and visible_atoms[-1].is_space and not visible_atoms[-1].is_tab:
        visible_atoms.pop()

    visible_width = sum(a.width for a in visible_atoms)
    alignment = para_props.alignment or "left"
    line_spacing = para_props.line_spacing or 1.15

    x_offset = 0.0
    extra_gap = 0.0
    space_count = sum(1 for a in visible_atoms if a.is_space and not a.is_tab)

    if alignment == "center":
        x_offset = max(0.0, (avail_width - visible_width) / 2.0)
    elif alignment == "right":
        x_offset = max(0.0, avail_width - visible_width)
    elif alignment == "justify" and not is_last and space_count > 0:
        slack = max(0.0, avail_width - visible_width)
        extra_gap = slack / space_count

    runs: list[LayoutRun] = []
    cur_x = line_start_x + x_offset
    max_ascent = 0.0
    max_lh = 0.0

    for a in atoms:
        w = a.width
        if a in visible_atoms and a.is_space and not a.is_tab and extra_gap > 0.0:
            w += extra_gap
        elif a.is_tab:
            # Advance to next 36pt tab stop relative to line_start_x.
            rel = cur_x - line_start_x
            next_stop = ((int(rel // 36.0)) + 1) * 36.0
            w = max(8.0, next_stop - rel)

        runs.append(
            LayoutRun(
                start_cp=a.start_cp,
                end_cp=a.end_cp,
                text=a.text,
                char_props=a.char_props,
                x=cur_x,
                width=w,
                ascent=a.ascent,
                descent=a.descent,
            )
        )
        cur_x += w
        max_ascent = max(max_ascent, a.ascent)
        max_lh = max(max_lh, a.line_height)

    line_height = max_lh * line_spacing
    return LayoutLine(
        para_idx=para_idx,
        start_cp=atoms[0].start_cp,
        end_cp=atoms[-1].end_cp,
        runs=runs,
        x=line_start_x,
        y=0.0,
        width=visible_width if alignment != "justify" or is_last else avail_width,
        height=line_height,
        ascent=max_ascent,
        is_first_line=is_first,
        is_last_line=is_last,
        list_marker=list_marker if is_first else None,
        list_marker_x=list_marker_x,
        list_marker_props=list_marker_props if is_first else None,
    )


def break_paragraph(
    para_idx: int,
    p_start: int,
    p_end: int,
    para_runs: list[tuple[int, int, str, CharProps, str | None, CharProps]],
    para_props: ParaProps,
    default_char_props: CharProps,
    content_left: float,
    content_width: float,
    measurer: TextMeasurer,
    list_marker: str | None = None,
) -> list[LayoutLine]:
    """Break a paragraph into positioned LayoutLines."""
    left_indent = para_props.left_indent or 0.0
    right_indent = para_props.right_indent or 0.0
    first_indent = para_props.first_line_indent or 0.0
    line_spacing = para_props.line_spacing or 1.15

    # Give bullet/numbered lists a clean hanging indent if no explicit indent was set.
    marker_x = content_left + left_indent
    if list_marker is not None and left_indent == 0.0 and first_indent == 0.0:
        left_indent = 24.0
        first_indent = -16.0
        marker_x = content_left + 8.0
    elif list_marker is not None:
        marker_x = max(content_left, content_left + left_indent + first_indent)

    first_left = content_left + left_indent + first_indent
    body_left = content_left + left_indent
    first_width = max(36.0, content_width - left_indent - first_indent - right_indent)
    body_width = max(36.0, content_width - left_indent - right_indent)

    # Empty paragraph produces one empty line with accurate font height.
    if not para_runs or p_start == p_end:
        metrics = measurer.font_metrics(default_char_props)
        return [
            LayoutLine(
                para_idx=para_idx,
                start_cp=p_start,
                end_cp=p_start,
                runs=[],
                x=first_left,
                y=0.0,
                width=0.0,
                height=metrics.line_height * line_spacing,
                ascent=metrics.ascent,
                is_first_line=True,
                is_last_line=True,
                list_marker=list_marker,
                list_marker_x=marker_x,
                list_marker_props=default_char_props if list_marker else None,
            )
        ]

    raw_atoms = _tokenize_runs(para_runs, measurer)
    marker_props = para_runs[0][3]

    # Expand oversized words relative to body width so no word overflows the page margin.
    atoms: list[_Atom] = []
    for atom in raw_atoms:
        if not atom.is_space and atom.width > min(first_width, body_width):
            atoms.extend(_split_oversized_word(atom, min(first_width, body_width), measurer))
        else:
            atoms.append(atom)

    wrapped_lines: list[list[_Atom]] = []
    current: list[_Atom] = []
    current_w = 0.0

    def active_limit() -> float:
        return first_width if not wrapped_lines else body_width

    for atom in atoms:
        limit = active_limit()
        if atom.is_tab:
            rel = current_w
            next_stop = ((int(rel // 36.0)) + 1) * 36.0
            step_w = max(8.0, next_stop - rel)
        else:
            step_w = atom.width

        if current and not atom.is_space and (current_w + step_w) > limit:
            wrapped_lines.append(current)
            current = [atom]
            current_w = atom.width
        else:
            current.append(atom)
            current_w += step_w

    if current:
        wrapped_lines.append(current)

    total = len(wrapped_lines)
    result: list[LayoutLine] = []
    for idx, line_atoms in enumerate(wrapped_lines):
        is_first = idx == 0
        is_last = idx == total - 1
        line_x = first_left if is_first else body_left
        avail = first_width if is_first else body_width
        result.append(
            _build_line(
                para_idx=para_idx,
                atoms=line_atoms,
                line_start_x=line_x,
                avail_width=avail,
                para_props=para_props,
                is_first=is_first,
                is_last=is_last,
                list_marker=list_marker,
                list_marker_x=marker_x,
                list_marker_props=marker_props if list_marker else None,
            )
        )
    return result
