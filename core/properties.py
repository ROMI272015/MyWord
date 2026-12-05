"""Sparse formatting properties for characters, paragraphs, and page sections."""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Literal, TypeVar

T = TypeVar("T")

Alignment = Literal["left", "center", "right", "justify"]
ListType = Literal["none", "bullet", "number"]


def _merge_dataclass(base: T, override: T | None) -> T:
    """Return a copy of base with every non-None field from override applied."""
    if override is None:
        return base
    merged_values = {}
    for f in fields(base):  # type: ignore[arg-type]
        ov_val = getattr(override, f.name)
        merged_values[f.name] = ov_val if ov_val is not None else getattr(base, f.name)
    return type(base)(**merged_values)  # type: ignore[call-arg]


@dataclass(frozen=True)
class CharProps:
    """Sparse character-level formatting properties (None = inherit)."""

    font_family: str | None = None
    font_size: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strikethrough: bool | None = None
    color: str | None = None
    highlight: str | None = None
    superscript: bool | None = None
    subscript: bool | None = None

    def merge(self, override: CharProps | None) -> CharProps:
        """Return a new CharProps with non-None fields from override taking precedence."""
        return _merge_dataclass(self, override)

    def is_empty(self) -> bool:
        """Return True when no character property is explicitly set."""
        return self == CharProps()


@dataclass(frozen=True)
class ParaProps:
    """Sparse paragraph-level formatting properties (None = inherit)."""

    alignment: Alignment | None = None
    space_before: float | None = None
    space_after: float | None = None
    line_spacing: float | None = None
    left_indent: float | None = None
    right_indent: float | None = None
    first_line_indent: float | None = None
    keep_with_next: bool | None = None
    keep_together: bool | None = None
    widow_control: bool | None = None
    page_break_before: bool | None = None
    list_type: ListType | None = None
    list_level: int | None = None

    def merge(self, override: ParaProps | None) -> ParaProps:
        """Return a new ParaProps with non-None fields from override taking precedence."""
        return _merge_dataclass(self, override)

    def is_empty(self) -> bool:
        """Return True when no paragraph property is explicitly set."""
        return self == ParaProps()


@dataclass(frozen=True)
class SectionProps:
    """Page geometry and running header/footer definitions (dimensions in points)."""

    page_name: str = "A4"
    page_width: float = 595.28
    page_height: float = 841.89
    margin_top: float = 72.0
    margin_bottom: float = 72.0
    margin_left: float = 72.0
    margin_right: float = 72.0
    header_text: str = ""
    footer_text: str = "Page {PAGE} of {NUMPAGES}"

    @property
    def content_width(self) -> float:
        """Printable width inside left/right margins (in points)."""
        return max(72.0, self.page_width - self.margin_left - self.margin_right)

    @property
    def content_height(self) -> float:
        """Printable height inside top/bottom margins (in points)."""
        return max(72.0, self.page_height - self.margin_top - self.margin_bottom)

    @classmethod
    def a4(cls, **kwargs: object) -> SectionProps:
        """Standard A4 portrait page (210mm x 297mm)."""
        return cls(page_name="A4", page_width=595.28, page_height=841.89, **kwargs)  # type: ignore[arg-type]

    @classmethod
    def letter(cls, **kwargs: object) -> SectionProps:
        """Standard US Letter portrait page (8.5in x 11in)."""
        return cls(page_name="Letter", page_width=612.0, page_height=792.0, **kwargs)  # type: ignore[arg-type]
