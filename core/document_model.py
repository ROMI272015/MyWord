"""Logical document model tying PieceTable text to paragraphs, runs, styles, and selection."""

from __future__ import annotations

from dataclasses import dataclass, replace

from core.piece_table import Piece, PieceTable
from core.properties import CharProps, ParaProps, SectionProps
from core.styles import StyleRegistry


@dataclass(frozen=True)
class ParagraphMeta:
    """Paragraph-level metadata aligned with each newline-delimited paragraph."""

    style_id: str = "Normal"
    direct_para: ParaProps = ParaProps()


@dataclass(frozen=True)
class RunSpan:
    """Non-default character formatting span over [start, end) in document coordinates."""

    start: int
    end: int
    char_style_id: str | None = None
    direct_char: CharProps = CharProps()

    def is_empty(self) -> bool:
        """True if this span carries neither a character style nor direct overrides."""
        return self.char_style_id is None and self.direct_char.is_empty()


@dataclass(frozen=True)
class Selection:
    """Cursor / selection state in logical character coordinates."""

    anchor: int = 0
    active: int = 0

    @property
    def start(self) -> int:
        return min(self.anchor, self.active)

    @property
    def end(self) -> int:
        return max(self.anchor, self.active)

    @property
    def is_collapsed(self) -> bool:
        return self.anchor == self.active


@dataclass(frozen=True)
class DocumentSnapshot:
    """Lossless snapshot used by CommandHistory for exact Undo/Redo."""

    pieces: tuple[Piece, ...]
    paragraphs: tuple[ParagraphMeta, ...]
    runs: tuple[RunSpan, ...]
    section: SectionProps
    selection: Selection


