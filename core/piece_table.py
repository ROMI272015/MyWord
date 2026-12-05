"""Piece table implementation for O(1)-append text editing and lossless snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

BufferSource = Literal["original", "append"]


@dataclass(frozen=True)
class Piece:
    """Immutable descriptor pointing to a contiguous slice in a text buffer."""

    source: BufferSource
    start: int
    length: int


class PieceTable:
    """Word-processor text buffer backed by an immutable original buffer and append buffer."""

    def __init__(self, initial_text: str = "") -> None:
        self._original: str = initial_text
        self._append_chunks: list[str] = []
        self._append_length: int = 0
        self._append_cache: str | None = ""
        self._pieces: list[Piece] = []
        if initial_text:
            self._pieces.append(Piece("original", 0, len(initial_text)))
        self._length: int = len(initial_text)

    @property
    def length(self) -> int:
        """Total number of characters currently in the document."""
        return self._length

    @property
    def pieces(self) -> tuple[Piece, ...]:
        """Current read-only tuple of pieces (for diagnostics or testing)."""
        return tuple(self._pieces)

    def _get_append_str(self) -> str:
        if self._append_cache is None:
            self._append_cache = "".join(self._append_chunks)
        return self._append_cache

    def _slice_piece(self, piece: Piece, rel_start: int = 0, rel_end: int | None = None) -> str:
        end = piece.length if rel_end is None else rel_end
        if rel_start >= end:
            return ""
        buf = self._original if piece.source == "original" else self._get_append_str()
        return buf[piece.start + rel_start : piece.start + end]

    def _validate_cp(self, cp: int) -> None:
        if cp < 0 or cp > self._length:
            raise IndexError(f"Character position {cp} out of range [0, {self._length}]")

    def get_text(self, start: int = 0, end: int | None = None) -> str:
        """Return text in [start, end)."""
        if end is None:
            end = self._length
        if start < 0 or end < start or end > self._length:
            raise IndexError(f"Slice [{start}, {end}) out of range [0, {self._length}]")
        if start == end:
            return ""

        out: list[str] = []
        cursor = 0
        for piece in self._pieces:
            p_end = cursor + piece.length
            if p_end <= start:
                cursor = p_end
                continue
            if cursor >= end:
                break
            rel_start = max(0, start - cursor)
            rel_end = min(piece.length, end - cursor)
            out.append(self._slice_piece(piece, rel_start, rel_end))
            cursor = p_end
        return "".join(out)

    def char_at(self, cp: int) -> str:
        """Return the single character at cp."""
        if cp < 0 or cp >= self._length:
            raise IndexError(f"Character position {cp} out of range [0, {self._length})")
        return self.get_text(cp, cp + 1)

    def _locate(self, cp: int) -> tuple[int, int]:
        """Return (piece_index, offset_within_piece) for cp in [0, length]."""
        if cp == self._length:
            return len(self._pieces), 0
        cursor = 0
        for idx, piece in enumerate(self._pieces):
            if cp < cursor + piece.length:
                return idx, cp - cursor
            cursor += piece.length
        return len(self._pieces), 0

    def insert(self, cp: int, text: str) -> None:
        """Insert text at logical character position cp."""
        self._validate_cp(cp)
        if not text:
            return

        append_start = self._append_length
        self._append_chunks.append(text)
        self._append_length += len(text)
        self._append_cache = None
        new_piece = Piece("append", append_start, len(text))

        if not self._pieces:
            self._pieces.append(new_piece)
            self._length += len(text)
            return

        idx, offset = self._locate(cp)

        # Coalesce consecutive typing at the tail of the immediately preceding append piece.
        if offset == 0 and idx > 0:
            prev = self._pieces[idx - 1]
            if prev.source == "append" and prev.start + prev.length == append_start:
                self._pieces[idx - 1] = Piece("append", prev.start, prev.length + len(text))
                self._length += len(text)
                return

        if idx == len(self._pieces):
            self._pieces.append(new_piece)
        elif offset == 0:
            self._pieces.insert(idx, new_piece)
        else:
            target = self._pieces[idx]
            left = Piece(target.source, target.start, offset)
            right = Piece(target.source, target.start + offset, target.length - offset)
            self._pieces[idx : idx + 1] = [left, new_piece, right]

        self._length += len(text)

    def delete(self, cp: int, length: int) -> str:
        """Delete length characters starting at cp and return the deleted text."""
        if length < 0:
            raise ValueError(f"Delete length must be non-negative, got {length}")
        if cp < 0 or cp + length > self._length:
            raise IndexError(f"Delete range [{cp}, {cp + length}) out of range [0, {self._length}]")
        if length == 0:
            return ""

        del_end = cp + length
        deleted_parts: list[str] = []
        new_pieces: list[Piece] = []
        cursor = 0

        for piece in self._pieces:
            p_start = cursor
            p_end = cursor + piece.length
            cursor = p_end

            if p_end <= cp or p_start >= del_end:
                new_pieces.append(piece)
                continue

            # Collect deleted substring from this piece.
            del_rel_start = max(0, cp - p_start)
            del_rel_end = min(piece.length, del_end - p_start)
            deleted_parts.append(self._slice_piece(piece, del_rel_start, del_rel_end))

            if p_start < cp:
                new_pieces.append(Piece(piece.source, piece.start, cp - p_start))
            if p_end > del_end:
                trim_right = del_end - p_start
                new_pieces.append(
                    Piece(piece.source, piece.start + trim_right, piece.length - trim_right)
                )

        self._pieces = new_pieces
        self._length -= length
        return "".join(deleted_parts)

    def snapshot_pieces(self) -> tuple[Piece, ...]:
        """Capture an O(pieces) immutable snapshot for lossless Undo/Redo."""
        return tuple(self._pieces)

    def restore_pieces(self, pieces: tuple[Piece, ...]) -> None:
        """Restore piece descriptors from a prior snapshot."""
        self._pieces = list(pieces)
        self._length = sum(p.length for p in self._pieces)
