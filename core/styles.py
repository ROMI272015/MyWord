"""Style definitions and Word-like formatting inheritance cascade."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.properties import CharProps, ParaProps

StyleKind = Literal["paragraph", "character"]


@dataclass(frozen=True)
class Style:
    """Named paragraph or character style supporting basedOn inheritance."""

    style_id: str
    name: str
    kind: StyleKind
    based_on: str | None = None
    next_style: str | None = None
    char_props: CharProps = CharProps()
    para_props: ParaProps = ParaProps()


DEFAULT_DOC_CHAR = CharProps(
    font_family="Segoe UI",
    font_size=11.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#1A1A1A",
    highlight=None,
    superscript=False,
    subscript=False,
)

DEFAULT_DOC_PARA = ParaProps(
    alignment="left",
    space_before=0.0,
    space_after=8.0,
    line_spacing=1.15,
    left_indent=0.0,
    right_indent=0.0,
    first_line_indent=0.0,
    keep_with_next=False,
    keep_together=False,
    widow_control=True,
    page_break_before=False,
    list_type="none",
    list_level=0,
)


class StyleRegistry:
    """Maintains built-in and custom styles and resolves the formatting cascade."""

    def __init__(self) -> None:
        self.doc_default_char: CharProps = DEFAULT_DOC_CHAR
        self.doc_default_para: ParaProps = DEFAULT_DOC_PARA
        self._styles: dict[str, Style] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        builtins = [
            Style(
                style_id="Normal",
                name="Normal",
                kind="paragraph",
                next_style="Normal",
            ),
            Style(
                style_id="Title",
                name="Title",
                kind="paragraph",
                based_on="Normal",
                next_style="Subtitle",
                char_props=CharProps(font_size=26.0, bold=True, color="#1F3864"),
                para_props=ParaProps(space_before=6.0, space_after=4.0, keep_with_next=True),
            ),
            Style(
                style_id="Subtitle",
                name="Subtitle",
                kind="paragraph",
                based_on="Normal",
                next_style="Normal",
                char_props=CharProps(font_size=13.0, italic=True, color="#595959"),
                para_props=ParaProps(space_after=12.0, keep_with_next=True),
            ),
            Style(
                style_id="Heading1",
                name="Heading 1",
                kind="paragraph",
                based_on="Normal",
                next_style="Normal",
                char_props=CharProps(font_size=18.0, bold=True, color="#2F5496"),
                para_props=ParaProps(
                    space_before=14.0, space_after=4.0, keep_with_next=True, keep_together=True
                ),
            ),
            Style(
                style_id="Heading2",
                name="Heading 2",
                kind="paragraph",
                based_on="Normal",
                next_style="Normal",
                char_props=CharProps(font_size=14.0, bold=True, color="#2F5496"),
                para_props=ParaProps(
                    space_before=10.0, space_after=3.0, keep_with_next=True, keep_together=True
                ),
            ),
            Style(
                style_id="Heading3",
                name="Heading 3",
                kind="paragraph",
                based_on="Normal",
                next_style="Normal",
                char_props=CharProps(font_size=12.0, bold=True, color="#1F3763"),
                para_props=ParaProps(space_before=8.0, space_after=2.0, keep_with_next=True),
            ),
            Style(
                style_id="Quote",
                name="Quote",
                kind="paragraph",
                based_on="Normal",
                next_style="Normal",
                char_props=CharProps(italic=True, color="#404040"),
                para_props=ParaProps(left_indent=28.0, right_indent=28.0, space_before=6.0, space_after=8.0),
            ),
            Style(
                style_id="Emphasis",
                name="Emphasis",
                kind="character",
                char_props=CharProps(italic=True),
            ),
            Style(
                style_id="Strong",
                name="Strong",
                kind="character",
                char_props=CharProps(bold=True),
            ),
            Style(
                style_id="Code",
                name="Code",
                kind="character",
                char_props=CharProps(font_family="Consolas", font_size=10.0, color="#8B1E3F"),
            ),
        ]
        for style in builtins:
            self._styles[style.style_id] = style

    def register(self, style: Style) -> None:
        """Add or replace a style definition."""
        self._styles[style.style_id] = style

    def get(self, style_id: str) -> Style | None:
        """Return a style by ID or None if missing."""
        return self._styles.get(style_id)

    def list_styles(self, kind: StyleKind | None = None) -> list[Style]:
        """Return registered styles, optionally filtered by paragraph/character kind."""
        styles = list(self._styles.values())
        if kind is None:
            return styles
        return [s for s in styles if s.kind == kind]

    def _style_chain(self, style_id: str | None) -> list[Style]:
        """Return style inheritance chain ordered root-first (base -> derived)."""
        chain: list[Style] = []
        visited: set[str] = set()
        curr_id = style_id
        while curr_id and curr_id not in visited:
            visited.add(curr_id)
            style = self._styles.get(curr_id)
            if style is None:
                break
            chain.append(style)
            curr_id = style.based_on
        chain.reverse()
        return chain

    def resolve_para_props(
        self, para_style_id: str = "Normal", direct_para: ParaProps | None = None
    ) -> ParaProps:
        """Resolve effective paragraph properties: docDefaults -> paraStyle chain -> direct."""
        resolved = self.doc_default_para
        for style in self._style_chain(para_style_id):
            resolved = resolved.merge(style.para_props)
        return resolved.merge(direct_para)

    def resolve_char_props(
        self,
        para_style_id: str = "Normal",
        char_style_id: str | None = None,
        direct_char: CharProps | None = None,
    ) -> CharProps:
        """Resolve character props: docDefaults -> paraStyle -> charStyle -> direct."""
        resolved = self.doc_default_char
        for style in self._style_chain(para_style_id):
            resolved = resolved.merge(style.char_props)
        for style in self._style_chain(char_style_id):
            resolved = resolved.merge(style.char_props)
        return resolved.merge(direct_char)
