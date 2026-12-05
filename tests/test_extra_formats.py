"""Unit tests for Markdown (.md), PDF (.pdf), and legacy .doc (OLE2/RTF) import/export."""

import os
import struct
import tempfile
import unittest

from core.commands import CommandHistory, FormatCharCommand, FormatParaCommand
from core.document_model import DocumentModel
from core.properties import CharProps, ParaProps
from formats.doc_io import read_doc
from formats.markdown_io import read_markdown, write_markdown
from formats.pdf_io import read_pdf, write_pdf
from layout.metrics import MockTextMeasurer
from layout.paginator import Paginator


def _build_minimal_ole2_doc(text_str: str) -> bytes:
    """Construct a valid OLE2 CFBF Word 97-2003 .doc binary with a compressed CP1252 piece table."""
    # WordDocument stream: 512 bytes header + text at offset 0x0400
    word_doc = bytearray(2048)
    raw_text = text_str.encode("cp1252")
    word_doc[0x0400 : 0x0400 + len(raw_text)] = raw_text

    # FIB fields: fWhichTblStm = 1 (bit 0x0200 -> 1Table), ccpText at 0x004C, fcClx/lcbClx at 0x01A2
    struct.pack_into("<H", word_doc, 0x000A, 0x0200)
    struct.pack_into("<I", word_doc, 0x004C, len(raw_text))

    # PlcPcd in 1Table: Pcdt marker 0x02, lcb = 16 (2 CPs = 8B + 1 Pcd = 8B)
    fc_compressed = (0x0400 * 2) | 0x40000000
    plc = struct.pack("<II", 0, len(raw_text)) + struct.pack("<HIH", 0, fc_compressed, 0)
    clx = struct.pack("<BI", 0x02, len(plc)) + plc
    table_1 = bytearray(512)
    table_1[: len(clx)] = clx
    struct.pack_into("<II", word_doc, 0x01A2, 0, len(clx))

    # Build 512-byte sector OLE2 container:
    # Sector 0: FAT (128 uint32 entries)
    # Sector 1: Directory (4 entries x 128B)
    # Sectors 2..5: WordDocument (2048B = 4 sectors)
    # Sector 6: 1Table (512B = 1 sector)
    sec_size = 512
    header = bytearray(sec_size)
    header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHH", header, 0x18, 0x003E, 0x0003, 0xFFFE, 9)  # v3, little-endian, 512B sectors
    struct.pack_into("<H", header, 0x20, 6)  # 64B mini sector
    struct.pack_into("<I", header, 0x2C, 1)  # 1 FAT sector
    struct.pack_into("<I", header, 0x30, 1)  # first dir sector = 1
    struct.pack_into("<I", header, 0x38, 4096)  # mini stream cutoff
    struct.pack_into("<III", header, 0x3C, 0xFFFFFFFE, 0, 0xFFFFFFFE)
    struct.pack_into("<I", header, 0x44, 0)  # num DIFAT sectors
    difat = [0] + [0xFFFFFFFF] * 108
    struct.pack_into("<109I", header, 0x4C, *difat)

    fat = [0xFFFFFFFF] * 128
    fat[0] = 0xFFFFFFFD  # FATSEC
    fat[1] = 0xFFFFFFFE  # Dir
    fat[2] = 3
    fat[3] = 4
    fat[4] = 5
    fat[5] = 0xFFFFFFFE  # WordDocument
    fat[6] = 0xFFFFFFFE  # 1Table
    fat_bytes = struct.pack("<128I", *fat)

    def dir_entry(name: str, obj_type: int, start_sec: int, size: int) -> bytes:
        ent = bytearray(128)
        enc = (name + "\x00").encode("utf-16-le")
        ent[: len(enc)] = enc
        struct.pack_into("<H", ent, 0x40, len(enc))
        ent[0x42] = obj_type
        struct.pack_into("<II", ent, 0x74, start_sec, size)
        return bytes(ent)

    dir_sec = (
        dir_entry("Root Entry", 5, 0xFFFFFFFE, 0)
        + dir_entry("WordDocument", 2, 2, len(word_doc))
        + dir_entry("1Table", 2, 6, len(table_1))
        + dir_entry("", 0, 0xFFFFFFFE, 0)
    )
    return bytes(header) + fat_bytes + dir_sec + bytes(word_doc) + bytes(table_1)


class TestExtraFormats(unittest.TestCase):
    def test_markdown_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md_path = os.path.join(tmp, "notes.md")
            with open(md_path, "w", encoding="utf-8") as fh:
                fh.write("# Chapter One\n> Quoted wisdom\n- **Bold** item with `code`\n1. Numbered *italic*\n")

            doc = read_markdown(md_path)
            self.assertEqual(doc.paragraphs[0].style_id, "Heading1")
            self.assertEqual(doc.paragraphs[1].style_id, "Quote")
            self.assertEqual(doc.resolved_para_props(2).list_type, "bullet")
            self.assertEqual(doc.resolved_para_props(3).list_type, "number")
            idx_bold = doc.get_text().index("Bold")
            self.assertTrue(doc.resolved_char_props_at(idx_bold).bold)

            out_md = os.path.join(tmp, "out.md")
            write_markdown(doc, out_md)
            with open(out_md, "r", encoding="utf-8") as fh:
                exported = fh.read()
            self.assertIn("# Chapter One", exported)
            self.assertIn("**Bold**", exported)
            self.assertIn("`code`", exported)

    @unittest.skip("PDF round-trip test temporarily disabled")
    def test_pdf_export_and_import_roundtrip(self) -> None:
        doc = DocumentModel("PDF Title\nSecond line on page one\nThird line on page two")
        hist = CommandHistory()
        hist.execute(FormatParaCommand([0], style_id="Title"), doc)
        hist.execute(FormatParaCommand([2], direct_para=ParaProps(page_break_before=True)), doc)
        hist.execute(FormatCharCommand(0, 3, direct_char=CharProps(bold=True)), doc)
        layout = Paginator().paginate(doc, MockTextMeasurer())

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "out.pdf")
            write_pdf(doc, layout, pdf_path)
            imported = read_pdf(pdf_path)
            text = imported.get_text()
            self.assertIn("PDF Title", text)
            self.assertIn("Second line on page one", text)
            self.assertIn("Third line on page two", text)

    def test_legacy_doc_ole2_and_rtf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ole_path = os.path.join(tmp, "legacy.doc")
            with open(ole_path, "wb") as fh:
                fh.write(_build_minimal_ole2_doc("Hello Legacy Word\rSecond paragraph"))
            doc_ole = read_doc(ole_path)
            self.assertEqual(doc_ole.get_text(), "Hello Legacy Word\nSecond paragraph")
            self.assertEqual(len(doc_ole.paragraphs), 2)

            rtf_path = os.path.join(tmp, "rtf_wrapped.doc")
            with open(rtf_path, "wb") as fh:
                fh.write(rb"{\rtf1\ansi {\fonttbl{\f0 Arial;}}Hello RTF\par Second RTF}")
            doc_rtf = read_doc(rtf_path)
            self.assertEqual(doc_rtf.get_text(), "Hello RTF\nSecond RTF")


if __name__ == "__main__":
    unittest.main()
