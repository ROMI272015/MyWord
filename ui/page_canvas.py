"""Paginated multi-page canvas renderer with caret, selection, and keyboard/mouse input."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable

from core.commands import (
    CommandHistory,
    DeleteTextCommand,
    FormatCharCommand,
    InsertTextCommand,
)
from core.document_model import DocumentModel, Selection
from core.properties import CharProps
from layout.metrics import TkTextMeasurer
from layout.paginator import DocumentLayout, Paginator


class PageCanvas(tk.Frame):
    """Scrollable multi-page paper view driving DocumentModel edits and layout rendering."""

    PAGE_GAP_PT = 20.0
    DESK_PAD_PT = 24.0

    def __init__(
        self,
        parent: tk.Widget,
        doc: DocumentModel,
        history: CommandHistory,
        on_state_changed: Callable[[], None],
        on_save_shortcut: Callable[[], None] | None = None,
        on_open_shortcut: Callable[[], None] | None = None,
        on_find_shortcut: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, bg="#DDE2E8")
        self.doc = doc
        self.history = history
        self.on_state_changed = on_state_changed
        self.on_save_shortcut = on_save_shortcut
        self.on_open_shortcut = on_open_shortcut
        self.on_find_shortcut = on_find_shortcut

        self.px_per_pt = max(0.75, float(self.winfo_fpixels("1p")))
        self.zoom: float = 1.0
        self.show_marks: bool = False
        self.measurer = TkTextMeasurer(self.px_per_pt)
        self.paginator = Paginator()
        self.layout: DocumentLayout = self.paginator.paginate(self.doc, self.measurer)

        self._preferred_x: float | None = None
        self._dragging: bool = False
        self._caret_visible: bool = True
        self._caret_after_id: str | None = None
        self._draw_font_cache: dict[tuple[str, int, bool, bool], tkfont.Font] = {}
        self._page_origins_px: list[tuple[float, float, float, float]] = []

        self.canvas = tk.Canvas(
            self,
            bg="#DDE2E8",
            highlightthickness=0,
            takefocus=True,
            cursor="xterm",
        )
        self.vbar = tk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.hbar = tk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)

        self.vbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.hbar.pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._bind_events()
        self.refresh_layout(scroll_to_caret=False)
        self._schedule_blink()

    def _bind_events(self) -> None:
        c = self.canvas
        c.bind("<Configure>", lambda _e: self.redraw_only())
        c.bind("<Button-1>", self._on_mouse_down)
        c.bind("<B1-Motion>", self._on_mouse_drag)
        c.bind("<ButtonRelease-1>", self._on_mouse_up)
        c.bind("<Double-Button-1>", self._on_double_click)
        c.bind("<Triple-Button-1>", self._on_triple_click)
        c.bind("<MouseWheel>", self._on_mouse_wheel)
        c.bind("<KeyPress>", self._on_key_press)
        c.bind("<FocusIn>", lambda _e: self._reset_blink(True))
        c.bind("<FocusOut>", lambda _e: self._reset_blink(False))

    @property
    def scale(self) -> float:
        return self.px_per_pt * self.zoom

    def set_zoom(self, zoom: float) -> None:
        self.zoom = max(0.5, min(2.2, zoom))
        self.redraw_only()
        self.on_state_changed()

    def set_show_marks(self, show: bool) -> None:
        self.show_marks = show
        self.redraw_only()

    def refresh_layout(self, scroll_to_caret: bool = True) -> None:
        """Re-paginate DocumentModel and redraw all pages."""
        self.layout = self.paginator.paginate(self.doc, self.measurer)
        self.redraw_only()
        if scroll_to_caret:
            self.ensure_caret_visible()
        self.on_state_changed()

    def _get_draw_font(self, char_props: CharProps) -> tkfont.Font:
        family = char_props.font_family or "Segoe UI"
        size_pt = char_props.font_size or 11.0
        if char_props.superscript or char_props.subscript:
            size_pt *= 0.68
        size_key = max(5, int(round(size_pt * self.zoom)))
        bold = bool(char_props.bold)
        italic = bool(char_props.italic)
        key = (family, size_key, bold, italic)
        font_obj = self._draw_font_cache.get(key)
        if font_obj is None:
            font_obj = tkfont.Font(
                family=family,
                size=size_key,
                weight="bold" if bold else "normal",
                slant="italic" if italic else "roman",
            )
            self._draw_font_cache[key] = font_obj
        return font_obj

    def redraw_only(self) -> None:
        """Render current DocumentLayout onto the canvas without re-paginating."""
        c = self.canvas
        c.delete("all")
        self._page_origins_px.clear()

        s = self.scale
        view_w = max(300, c.winfo_width())
        gap_px = self.PAGE_GAP_PT * s
        pad_px = self.DESK_PAD_PT * s

        max_page_w_px = max((p.width * s for p in self.layout.pages), default=595.28 * s)
        total_w = max(view_w, max_page_w_px + 2 * pad_px)

        y_px = pad_px
        sel = self.doc.selection
        sel_start, sel_end = sel.start, sel.end

        for p_idx, page in enumerate(self.layout.pages):
            pw_px = page.width * s
            ph_px = page.height * s
            px = max(pad_px, (total_w - pw_px) / 2.0)
            self._page_origins_px.append((px, y_px, pw_px, ph_px))

            # Page shadow + white sheet
            c.create_rectangle(
                px + 4, y_px + 4, px + pw_px + 4, y_px + ph_px + 4,
                fill="#C4CBD4", outline=""
            )
            c.create_rectangle(
                px, y_px, px + pw_px, y_px + ph_px,
                fill="#FFFFFF", outline="#B8C0CA", width=1
            )

            # Subtle margin corner guides
            mx1 = px + page.margin_left * s
            my1 = y_px + page.margin_top * s
            mx2 = px + (page.width - page.margin_right) * s
            my2 = y_px + (page.height - page.margin_bottom) * s
            tick = 8 * self.zoom
            for gx, gy, dx, dy in (
                (mx1, my1, -1, -1),
                (mx2, my1, 1, -1),
                (mx1, my2, -1, 1),
                (mx2, my2, 1, 1),
            ):
                c.create_line(gx, gy, gx + dx * tick, gy, fill="#D8DEE6")
                c.create_line(gx, gy, gx, gy + dy * tick, fill="#D8DEE6")

            # Header & footer
            hf_props = CharProps(font_family="Segoe UI", font_size=9.0, color="#64748B")
            hf_font = self._get_draw_font(hf_props)
            if page.header_text:
                c.create_text(
                    mx1,
                    y_px + max(14.0, page.margin_top * 0.45) * s,
                    text=page.header_text,
                    anchor="nw",
                    font=hf_font,
                    fill="#64748B",
                )
            if page.footer_text:
                c.create_text(
                    (mx1 + mx2) / 2.0,
                    y_px + (page.height - max(18.0, page.margin_bottom * 0.55)) * s,
                    text=page.footer_text,
                    anchor="n",
                    font=hf_font,
                    fill="#64748B",
                )

            # Selection highlight rectangles
            if not sel.is_collapsed:
                for rx1, ry1, rx2, ry2 in self.layout.selection_rects_on_page(
                    p_idx, sel_start, sel_end, self.measurer
                ):
                    c.create_rectangle(
                        px + rx1 * s,
                        y_px + ry1 * s,
                        px + rx2 * s,
                        y_px + ry2 * s,
                        fill="#B4D7FF",
                        outline="",
                    )

            # Text lines and runs
            for line in page.lines:
                line_y_px = y_px + line.y * s
                if line.list_marker:
                    m_props = line.list_marker_props or CharProps()
                    m_font = self._get_draw_font(m_props)
                    c.create_text(
                        px + line.list_marker_x * s,
                        line_y_px,
                        text=line.list_marker,
                        anchor="nw",
                        font=m_font,
                        fill=m_props.color or "#1A1A1A",
                    )

                for run in line.runs:
                    rx = px + run.x * s
                    ry = line_y_px
                    rw = run.width * s
                    rh = line.height * s
                    cp_props = run.char_props

                    if cp_props.highlight:
                        c.create_rectangle(rx, ry, rx + rw, ry + rh, fill=cp_props.highlight, outline="")

                    if cp_props.superscript:
                        ry -= (run.ascent * 0.28) * s
                    elif cp_props.subscript:
                        ry += (run.ascent * 0.25) * s

                    draw_text = run.text
                    if self.show_marks:
                        draw_text = draw_text.replace(" ", "·").replace("\t", "→")

                    if draw_text.strip() or self.show_marks:
                        r_font = self._get_draw_font(cp_props)
                        c.create_text(
                            rx,
                            ry,
                            text=draw_text,
                            anchor="nw",
                            font=r_font,
                            fill=cp_props.color or "#1A1A1A",
                        )

                    if cp_props.underline:
                        uy = ry + (run.ascent + 1.5) * s
                        c.create_line(rx, uy, rx + rw, uy, fill=cp_props.color or "#1A1A1A", width=max(1, int(self.zoom)))
                    if cp_props.strikethrough:
                        sy = ry + (run.ascent * 0.6) * s
                        c.create_line(rx, sy, rx + rw, sy, fill=cp_props.color or "#1A1A1A", width=max(1, int(self.zoom)))

                if self.show_marks and line.is_last_line:
                    end_x = px + (line.runs[-1].x + line.runs[-1].width if line.runs else line.x) * s
                    pilcrow_font = self._get_draw_font(CharProps(font_size=10.0))
                    c.create_text(
                        end_x + 2 * self.zoom,
                        line_y_px,
                        text="¶",
                        anchor="nw",
                        font=pilcrow_font,
                        fill="#94A3B8",
                    )

            y_px += ph_px + gap_px

        total_h = max(y_px - gap_px + pad_px, float(c.winfo_height()))
        c.configure(scrollregion=(0, 0, total_w, total_h))
        self._draw_caret()

    def _draw_caret(self) -> None:
        self.canvas.delete("caret")
        if not self._caret_visible or not self.doc.selection.is_collapsed:
            return
        p_idx, _l_idx, x_pt, y_pt, h_pt = self.layout.locate_cp(
            self.doc.selection.active, self.measurer
        )
        if p_idx >= len(self._page_origins_px):
            return
        px, py, _pw, _ph = self._page_origins_px[p_idx]
        s = self.scale
        cx = px + x_pt * s
        cy1 = py + y_pt * s
        cy2 = cy1 + h_pt * s
        self.canvas.create_line(
            cx, cy1, cx, cy2,
            fill="#111827",
            width=max(1, int(round(1.5 * self.zoom))),
            tags="caret",
        )

    def _schedule_blink(self) -> None:
        if self._caret_after_id is not None:
            self.after_cancel(self._caret_after_id)
        self._caret_after_id = self.after(530, self._toggle_blink)

    def _toggle_blink(self) -> None:
        self._caret_visible = not self._caret_visible
        self._draw_caret()
        self._caret_after_id = self.after(530, self._toggle_blink)

    def _reset_blink(self, visible: bool = True) -> None:
        self._caret_visible = visible
        self._draw_caret()
        if visible:
            self._schedule_blink()

    def ensure_caret_visible(self) -> None:
        """Scroll canvas vertically if the active caret is outside the viewport."""
        p_idx, _l_idx, _x_pt, y_pt, h_pt = self.layout.locate_cp(
            self.doc.selection.active, self.measurer
        )
        if p_idx >= len(self._page_origins_px):
            return
        _px, py, _pw, _ph = self._page_origins_px[p_idx]
        s = self.scale
        caret_top = py + y_pt * s
        caret_bot = caret_top + h_pt * s

        sr = self.canvas.cget("scrollregion")
        if not sr:
            return
        total_h = float(sr.split()[3])
        if total_h <= 0:
            return
        top_frac, bot_frac = self.canvas.yview()
        view_top = top_frac * total_h
        view_bot = bot_frac * total_h
        margin = 24.0
        if caret_top < view_top + margin:
            self.canvas.yview_moveto(max(0.0, (caret_top - margin) / total_h))
        elif caret_bot > view_bot - margin:
            view_h = view_bot - view_top
            self.canvas.yview_moveto(max(0.0, (caret_bot + margin - view_h) / total_h))

    def current_page_index(self) -> int:
        p_idx, _, _, _, _ = self.layout.locate_cp(self.doc.selection.active, self.measurer)
        return p_idx

    def _canvas_to_page_pt(self, event_x: int, event_y: int) -> tuple[int, float, float]:
        cx = self.canvas.canvasx(event_x)
        cy = self.canvas.canvasy(event_y)
        s = self.scale
        for idx, (px, py, _pw, ph) in enumerate(self._page_origins_px):
            if cy <= py + ph + (self.PAGE_GAP_PT * s) / 2.0 or idx == len(self._page_origins_px) - 1:
                return idx, (cx - px) / s, (cy - py) / s
        return 0, 72.0, 72.0

    def _on_mouse_down(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        self._dragging = True
        p_idx, x_pt, y_pt = self._canvas_to_page_pt(event.x, event.y)
        cp = self.layout.hit_test(p_idx, x_pt, y_pt, self.measurer)
        if event.state & 0x0001:  # Shift held -> extend selection
            self.doc.selection = Selection(self.doc.selection.anchor, cp)
        else:
            self.doc.selection = Selection(cp, cp)
        self.doc.pending_char_props = None
        self.doc.pending_char_style_id = None
        self._preferred_x = None
        self.redraw_only()
        self._reset_blink(True)
        self.on_state_changed()

    def _on_mouse_drag(self, event: tk.Event) -> None:
        if not self._dragging:
            return
        p_idx, x_pt, y_pt = self._canvas_to_page_pt(event.x, event.y)
        cp = self.layout.hit_test(p_idx, x_pt, y_pt, self.measurer)
        if cp != self.doc.selection.active:
            self.doc.selection = Selection(self.doc.selection.anchor, cp)
            self.redraw_only()
            self.on_state_changed()

    def _on_mouse_up(self, _event: tk.Event) -> None:
        self._dragging = False

    def _on_double_click(self, event: tk.Event) -> None:
        p_idx, x_pt, y_pt = self._canvas_to_page_pt(event.x, event.y)
        cp = self.layout.hit_test(p_idx, x_pt, y_pt, self.measurer)
        text = self.doc.get_text()
        n = len(text)
        s = cp
        e = cp
        while s > 0 and (text[s - 1].isalnum() or text[s - 1] == "_"):
            s -= 1
        while e < n and (text[e].isalnum() or text[e] == "_"):
            e += 1
        self.doc.selection = Selection(s, e)
        self.redraw_only()
        self.on_state_changed()

    def _on_triple_click(self, event: tk.Event) -> None:
        p_idx, x_pt, y_pt = self._canvas_to_page_pt(event.x, event.y)
        cp = self.layout.hit_test(p_idx, x_pt, y_pt, self.measurer)
        para_idx = self.doc.paragraph_index_at(cp)
        p_start, p_end, _meta = self.doc.paragraph_ranges()[para_idx]
        self.doc.selection = Selection(p_start, p_end)
        self.redraw_only()
        self.on_state_changed()

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if event.state & 0x0004:  # Ctrl+Wheel zooms
            delta = 0.1 if event.delta > 0 else -0.1
            self.set_zoom(self.zoom + delta)
            return
        steps = -1 * int(event.delta / 120) if event.delta else 0
        if steps == 0:
            steps = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(steps * 3, "units")

    def _move_cursor(self, new_cp: int, extend: bool) -> None:
        new_cp = max(0, min(self.doc.length, new_cp))
        anchor = self.doc.selection.anchor if extend else new_cp
        self.doc.selection = Selection(anchor, new_cp)
        self.doc.pending_char_props = None
        self.doc.pending_char_style_id = None
        self.redraw_only()
        self.ensure_caret_visible()
        self._reset_blink(True)
        self.on_state_changed()

    def _word_boundary_left(self, cp: int) -> int:
        if cp <= 0:
            return 0
        text = self.doc.get_text()
        i = cp - 1
        while i > 0 and text[i].isspace():
            i -= 1
        while i > 0 and not text[i - 1].isspace():
            i -= 1
        return i

    def _word_boundary_right(self, cp: int) -> int:
        text = self.doc.get_text()
        n = len(text)
        i = cp
        while i < n and not text[i].isspace():
            i += 1
        while i < n and text[i].isspace():
            i += 1
        return i

    def _toggle_char_attr(self, attr: str) -> None:
        sel = self.doc.selection
        if sel.is_collapsed:
            curr = self.doc.resolved_char_props_at(sel.active)
            new_val = not bool(getattr(curr, attr))
            base = self.doc.pending_char_props or CharProps()
            self.doc.pending_char_props = base.merge(CharProps(**{attr: new_val}))
            self.on_state_changed()
        else:
            curr = self.doc.resolved_char_props_at(sel.start)
            new_val = not bool(getattr(curr, attr))
            self.history.execute(
                FormatCharCommand(
                    sel.start, sel.end,
                    direct_char=CharProps(**{attr: new_val}),
                    description=f"Toggle {attr.title()}",
                ),
                self.doc,
            )
            self.doc.selection = sel
            self.refresh_layout(scroll_to_caret=False)

    def copy_selection(self) -> None:
        sel = self.doc.selection
        if not sel.is_collapsed:
            text = self.doc.get_text(sel.start, sel.end)
            self.clipboard_clear()
            self.clipboard_append(text)

    def cut_selection(self) -> None:
        sel = self.doc.selection
        if not sel.is_collapsed:
            self.copy_selection()
            self.history.execute(DeleteTextCommand(sel.start, sel.end - sel.start), self.doc)
            self.refresh_layout()

    def paste_clipboard(self) -> None:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        if not text:
            return
        sel = self.doc.selection
        self.history.execute(
            InsertTextCommand(
                sel.start,
                text,
                replace_length=sel.end - sel.start,
            ),
            self.doc,
        )
        self.refresh_layout()

    def select_all(self) -> None:
        self.doc.selection = Selection(0, self.doc.length)
        self.redraw_only()
        self.on_state_changed()

    def undo(self) -> None:
        if self.history.undo(self.doc):
            self.refresh_layout()

    def redo(self) -> None:
        if self.history.redo(self.doc):
            self.refresh_layout()

    def _on_key_press(self, event: tk.Event) -> str | None:
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        keysym = event.keysym
        sel = self.doc.selection

        if ctrl:
            low = keysym.lower()
            if low == "a":
                self.select_all()
                return "break"
            if low == "c":
                self.copy_selection()
                return "break"
            if low == "x":
                self.cut_selection()
                return "break"
            if low == "v":
                self.paste_clipboard()
                return "break"
            if low == "z":
                self.undo()
                return "break"
            if low == "y":
                self.redo()
                return "break"
            if low == "b":
                self._toggle_char_attr("bold")
                return "break"
            if low == "i":
                self._toggle_char_attr("italic")
                return "break"
            if low == "u":
                self._toggle_char_attr("underline")
                return "break"
            if low == "s" and self.on_save_shortcut:
                self.on_save_shortcut()
                return "break"
            if low == "o" and self.on_open_shortcut:
                self.on_open_shortcut()
                return "break"
            if low == "f" and self.on_find_shortcut:
                self.on_find_shortcut()
                return "break"
            if keysym in ("plus", "equal", "KP_Add"):
                self.set_zoom(self.zoom + 0.1)
                return "break"
            if keysym in ("minus", "KP_Subtract"):
                self.set_zoom(self.zoom - 0.1)
                return "break"
            if keysym == "Left":
                self._preferred_x = None
                self._move_cursor(self._word_boundary_left(sel.active), shift)
                return "break"
            if keysym == "Right":
                self._preferred_x = None
                self._move_cursor(self._word_boundary_right(sel.active), shift)
                return "break"
            if keysym == "Home":
                self._preferred_x = None
                self._move_cursor(0, shift)
                return "break"
            if keysym == "End":
                self._preferred_x = None
                self._move_cursor(self.doc.length, shift)
                return "break"
            if keysym == "BackSpace":
                if not sel.is_collapsed:
                    self.history.execute(DeleteTextCommand(sel.start, sel.end - sel.start), self.doc)
                elif sel.active > 0:
                    w_start = self._word_boundary_left(sel.active)
                    self.history.execute(DeleteTextCommand(w_start, sel.active - w_start), self.doc)
                self.refresh_layout()
                return "break"
            return None

        # Navigation keys
        if keysym == "Left":
            self._preferred_x = None
            target = sel.start if (not shift and not sel.is_collapsed) else sel.active - 1
            self._move_cursor(target, shift)
            return "break"
        if keysym == "Right":
            self._preferred_x = None
            target = sel.end if (not shift and not sel.is_collapsed) else sel.active + 1
            self._move_cursor(target, shift)
            return "break"
        if keysym == "Up":
            new_cp, pref_x = self.layout.move_vertical(sel.active, -1, self._preferred_x, self.measurer)
            self._preferred_x = pref_x
            self._move_cursor(new_cp, shift)
            return "break"
        if keysym == "Down":
            new_cp, pref_x = self.layout.move_vertical(sel.active, 1, self._preferred_x, self.measurer)
            self._preferred_x = pref_x
            self._move_cursor(new_cp, shift)
            return "break"
        if keysym == "Home":
            self._preferred_x = None
            l_start, _ = self.layout.line_bounds_for_cp(sel.active, self.measurer)
            self._move_cursor(l_start, shift)
            return "break"
        if keysym == "End":
            self._preferred_x = None
            _, l_end = self.layout.line_bounds_for_cp(sel.active, self.measurer)
            self._move_cursor(l_end, shift)
            return "break"
        if keysym == "Prior":
            new_cp, pref_x = self.layout.move_vertical(sel.active, -20, self._preferred_x, self.measurer)
            self._preferred_x = pref_x
            self._move_cursor(new_cp, shift)
            return "break"
        if keysym == "Next":
            new_cp, pref_x = self.layout.move_vertical(sel.active, 20, self._preferred_x, self.measurer)
            self._preferred_x = pref_x
            self._move_cursor(new_cp, shift)
            return "break"

        # Editing keys
        if keysym == "BackSpace":
            self._preferred_x = None
            if not sel.is_collapsed:
                self.history.execute(DeleteTextCommand(sel.start, sel.end - sel.start), self.doc)
                self.refresh_layout()
            elif sel.active > 0:
                self.history.execute(DeleteTextCommand(sel.active - 1, 1), self.doc)
                self.refresh_layout()
            return "break"
        if keysym == "Delete":
            self._preferred_x = None
            if not sel.is_collapsed:
                self.history.execute(DeleteTextCommand(sel.start, sel.end - sel.start), self.doc)
                self.refresh_layout()
            elif sel.active < self.doc.length:
                self.history.execute(DeleteTextCommand(sel.active, 1), self.doc)
                self.refresh_layout()
            return "break"
        if keysym in ("Return", "KP_Enter"):
            self._preferred_x = None
            self.history.execute(
                InsertTextCommand(sel.start, "\n", replace_length=sel.end - sel.start),
                self.doc,
            )
            self.refresh_layout()
            return "break"
        if keysym == "Tab":
            self._preferred_x = None
            self.history.execute(
                InsertTextCommand(sel.start, "\t", replace_length=sel.end - sel.start),
                self.doc,
            )
            self.refresh_layout()
            return "break"

        if event.char and (ord(event.char) >= 32):
            self._preferred_x = None
            self.history.execute(
                InsertTextCommand(
                    sel.start,
                    event.char,
                    replace_length=sel.end - sel.start,
                    coalesce=sel.is_collapsed,
                ),
                self.doc,
            )
            self.refresh_layout()
            return "break"
        return None
