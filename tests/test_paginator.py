"""Headless unit tests for line breaking, pagination flow rules, and hit-testing."""

import unittest

from core.commands import CommandHistory, FormatParaCommand, InsertTextCommand
from core.document_model import DocumentModel
from core.properties import ParaProps, SectionProps
from layout.metrics import MockTextMeasurer
from layout.paginator import Paginator


class TestPaginator(unittest.TestCase):
    def test_line_wrapping_and_hit_test_roundtrip(self) -> None:
        doc = DocumentModel("The quick brown fox jumps over the lazy dog repeatedly in a paragraph.")
        measurer = MockTextMeasurer()
        layout = Paginator().paginate(doc, measurer)

        self.assertEqual(layout.page_count, 1)
        lines = layout.pages[0].lines
        self.assertGreaterEqual(len(lines), 1)

        # Every character position maps to coordinates that hit-test back cleanly.
        for cp in (0, 5, 16, len(doc.get_text())):
            p_idx, _l_idx, x_pt, y_pt, h_pt = layout.locate_cp(cp, measurer)
            hit_cp = layout.hit_test(p_idx, x_pt, y_pt + h_pt / 2.0, measurer)
            self.assertEqual(hit_cp, cp)

    def test_keep_with_next_moves_heading_with_body(self) -> None:
        # Use a short custom page height so Heading1 lands near bottom and must follow body to page 2.
        doc = DocumentModel("Line1\nLine2\nLine3\nMy Heading\nBody paragraph text")
        doc.section = SectionProps(
            page_width=400.0,
            page_height=140.0,
            margin_top=20.0,
            margin_bottom=20.0,
            margin_left=20.0,
            margin_right=20.0,
        )
        hist = CommandHistory()
        hist.execute(FormatParaCommand([3], style_id="Heading1"), doc)
        # Ensure normal paragraphs have small spacing so 3 lines fit on page 1, heading triggers break.
        hist.execute(
            FormatParaCommand([0, 1, 2, 4], direct_para=ParaProps(space_after=4.0)),
            doc,
        )

        layout = Paginator().paginate(doc, MockTextMeasurer())
        self.assertGreaterEqual(layout.page_count, 2)
        page2_paras = {ln.para_idx for ln in layout.pages[1].lines}
        self.assertIn(3, page2_paras)
        self.assertIn(4, page2_paras)

    def test_page_break_before_and_footer_fields(self) -> None:
        doc = DocumentModel("Page One\nPage Two")
        doc.apply_para_format([1], direct_para=ParaProps(page_break_before=True))
        layout = Paginator().paginate(doc, MockTextMeasurer())

        self.assertEqual(layout.page_count, 2)
        self.assertEqual(layout.pages[0].footer_text, "Page 1 of 2")
        self.assertEqual(layout.pages[1].footer_text, "Page 2 of 2")

    def test_numbered_list_markers(self) -> None:
        doc = DocumentModel("First\nSecond\nBreak\nRestart")
        doc.apply_para_format([0, 1, 3], direct_para=ParaProps(list_type="number", list_level=0))
        layout = Paginator().paginate(doc, MockTextMeasurer())
        markers = [ln.list_marker for ln in layout.pages[0].lines]
        self.assertEqual(markers, ["1.", "2.", None, "1."])


if __name__ == "__main__":
    unittest.main()
