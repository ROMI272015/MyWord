"""Tests for style registry and Word-like formatting cascade."""

import unittest

from core.properties import CharProps, ParaProps
from core.styles import Style, StyleRegistry


class TestStyles(unittest.TestCase):
    def test_cascade_precedence(self) -> None:
        reg = StyleRegistry()
        # Heading1 inherits Normal -> docDefaults, sets font_size=18, bold=True
        resolved = reg.resolve_char_props(
            para_style_id="Heading1",
            char_style_id="Code",
            direct_char=CharProps(color="#00AA00"),
        )
        self.assertEqual(resolved.font_size, 10.0)  # Code overrides Heading1 size
        self.assertEqual(resolved.font_family, "Consolas")
        self.assertTrue(resolved.bold)  # Inherited from Heading1
        self.assertEqual(resolved.color, "#00AA00")  # Direct override wins

    def test_cycle_guard(self) -> None:
        reg = StyleRegistry()
        reg.register(Style("A", "A", "paragraph", based_on="B", para_props=ParaProps(left_indent=10.0)))
        reg.register(Style("B", "B", "paragraph", based_on="A", para_props=ParaProps(right_indent=20.0)))
        props = reg.resolve_para_props("A")
        self.assertEqual(props.left_indent, 10.0)
        self.assertEqual(props.right_indent, 20.0)


if __name__ == "__main__":
    unittest.main()
