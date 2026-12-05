"""Font measurement abstractions decoupling layout/pagination from Tkinter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from core.properties import CharProps


@dataclass(frozen=True)
class FontMetrics:
    """Vertical font metrics in points."""

    ascent: float
    descent: float
    line_height: float


class TextMeasurer(Protocol):
    """Abstract text measurement interface for headless testing and UI rendering."""

    def measure_width(self, text: str, char_props: CharProps) -> float:
        """Return horizontal advance width of text in points."""

    def font_metrics(self, char_props: CharProps) -> FontMetrics:
        """Return ascent, descent, and line height in points."""

    def char_x_offsets(self, text: str, char_props: CharProps) -> list[float]:
        """Return cumulative x offsets [0.0, ..., width] of length len(text) + 1."""


class MockTextMeasurer:
    """Deterministic headless measurer (in points) for unit tests."""

    def __init__(self, width_factor: float = 0.55) -> None:
        self._width_factor = width_factor

    def _char_width(self, ch: str, char_props: CharProps) -> float:
        size = char_props.font_size or 11.0
        scale = 1.08 if char_props.bold else 1.0
        if char_props.font_family == "Consolas":
            return size * 0.60 * scale
        if ch == " ":
            return size * 0.30 * scale
        if ch in "ilI.,;:'!|":
            return size * 0.28 * scale
        if ch in "mwMW@":
            return size * 0.80 * scale
        return size * self._width_factor * scale

    def measure_width(self, text: str, char_props: CharProps) -> float:
        return sum(self._char_width(ch, char_props) for ch in text)

    def font_metrics(self, char_props: CharProps) -> FontMetrics:
        size = char_props.font_size or 11.0
        ascent = size * 0.90
        descent = size * 0.25
        return FontMetrics(ascent=ascent, descent=descent, line_height=ascent + descent)

    def char_x_offsets(self, text: str, char_props: CharProps) -> list[float]:
        offsets = [0.0]
        acc = 0.0
        for ch in text:
            acc += self._char_width(ch, char_props)
            offsets.append(acc)
        return offsets


class TkTextMeasurer:
    """Tkinter Font-backed measurer translating native pixels to logical points."""

    def __init__(self, px_per_pt: float) -> None:
        import tkinter.font as tkfont

        self._tkfont = tkfont
        self._px_per_pt = max(0.5, px_per_pt)
        self._cache: dict[tuple[str, int, bool, bool], object] = {}

    def _get_font(self, char_props: CharProps):
        family = char_props.font_family or "Segoe UI"
        size_pt = char_props.font_size or 11.0
        if char_props.superscript or char_props.subscript:
            size_pt *= 0.68
        # Measure at a crisp integer point size scaled by 1.0 for accurate screen kerning.
        size_key = max(6, int(round(size_pt)))
        bold = bool(char_props.bold)
        italic = bool(char_props.italic)
        key = (family, size_key, bold, italic)
        font_obj = self._cache.get(key)
        if font_obj is None:
            font_obj = self._tkfont.Font(
                family=family,
                size=size_key,
                weight="bold" if bold else "normal",
                slant="italic" if italic else "roman",
            )
            self._cache[key] = font_obj
        return font_obj

    def measure_width(self, text: str, char_props: CharProps) -> float:
        if not text:
            return 0.0
        font_obj = self._get_font(char_props)
        return font_obj.measure(text) / self._px_per_pt

    def font_metrics(self, char_props: CharProps) -> FontMetrics:
        font_obj = self._get_font(char_props)
        m = font_obj.metrics()
        ascent = m["ascent"] / self._px_per_pt
        descent = m["descent"] / self._px_per_pt
        linespace = m["linespace"] / self._px_per_pt
        return FontMetrics(ascent=ascent, descent=descent, line_height=linespace)

    def char_x_offsets(self, text: str, char_props: CharProps) -> list[float]:
        if not text:
            return [0.0]
        font_obj = self._get_font(char_props)
        px = self._px_per_pt
        # Prefix measurement preserves kerning and ligatures cleanly.
        return [0.0] + [font_obj.measure(text[: i + 1]) / px for i in range(len(text))]