class DocumentModel:
    """Single source of truth for logical text, paragraph/run formatting, styles, and section setup."""

    def __init__(self, initial_text: str = "") -> None:
        normalized = initial_text.replace("\r\n", "\n").replace("\r", "\n")
        self.piece_table = PieceTable(normalized)
        self.styles = StyleRegistry()
        self.section = SectionProps.a4()
        self.paragraphs: list[ParagraphMeta] = [
            ParagraphMeta() for _ in range(normalized.count("\n") + 1)
        ]
        self.runs: list[RunSpan] = []
        self.selection = Selection(0, 0)
        self.pending_char_props: CharProps | None = None
        self.pending_char_style_id: str | None = None

    @property
    def length(self) -> int:
        return self.piece_table.length

    def get_text(self, start: int = 0, end: int | None = None) -> str:
        return self.piece_table.get_text(start, end)

    def snapshot(self) -> DocumentSnapshot:
        """Capture lightweight immutable state for Undo/Redo."""
        return DocumentSnapshot(
            pieces=self.piece_table.snapshot_pieces(),
            paragraphs=tuple(self.paragraphs),
            runs=tuple(self.runs),
            section=self.section,
            selection=self.selection,
        )

    def restore(self, snap: DocumentSnapshot) -> None:
        """Restore exact document state from a prior snapshot."""
        self.piece_table.restore_pieces(snap.pieces)
        self.paragraphs = list(snap.paragraphs)
        self.runs = list(snap.runs)
        self.section = snap.section
        self.selection = snap.selection
        self.pending_char_props = None
        self.pending_char_style_id = None

    def paragraph_ranges(self) -> list[tuple[int, int, ParagraphMeta]]:
        """Return (start_cp, end_cp, ParagraphMeta) for every paragraph (excluding trailing \\n)."""
        text = self.piece_table.get_text()
        ranges: list[tuple[int, int, ParagraphMeta]] = []
        start = 0
        p_idx = 0
        while True:
            nl = text.find("\n", start)
            if nl == -1:
                ranges.append((start, len(text), self.paragraphs[p_idx]))
                break
            ranges.append((start, nl, self.paragraphs[p_idx]))
            start = nl + 1
            p_idx += 1
        return ranges

    def paragraph_index_at(self, cp: int) -> int:
        """Return the 0-based paragraph index containing character position cp."""
        clamped = max(0, min(cp, self.length))
        return self.piece_table.get_text(0, clamped).count("\n")

    def paragraph_indices_in_range(self, start_cp: int, end_cp: int) -> list[int]:
        """Return all paragraph indices touched by [start_cp, end_cp]."""
        p_start = self.paragraph_index_at(start_cp)
        p_end = self.paragraph_index_at(end_cp)
        return list(range(p_start, p_end + 1))

    def _normalize_runs(self) -> None:
        """Keep runs sorted, non-empty, bounded, and merge adjacent identical spans."""
        max_len = self.piece_table.length
        cleaned: list[RunSpan] = []
        for r in sorted(self.runs, key=lambda x: (x.start, x.end)):
            s = max(0, r.start)
            e = min(max_len, r.end)
            if s >= e or r.is_empty():
                continue
            if (
                cleaned
                and cleaned[-1].end == s
                and cleaned[-1].char_style_id == r.char_style_id
                and cleaned[-1].direct_char == r.direct_char
            ):
                prev = cleaned[-1]
                cleaned[-1] = RunSpan(prev.start, e, prev.char_style_id, prev.direct_char)
            else:
                cleaned.append(RunSpan(s, e, r.char_style_id, r.direct_char))
        self.runs = cleaned

    def _run_at(self, cp: int) -> RunSpan | None:
        for r in self.runs:
            if r.start <= cp < r.end:
                return r
        return None

    def _inherited_typing_format(self, cp: int) -> tuple[str | None, CharProps]:
        """Mirror MS Word behavior: typing inherits formatting from char before cursor (if not at para start)."""
        if self.pending_char_props is not None or self.pending_char_style_id is not None:
            return self.pending_char_style_id, self.pending_char_props or CharProps()
        if cp > 0 and self.piece_table.char_at(cp - 1) != "\n":
            prev_run = self._run_at(cp - 1)
            if prev_run is not None:
                return prev_run.char_style_id, prev_run.direct_char
        if cp < self.length and self.piece_table.char_at(cp) != "\n":
            next_run = self._run_at(cp)
            if next_run is not None:
                return next_run.char_style_id, next_run.direct_char
        return None, CharProps()

    def insert_text(
        self,
        cp: int,
        text: str,
        char_style_id: str | None = None,
        direct_char: CharProps | None = None,
        inherit_formatting: bool = True,
    ) -> None:
        """Insert text at cp, updating paragraph metadata and character formatting spans."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            return

        p_idx = self.paragraph_index_at(cp)
        p_start, p_end, curr_meta = self.paragraph_ranges()[p_idx]

        if char_style_id is None and direct_char is None and inherit_formatting:
            eff_style, eff_direct = self._inherited_typing_format(cp)
        else:
            eff_style = char_style_id
            eff_direct = direct_char or CharProps()

        self.piece_table.insert(cp, text)
        ins_len = len(text)

        # Split paragraph metadata for every newline inserted.
        newline_count = text.count("\n")
        if newline_count > 0:
            at_para_end = cp == p_end
            style_obj = self.styles.get(curr_meta.style_id)
            next_style_id = (
                style_obj.next_style
                if (at_para_end and style_obj and style_obj.next_style)
                else curr_meta.style_id
            )
            # Clear page_break_before on newly split trailing paragraphs so Enter doesn't duplicate page breaks.
            trailing_para_props = (
                replace(curr_meta.direct_para, page_break_before=None)
                if curr_meta.direct_para.page_break_before
                else curr_meta.direct_para
            )
            inserted_metas = [
                ParagraphMeta(style_id=next_style_id, direct_para=trailing_para_props)
                for _ in range(newline_count)
            ]
            self.paragraphs[p_idx + 1 : p_idx + 1] = inserted_metas

        # Shift/split existing RunSpans around [cp, cp + ins_len).
        updated_runs: list[RunSpan] = []
        for r in self.runs:
            if r.end <= cp:
                updated_runs.append(r)
            elif r.start >= cp:
                updated_runs.append(
                    RunSpan(r.start + ins_len, r.end + ins_len, r.char_style_id, r.direct_char)
                )
            else:
                # cp falls strictly inside r: split r around the inserted slice.
                updated_runs.append(RunSpan(r.start, cp, r.char_style_id, r.direct_char))
                updated_runs.append(RunSpan(cp + ins_len, r.end + ins_len, r.char_style_id, r.direct_char))

        if eff_style is not None or not eff_direct.is_empty():
            updated_runs.append(RunSpan(cp, cp + ins_len, eff_style, eff_direct))

        self.runs = updated_runs
        self._normalize_runs()
        new_cp = cp + ins_len
        self.selection = Selection(new_cp, new_cp)
        self.pending_char_props = None
        self.pending_char_style_id = None

    def delete_text(self, cp: int, length: int) -> str:
        """Delete length characters starting at cp and merge spanned paragraphs."""
        if length <= 0:
            return ""
        p_start_idx = self.paragraph_index_at(cp)
        deleted = self.piece_table.delete(cp, length)
        newline_count = deleted.count("\n")

        if newline_count > 0:
            del self.paragraphs[p_start_idx + 1 : p_start_idx + 1 + newline_count]

        del_end = cp + length
        updated_runs: list[RunSpan] = []
        for r in self.runs:
            if r.end <= cp:
                updated_runs.append(r)
            elif r.start >= del_end:
                updated_runs.append(
                    RunSpan(r.start - length, r.end - length, r.char_style_id, r.direct_char)
                )
            else:
                # Overlaps deleted range [cp, del_end).
                if r.start < cp:
                    updated_runs.append(RunSpan(r.start, cp, r.char_style_id, r.direct_char))
                if r.end > del_end:
                    updated_runs.append(
                        RunSpan(cp, r.end - length, r.char_style_id, r.direct_char)
                    )

        self.runs = updated_runs
        self._normalize_runs()
        self.selection = Selection(cp, cp)
        self.pending_char_props = None
        self.pending_char_style_id = None
        return deleted

    def apply_char_format(
        self,
        start_cp: int,
        end_cp: int,
        direct_char: CharProps | None = None,
        char_style_id: str | None = None,
        clear_char_style: bool = False,
    ) -> None:
        """Apply character formatting delta across [start_cp, end_cp)."""
        if start_cp >= end_cp:
            return

        # Collect all split boundaries within [start_cp, end_cp).
        points = {start_cp, end_cp}
        for r in self.runs:
            if r.end > start_cp and r.start < end_cp:
                points.add(max(start_cp, r.start))
                points.add(min(end_cp, r.end))
        sorted_pts = sorted(points)

        untouched: list[RunSpan] = []
        for r in self.runs:
            if r.end <= start_cp or r.start >= end_cp:
                untouched.append(r)
            else:
                if r.start < start_cp:
                    untouched.append(RunSpan(r.start, start_cp, r.char_style_id, r.direct_char))
                if r.end > end_cp:
                    untouched.append(RunSpan(end_cp, r.end, r.char_style_id, r.direct_char))

        for i in range(len(sorted_pts) - 1):
            seg_s, seg_e = sorted_pts[i], sorted_pts[i + 1]
            existing = self._run_at(seg_s)
            base_style = existing.char_style_id if existing else None
            base_direct = existing.direct_char if existing else CharProps()

            new_style = None if clear_char_style else (char_style_id if char_style_id is not None else base_style)
            new_direct = base_direct.merge(direct_char)
            untouched.append(RunSpan(seg_s, seg_e, new_style, new_direct))

        self.runs = untouched
        self._normalize_runs()

    def apply_para_format(
        self,
        para_indices: list[int],
        direct_para: ParaProps | None = None,
        style_id: str | None = None,
    ) -> None:
        """Apply style and/or paragraph property deltas to selected paragraphs."""
        for idx in para_indices:
            if 0 <= idx < len(self.paragraphs):
                meta = self.paragraphs[idx]
                new_style = style_id if style_id is not None else meta.style_id
                new_para = meta.direct_para.merge(direct_para)
                self.paragraphs[idx] = ParagraphMeta(style_id=new_style, direct_para=new_para)

    def resolved_para_props(self, para_idx: int) -> ParaProps:
        meta = self.paragraphs[para_idx]
        return self.styles.resolve_para_props(meta.style_id, meta.direct_para)

    def resolved_char_props_at(self, cp: int) -> CharProps:
        p_idx = self.paragraph_index_at(cp)
        para_style = self.paragraphs[p_idx].style_id
        if self.selection.is_collapsed and cp == self.selection.active and (
            self.pending_char_props is not None or self.pending_char_style_id is not None
        ):
            return self.styles.resolve_char_props(
                para_style, self.pending_char_style_id, self.pending_char_props
            )
        run = self._run_at(cp)
        if run is None and cp > 0 and self.piece_table.char_at(cp - 1) != "\n":
            run = self._run_at(cp - 1)
        return self.styles.resolve_char_props(
            para_style,
            run.char_style_id if run else None,
            run.direct_char if run else None,
        )

    def iter_paragraph_runs(
        self, para_idx: int
    ) -> list[tuple[int, int, str, CharProps, str | None, CharProps]]:
        """
        Return resolved runs for paragraph para_idx as tuples:
        (start_cp, end_cp, text, resolved_char_props, char_style_id, direct_char_props).
        """
        p_start, p_end, meta = self.paragraph_ranges()[para_idx]
        if p_start == p_end:
            return []

        para_text = self.piece_table.get_text(p_start, p_end)
        # Collect cut points relative to [p_start, p_end].
        cuts = {p_start, p_end}
        for r in self.runs:
            if r.end > p_start and r.start < p_end:
                cuts.add(max(p_start, r.start))
                cuts.add(min(p_end, r.end))
        pts = sorted(cuts)

        result: list[tuple[int, int, str, CharProps, str | None, CharProps]] = []
        for i in range(len(pts) - 1):
            s, e = pts[i], pts[i + 1]
            run = self._run_at(s)
            c_style = run.char_style_id if run else None
            d_char = run.direct_char if run else CharProps()
            resolved = self.styles.resolve_char_props(meta.style_id, c_style, d_char)
            chunk = para_text[s - p_start : e - p_start]
            result.append((s, e, chunk, resolved, c_style, d_char))
        return result

    def word_count(self) -> int:
        """Return standard whitespace-delimited word count."""
        text = self.piece_table.get_text()
        return len(text.split()) if text.strip() else 0
