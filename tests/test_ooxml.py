"""Round-trip OOXML (.docx) and AutoRecover / lock-file tests."""

import os
import tempfile
import unittest
import zipfile

from core.commands import CommandHistory, FormatCharCommand, FormatParaCommand, InsertTextCommand
from core.document_model import DocumentModel
from core.properties import CharProps, ParaProps, SectionProps
from formats.ooxml_reader import read_docx
from formats.ooxml_writer import write_docx
from formats.recovery import AutoRecoverManager, LockFileManager


class TestOOXMLAndRecovery(unittest.TestCase):
    def test_docx_roundtrip(self) -> None:
        doc = DocumentModel("Document Title\nFirst bullet item\nBody with bold and colored text.")
        hist = CommandHistory()
        hist.execute(FormatParaCommand([0], style_id="Title"), doc)
        hist.execute(
            FormatParaCommand([1], direct_para=ParaProps(list_type="bullet", alignment="left")),
            doc,
        )
        hist.execute(
            FormatParaCommand([2], direct_para=ParaProps(alignment="justify", space_after=12.0)),
            doc,
        )
        # "bold" in paragraph 2
        idx_bold = doc.get_text().index("bold")
        hist.execute(
            FormatCharCommand(idx_bold, idx_bold + 4, direct_char=CharProps(bold=True, color="#C00000")),
            doc,
        )
        doc.section = SectionProps.letter(header_text="My Header", footer_text="Page {PAGE} of {NUMPAGES}")

        with tempfile.TemporaryDirectory() as tmp:
            out_path = os.path.join(tmp, "sample.docx")
            write_docx(doc, out_path)

            with zipfile.ZipFile(out_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("[Content_Types].xml", names)
                self.assertIn("word/document.xml", names)
                self.assertIn("word/styles.xml", names)
                self.assertIn("word/numbering.xml", names)

            loaded = read_docx(out_path)
            self.assertEqual(loaded.get_text(), doc.get_text())
            self.assertEqual(loaded.paragraphs[0].style_id, "Title")
            self.assertEqual(loaded.resolved_para_props(1).list_type, "bullet")
            self.assertEqual(loaded.resolved_para_props(2).alignment, "justify")
            self.assertTrue(loaded.resolved_char_props_at(idx_bold).bold)
            self.assertEqual(loaded.resolved_char_props_at(idx_bold).color, "#C00000")
            self.assertEqual(loaded.section.page_name, "Letter")
            self.assertEqual(loaded.section.header_text, "My Header")
            self.assertEqual(loaded.section.footer_text, "Page {PAGE} of {NUMPAGES}")

    def test_autorecover_and_lock_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            doc_path = os.path.join(tmp, "notes.docx")
            lock_mgr = LockFileManager()
            lock_mgr.acquire(doc_path)
            self.assertTrue(os.path.exists(os.path.join(tmp, "~$notes.docx")))
            lock_mgr.release()
            self.assertFalse(os.path.exists(os.path.join(tmp, "~$notes.docx")))

            rec_mgr = AutoRecoverManager(recovery_dir=tmp)
            doc = DocumentModel("Crash-safe text")
            doc.apply_para_format([0], style_id="Heading1")
            rec_mgr.save_snapshot(doc, "session-1")
            restored = rec_mgr.load_snapshot("session-1")
            self.assertIsNotNone(restored)
            assert restored is not None
            self.assertEqual(restored.get_text(), "Crash-safe text")
            self.assertEqual(restored.paragraphs[0].style_id, "Heading1")
            rec_mgr.clear_snapshot("session-1")
            self.assertIsNone(rec_mgr.load_snapshot("session-1"))


if __name__ == "__main__":
    unittest.main()
