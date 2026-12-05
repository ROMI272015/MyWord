"""End-to-end tests for dynamic fields, Table of Contents, and multi-page .docx workflows."""

import os
import tempfile
import unittest
from datetime import datetime

from core.commands import CommandHistory, FormatCharCommand, FormatParaCommand
from core.document_model import DocumentModel
from core.fields import build_table_of_contents, evaluate_field_tokens
from core.properties import CharProps, ParaProps
from formats.ooxml_reader import read_docx
from formats.ooxml_writer import write_docx
from layout.metrics import MockTextMeasurer
from layout.paginator import Paginator


class TestFieldsAndE2E(unittest.TestCase):
    def test_field_token_evaluation(self) -> None:
        rendered = evaluate_field_tokens(
            "{TITLE} | Page {PAGE} of {NUMPAGES} | {WORDS} words | {DATE}",
            page_num=2,
            total_pages=5,
            word_count=120,
            title="My Book",
            now=datetime(2026, 12, 4, 21, 0),
        )
        self.assertEqual(rendered, "My Book | Page 2 of 5 | 120 words | December 04, 2026")

    def test_table_of_contents_multi_page(self) -> None:
        doc = DocumentModel("My Book\nChapter 1\nIntro text\nChapter 2\nMore text")
        doc.apply_para_format([0], style_id="Title")
        doc.apply_para_format([1], style_id="Heading1")
        doc.apply_para_format([3], style_id="Heading1", direct_para=ParaProps(page_break_before=True))

        layout = Paginator().paginate(doc, MockTextMeasurer())
        self.assertEqual(layout.page_count, 2)
        self.assertEqual(layout.pages[0].header_text, "")
        self.assertEqual(layout.pages[1].footer_text, "Page 2 of 2")

        toc = build_table_of_contents(doc, layout)
        self.assertIn("Chapter 1\tPage 1", toc)
        self.assertIn("Chapter 2\tPage 2", toc)

    def test_end_to_end_save_reload_repaginate(self) -> None:
        doc = DocumentModel("Annual Report\nExecutive Summary\nKey points:\nRevenue grew\nCosts fell")
        hist = CommandHistory()
        hist.execute(FormatParaCommand([0], style_id="Title"), doc)
        hist.execute(FormatParaCommand([1], style_id="Heading1"), doc)
        hist.execute(FormatParaCommand([3, 4], direct_para=ParaProps(list_type="number")), doc)
        hist.execute(FormatCharCommand(0, 6, direct_char=CharProps(bold=True, color="#1F3864")), doc)

        measurer = MockTextMeasurer()
        layout1 = Paginator().paginate(doc, measurer)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.docx")
            write_docx(doc, path)
            reloaded = read_docx(path)
            layout2 = Paginator().paginate(reloaded, measurer)

            self.assertEqual(layout1.page_count, layout2.page_count)
            self.assertEqual(reloaded.get_text(), doc.get_text())
            self.assertEqual(reloaded.paragraphs[1].style_id, "Heading1")
            self.assertEqual(layout2.pages[0].lines[3].list_marker, "1.")
            self.assertEqual(layout2.pages[0].lines[4].list_marker, "2.")


if __name__ == "__main__":
    unittest.main()
