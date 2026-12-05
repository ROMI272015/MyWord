"""Reversible Command pattern and Undo/Redo history stack."""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.document_model import DocumentModel, DocumentSnapshot
from core.properties import CharProps, ParaProps, SectionProps


class Command(ABC):
    """Base interface for reversible document mutations."""

    description: str = "Edit"

    @abstractmethod
    def execute(self, doc: DocumentModel) -> None:
        """Apply the command to doc."""

    def undo(self, doc: DocumentModel) -> None:
        """Revert the command on doc."""
        raise NotImplementedError

    def can_merge(self, next_cmd: Command) -> bool:
        """Return True if next_cmd can be coalesced into this command (e.g. contiguous typing)."""
        return False

    def merge(self, next_cmd: Command, doc: DocumentModel) -> None:
        """Absorb next_cmd after it was applied."""
        raise NotImplementedError


class _SnapshotCommand(Command, ABC):
    """Helper base storing pre- and post-snapshots for guaranteed lossless Undo/Redo."""

    def __init__(self, description: str) -> None:
        self.description = description
        self._before: DocumentSnapshot | None = None
        self._after: DocumentSnapshot | None = None

    def execute(self, doc: DocumentModel) -> None:
        if self._after is not None:
            doc.restore(self._after)
            return
        self._before = doc.snapshot()
        self._apply(doc)
        self._after = doc.snapshot()

    def undo(self, doc: DocumentModel) -> None:
        if self._before is not None:
            doc.restore(self._before)

    @abstractmethod
    def _apply(self, doc: DocumentModel) -> None:
        """Perform mutation on doc."""


class InsertTextCommand(_SnapshotCommand):
    """Insert text (optionally replacing an active selection first) at cp."""

    def __init__(
        self,
        cp: int,
        text: str,
        char_style_id: str | None = None,
        direct_char: CharProps | None = None,
        replace_length: int = 0,
        coalesce: bool = False,
    ) -> None:
        super().__init__(description="Typing" if len(text) == 1 else "Insert Text")
        self.cp = cp
        self.text = text
        self.char_style_id = char_style_id
        self.direct_char = direct_char
        self.replace_length = replace_length
        self.coalesce = coalesce
        self.end_cp = cp + len(text)

    def _apply(self, doc: DocumentModel) -> None:
        if self.replace_length > 0:
            doc.delete_text(self.cp, self.replace_length)
        doc.insert_text(
            self.cp,
            self.text,
            char_style_id=self.char_style_id,
            direct_char=self.direct_char,
        )
        self.end_cp = doc.selection.active

    def can_merge(self, next_cmd: Command) -> bool:
        if not self.coalesce or not isinstance(next_cmd, InsertTextCommand):
            return False
        if not next_cmd.coalesce or next_cmd.replace_length > 0 or self.replace_length > 0:
            return False
        if next_cmd.cp != self.end_cp:
            return False
        # Break coalescing on whitespace or newlines so Ctrl+Z undoes natural chunks.
        if len(next_cmd.text) != 1 or next_cmd.text in (" ", "\n", "\t"):
            return False
        if self.text.endswith((" ", "\n", "\t")):
            return False
        return (
            self.char_style_id == next_cmd.char_style_id
            and self.direct_char == next_cmd.direct_char
        )

    def merge(self, next_cmd: Command, doc: DocumentModel) -> None:
        assert isinstance(next_cmd, InsertTextCommand)
        self.text += next_cmd.text
        self.end_cp = next_cmd.end_cp
        self._after = doc.snapshot()


class DeleteTextCommand(_SnapshotCommand):
    """Delete a range of characters [cp, cp + length)."""

    def __init__(self, cp: int, length: int) -> None:
        super().__init__(description="Delete Text")
        self.cp = cp
        self.length = length

    def _apply(self, doc: DocumentModel) -> None:
        doc.delete_text(self.cp, self.length)


class FormatCharCommand(_SnapshotCommand):
    """Apply character formatting or character style across [start_cp, end_cp)."""

    def __init__(
        self,
        start_cp: int,
        end_cp: int,
        direct_char: CharProps | None = None,
        char_style_id: str | None = None,
        clear_char_style: bool = False,
        description: str = "Format Text",
    ) -> None:
        super().__init__(description=description)
        self.start_cp = start_cp
        self.end_cp = end_cp
        self.direct_char = direct_char
        self.char_style_id = char_style_id
        self.clear_char_style = clear_char_style

    def _apply(self, doc: DocumentModel) -> None:
        doc.apply_char_format(
            self.start_cp,
            self.end_cp,
            direct_char=self.direct_char,
            char_style_id=self.char_style_id,
            clear_char_style=self.clear_char_style,
        )


class FormatParaCommand(_SnapshotCommand):
    """Apply paragraph style and/or paragraph properties to target paragraphs."""

    def __init__(
        self,
        para_indices: list[int],
        direct_para: ParaProps | None = None,
        style_id: str | None = None,
        description: str = "Format Paragraph",
    ) -> None:
        super().__init__(description=description)
        self.para_indices = list(para_indices)
        self.direct_para = direct_para
        self.style_id = style_id

    def _apply(self, doc: DocumentModel) -> None:
        doc.apply_para_format(
            self.para_indices,
            direct_para=self.direct_para,
            style_id=self.style_id,
        )


class UpdateSectionCommand(_SnapshotCommand):
    """Update page setup / margins / headers / footers."""

    def __init__(self, new_section: SectionProps, description: str = "Page Setup") -> None:
        super().__init__(description=description)
        self.new_section = new_section

    def _apply(self, doc: DocumentModel) -> None:
        doc.section = self.new_section


class CommandHistory:
    """Bounded Undo/Redo stack with smart typing coalescing."""

    def __init__(self, max_depth: int = 500) -> None:
        self._max_depth = max_depth
        self._undo_stack: list[Command] = []
        self._redo_stack: list[Command] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    @property
    def undo_label(self) -> str:
        return self._undo_stack[-1].description if self._undo_stack else ""

    @property
    def redo_label(self) -> str:
        return self._redo_stack[-1].description if self._redo_stack else ""

    def execute(self, cmd: Command, doc: DocumentModel) -> None:
        """Execute cmd on doc and push or coalesce onto the undo stack."""
        cmd.execute(doc)
        self._redo_stack.clear()
        if self._undo_stack and self._undo_stack[-1].can_merge(cmd):
            self._undo_stack[-1].merge(cmd, doc)
            return
        self._undo_stack.append(cmd)
        if len(self._undo_stack) > self._max_depth:
            self._undo_stack.pop(0)

    def undo(self, doc: DocumentModel) -> bool:
        """Undo the most recent command; return True if an operation was undone."""
        if not self._undo_stack:
            return False
        cmd = self._undo_stack.pop()
        cmd.undo(doc)
        self._redo_stack.append(cmd)
        return True

    def redo(self, doc: DocumentModel) -> bool:
        """Redo the most recently undone command; return True if an operation was redone."""
        if not self._redo_stack:
            return False
        cmd = self._redo_stack.pop()
        cmd.execute(doc)
        self._undo_stack.append(cmd)
        return True

    def clear(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
