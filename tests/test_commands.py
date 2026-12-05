"""Tests for DocumentModel editing, formatting spans, and Undo/Redo."""

import unittest

from core.commands import (
    CommandHistory,
    DeleteTextCommand,
    FormatCharCommand,
    FormatParaCommand,
    InsertTextCommand,
)
from core.document_model import DocumentModel
from core.properties import CharProps, ParaProps


class TestCommandsAndDocument(unittest.TestCase):
    def test_typing_coalesce_and_undo_redo(self) -> None:
        doc = DocumentModel()
        hist = CommandHistory()

        for i, ch in enumerate("Hello"):
            hist.execute(InsertTextCommand(i, ch, coalesce=True), doc)
        # Space breaks coalesce boundary
        hist.execute(InsertTextCommand(5, " ", coalesce=True), doc)
        for offset, ch in enumerate("World"):
            hist.execute(InsertTextCommand(6 + offset, ch, coalesce=True), doc)

        self.assertEqual(doc.get_text(), "Hello World")
        self.assertTrue(hist.undo(doc))
        self.assertEqual(doc.get_text(), "Hello ")
        self.assertTrue(hist.undo(doc))
        self.assertEqual(doc.get_text(), "Hello")
        self.assertTrue(hist.undo(doc))
        self.assertEqual(doc.get_text(), "")
        self.assertTrue(hist.redo(doc))
        self.assertEqual(doc.get_text(), "Hello")

    def test_paragraph_split_next_style_and_merge(self) -> None:
        doc = DocumentModel("Title Line")
        hist = CommandHistory()

        hist.execute(FormatParaCommand([0], style_id="Heading1"), doc)
        # Pressing Enter at end of Heading1 transitions next paragraph to Normal
        hist.execute(InsertTextCommand(len("Title Line"), "\n"), doc)
        self.assertEqual(len(doc.paragraphs), 2)
        self.assertEqual(doc.paragraphs[0].style_id, "Heading1")
        self.assertEqual(doc.paragraphs[1].style_id, "Normal")

        # Deleting the newline merges paragraphs back
        hist.execute(DeleteTextCommand(len("Title Line"), 1), doc)
        self.assertEqual(len(doc.paragraphs), 1)
        self.assertEqual(doc.paragraphs[0].style_id, "Heading1")

        # Undo restores both paragraphs
        hist.undo(doc)
        self.assertEqual(len(doc.paragraphs), 2)

    def test_run_splitting_and_inheritance(self) -> None:
        doc = DocumentModel("Hello World")
        hist = CommandHistory()

        hist.execute(FormatCharCommand(0, 5, direct_char=CharProps(bold=True)), doc)
        hist.execute(FormatCharCommand(3, 8, direct_char=CharProps(italic=True)), doc)

        runs = doc.iter_paragraph_runs(0)
        # Expected chunks: "Hel" (bold), "lo" (bold+italic), " Wo" (italic), "rld" (default)
        self.assertEqual([r[2] for r in runs], ["Hel", "lo", " Wo", "rld"])
        self.assertTrue(runs[0][3].bold)
        self.assertFalse(runs[0][3].italic)
        self.assertTrue(runs[1][3].bold and runs[1][3].italic)
        self.assertFalse(runs[2][3].bold)
        self.assertTrue(runs[2][3].italic)
        self.assertFalse(runs[3][3].bold or runs[3][3].italic)

        # Typing right after "lo" (cp=5) inherits bold+italic
        hist.execute(InsertTextCommand(5, "!"), doc)
        self.assertEqual(doc.get_text(), "Hello! World")
        self.assertTrue(doc.resolved_char_props_at(5).bold)
        self.assertTrue(doc.resolved_char_props_at(5).italic)

    def test_direct_para_format_undo(self) -> None:
        doc = DocumentModel("A\nB")
        hist = CommandHistory()
        hist.execute(FormatParaCommand([1], direct_para=ParaProps(alignment="center")), doc)
        self.assertEqual(doc.resolved_para_props(1).alignment, "center")
        hist.undo(doc)
        self.assertEqual(doc.resolved_para_props(1).alignment, "left")


if __name__ == "__main__":
    unittest.main()
