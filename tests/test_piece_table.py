"""Tests for PieceTable operations and snapshot restore."""

import unittest

from core.piece_table import PieceTable


class TestPieceTable(unittest.TestCase):
    def test_insert_middle_and_coalesce(self) -> None:
        pt = PieceTable("Hello World")
        pt.insert(5, ",")
        self.assertEqual(pt.get_text(), "Hello, World")
        self.assertEqual(pt.length, 12)

        # Typing sequentially at the end of an append piece should coalesce.
        pt.insert(12, "!")
        count_before = len(pt.pieces)
        pt.insert(13, "?")
        self.assertEqual(pt.get_text(), "Hello, World!?")
        self.assertEqual(len(pt.pieces), count_before)

    def test_delete_across_pieces(self) -> None:
        pt = PieceTable("abcdefghij")
        pt.insert(5, "XYZ")  # abcdeXYZfghij
        deleted = pt.delete(3, 6)  # deletes "deXYZf"
        self.assertEqual(deleted, "deXYZf")
        self.assertEqual(pt.get_text(), "abcghij")
        self.assertEqual(pt.length, 7)

    def test_snapshot_and_restore(self) -> None:
        pt = PieceTable("Alpha")
        snap1 = pt.snapshot_pieces()
        pt.insert(5, " Beta")
        snap2 = pt.snapshot_pieces()
        pt.delete(0, 6)
        self.assertEqual(pt.get_text(), "Beta")

        pt.restore_pieces(snap2)
        self.assertEqual(pt.get_text(), "Alpha Beta")
        pt.restore_pieces(snap1)
        self.assertEqual(pt.get_text(), "Alpha")


if __name__ == "__main__":
    unittest.main()
