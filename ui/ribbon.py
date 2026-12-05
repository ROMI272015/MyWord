"""Word-style tabbed Ribbon toolbar and live Styles gallery."""

from __future__ import annotations

import tkinter as tk
from tkinter import colorchooser, ttk
from typing import Callable

from core.commands import FormatCharCommand, FormatParaCommand, InsertTextCommand, UpdateSectionCommand
from core.fields import build_table_of_contents
from core.properties import CharProps, ParaProps, SectionProps
from ui.page_canvas import PageCanvas


class Ribbon(tk.Frame):
    """Tabbed Ribbon housing Home, Insert, Layout, and View command groups."""

    FONT_FAMILIES = ("Segoe UI", "Calibri", "Georgia", "Times New Roman", "Arial", "Consolas")
    FONT_SIZES = ("8", "9", "10", "11", "12", "14", "16", "18", "20", "24", "28", "36")

    def __init__(
        self,
        parent: tk.Widget,
        canvas_view: PageCanvas,
        on_page_setup: Callable[[], None],
        on_find_replace: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg="#F3F4F6", bd=0)
        self.view = canvas_view
        self.on_page_setup = on_page_setup
        self.on_find_replace = on_find_replace
        self._syncing = False

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.X, expand=True, padx=4, pady=(2, 4))

        self._build_home_tab()
        self._build_insert_tab()
        self._build_layout_tab()
        self._build_view_tab()

    def _group(self, parent: tk.Widget, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg="#FFFFFF", bd=1, relief=tk.GROOVE)
        outer.pack(side=tk.LEFT, fill=tk.Y, padx=3, pady=3)
        body = tk.Frame(outer, bg="#FFFFFF")
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(4, 2))
        tk.Label(outer, text=title, font=("Segoe UI", 8), fg="#64748B", bg="#FFFFFF").pack(
            side=tk.BOTTOM, pady=(0, 2)
        )
        return body

    def _btn(
        self,
        parent: tk.Widget,
        text: str,
        cmd: Callable[[], None],
        width: int | None = None,
        font: tuple[str, int, str] | tuple[str, int] = ("Segoe UI", 9),
    ) -> tk.Button:
        b = tk.Button(
            parent,
            text=text,
            command=lambda: self._run_and_refocus(cmd),
            font=font,
            bg="#F8FAFC",
            activebackground="#DBEAFE",
            relief=tk.FLAT,
            bd=1,
            padx=6,
            pady=2,
            takefocus=False,
        )
        if width is not None:
            b.configure(width=width)
        b.pack(side=tk.LEFT, padx=1, pady=1)
        return b

    def _run_and_refocus(self, cmd: Callable[[], None]) -> None:
        cmd()
        self.view.canvas.focus_set()

    def _build_home_tab(self) -> None:
        tab = tk.Frame(self.notebook, bg="#F3F4F6")
        self.notebook.add(tab, text="Home")

        # Clipboard
        g_clip = self._group(tab, "Clipboard")
        self._btn(g_clip, "Paste", self.view.paste_clipboard)
        self._btn(g_clip, "Copy", self.view.copy_selection)
        self._btn(g_clip, "Cut", self.view.cut_selection)

        # Font
        g_font = self._group(tab, "Font")
        top_row = tk.Frame(g_font, bg="#FFFFFF")
        top_row.pack(side=tk.TOP, fill=tk.X)
        self.font_var = tk.StringVar(value="Segoe UI")
        self.font_combo = ttk.Combobox(
            top_row, textvariable=self.font_var, values=self.FONT_FAMILIES, width=14, state="readonly"
        )
        self.font_combo.pack(side=tk.LEFT, padx=(0, 3))
        self.font_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_font_selected())

        self.size_var = tk.StringVar(value="11")
        self.size_combo = ttk.Combobox(
            top_row, textvariable=self.size_var, values=self.FONT_SIZES, width=4, state="readonly"
        )
        self.size_combo.pack(side=tk.LEFT)
        self.size_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_size_selected())

        bot_row = tk.Frame(g_font, bg="#FFFFFF")
        bot_row.pack(side=tk.TOP, fill=tk.X, pady=(3, 0))
        self.btn_bold = self._btn(bot_row, "B", lambda: self._toggle_char("bold"), width=2, font=("Segoe UI", 9, "bold"))
        self.btn_italic = self._btn(bot_row, "I", lambda: self._toggle_char("italic"), width=2, font=("Segoe UI", 9, "italic"))
        self.btn_underline = self._btn(bot_row, "U", lambda: self._toggle_char("underline"), width=2)
        self.btn_strike = self._btn(bot_row, "S", lambda: self._toggle_char("strikethrough"), width=2)
        self._btn(bot_row, "Color", self._pick_text_color)
        self._btn(bot_row, "Highlight", self._toggle_highlight)

        # Paragraph
        g_para = self._group(tab, "Paragraph")
        p_top = tk.Frame(g_para, bg="#FFFFFF")
        p_top.pack(side=tk.TOP, fill=tk.X)
        self.align_btns: dict[str, tk.Button] = {
            "left": self._btn(p_top, "Left", lambda: self._set_alignment("left")),
            "center": self._btn(p_top, "Center", lambda: self._set_alignment("center")),
            "right": self._btn(p_top, "Right", lambda: self._set_alignment("right")),
            "justify": self._btn(p_top, "Justify", lambda: self._set_alignment("justify")),
        }
        p_bot = tk.Frame(g_para, bg="#FFFFFF")
        p_bot.pack(side=tk.TOP, fill=tk.X, pady=(3, 0))
        self.btn_bullet = self._btn(p_bot, "• List", lambda: self._toggle_list("bullet"))
        self.btn_number = self._btn(p_bot, "1. List", lambda: self._toggle_list("number"))
        self._btn(p_bot, "Indent +", lambda: self._nudge_indent(18.0))
        self._btn(p_bot, "Indent -", lambda: self._nudge_indent(-18.0))

        # Styles
        g_styles = self._group(tab, "Styles")
        self.style_btns: dict[str, tk.Button] = {}
        for sid, label in (
            ("Normal", "Normal"),
            ("Title", "Title"),
            ("Subtitle", "Subtitle"),
            ("Heading1", "H1"),
            ("Heading2", "H2"),
            ("Heading3", "H3"),
            ("Quote", "Quote"),
        ):
            self.style_btns[sid] = self._btn(
                g_styles, label, lambda s=sid: self._apply_style(s)
            )

        # Editing
        g_edit = self._group(tab, "Editing")
        self._btn(g_edit, "Find / Replace", self.on_find_replace)

    def _build_insert_tab(self) -> None:
        tab = tk.Frame(self.notebook, bg="#F3F4F6")
        self.notebook.add(tab, text="Insert")

        g_pages = self._group(tab, "Pages & Fields")
        self._btn(g_pages, "Page Break", self._insert_page_break)
        self._btn(g_pages, "Current Date", self._insert_date_text)
        self._btn(g_pages, "Word Count", self._insert_word_count)
        self._btn(g_pages, "Table of Contents", self._insert_toc)
        self._btn(g_pages, "Page Footer {PAGE}/{NUMPAGES}", self._enable_page_footer)

    def _build_layout_tab(self) -> None:
        tab = tk.Frame(self.notebook, bg="#F3F4F6")
        self.notebook.add(tab, text="Layout")

        g_page = self._group(tab, "Page Setup")
        self._btn(g_page, "A4", lambda: self._set_paper("A4"))
        self._btn(g_page, "US Letter", lambda: self._set_paper("Letter"))
        self._btn(g_page, "Normal Margins (1\")", lambda: self._set_margins(72.0))
        self._btn(g_page, "Narrow Margins (0.5\")", lambda: self._set_margins(36.0))
        self._btn(g_page, "Page Setup...", self.on_page_setup)

    def _build_view_tab(self) -> None:
        tab = tk.Frame(self.notebook, bg="#F3F4F6")
        self.notebook.add(tab, text="View")

        g_zoom = self._group(tab, "Zoom")
        self._btn(g_zoom, "Zoom -", lambda: self.view.set_zoom(self.view.zoom - 0.1))
        self._btn(g_zoom, "100%", lambda: self.view.set_zoom(1.0))
        self._btn(g_zoom, "Zoom +", lambda: self.view.set_zoom(self.view.zoom + 0.1))

        g_show = self._group(tab, "Show")
        self.marks_var = tk.BooleanVar(value=False)
        chk = tk.Checkbutton(
            g_show,
            text="Formatting Marks (¶)",
            variable=self.marks_var,
            bg="#FFFFFF",
            takefocus=False,
            command=lambda: self._run_and_refocus(lambda: self.view.set_show_marks(self.marks_var.get())),
        )
        chk.pack(side=tk.LEFT, padx=4)

    def _apply_char_delta(self, delta: CharProps, label: str) -> None:
        doc = self.view.doc
        sel = doc.selection
        if sel.is_collapsed:
            base = doc.pending_char_props or CharProps()
            doc.pending_char_props = base.merge(delta)
            self.sync_from_doc()
        else:
            self.view.history.execute(
                FormatCharCommand(sel.start, sel.end, direct_char=delta, description=label),
                doc,
            )
            doc.selection = sel
            self.view.refresh_layout(scroll_to_caret=False)

    def _toggle_char(self, attr: str) -> None:
        doc = self.view.doc
        sel = doc.selection
        ref_cp = sel.active if sel.is_collapsed else sel.start
        curr = doc.resolved_char_props_at(ref_cp)
        new_val = not bool(getattr(curr, attr))
        self._apply_char_delta(CharProps(**{attr: new_val}), f"Toggle {attr}")

    def _on_font_selected(self) -> None:
        if not self._syncing:
            self._apply_char_delta(CharProps(font_family=self.font_var.get()), "Font Family")

    def _on_size_selected(self) -> None:
        if not self._syncing:
            self._apply_char_delta(CharProps(font_size=float(self.size_var.get())), "Font Size")

    def _pick_text_color(self) -> None:
        chosen = colorchooser.askcolor(title="Text Color")[1]
        if chosen:
            self._apply_char_delta(CharProps(color=chosen), "Text Color")

    def _toggle_highlight(self) -> None:
        doc = self.view.doc
        sel = doc.selection
        ref_cp = sel.active if sel.is_collapsed else sel.start
        curr = doc.resolved_char_props_at(ref_cp)
        new_hl = "" if curr.highlight else "#FEF08A"
        self._apply_char_delta(CharProps(highlight=new_hl), "Highlight")

    def _selected_para_indices(self) -> list[int]:
        sel = self.view.doc.selection
        return self.view.doc.paragraph_indices_in_range(sel.start, sel.end)

    def _set_alignment(self, alignment: str) -> None:
        doc = self.view.doc
        sel = doc.selection
        self.view.history.execute(
            FormatParaCommand(
                self._selected_para_indices(),
                direct_para=ParaProps(alignment=alignment),  # type: ignore[arg-type]
                description=f"Align {alignment}",
            ),
            doc,
        )
        doc.selection = sel
        self.view.refresh_layout(scroll_to_caret=False)

    def _toggle_list(self, kind: str) -> None:
        doc = self.view.doc
        sel = doc.selection
        p_indices = self._selected_para_indices()
        curr = doc.resolved_para_props(p_indices[0]).list_type
        next_type = "none" if curr == kind else kind
        self.view.history.execute(
            FormatParaCommand(
                p_indices,
                direct_para=ParaProps(list_type=next_type),  # type: ignore[arg-type]
                description="Toggle List",
            ),
            doc,
        )
        doc.selection = sel
        self.view.refresh_layout(scroll_to_caret=False)

    def _nudge_indent(self, delta: float) -> None:
        doc = self.view.doc
        sel = doc.selection
        p_indices = self._selected_para_indices()
        curr_indent = doc.resolved_para_props(p_indices[0]).left_indent or 0.0
        new_indent = max(0.0, curr_indent + delta)
        self.view.history.execute(
            FormatParaCommand(
                p_indices,
                direct_para=ParaProps(left_indent=new_indent),
                description="Indent",
            ),
            doc,
        )
        doc.selection = sel
        self.view.refresh_layout(scroll_to_caret=False)

    def _apply_style(self, style_id: str) -> None:
        doc = self.view.doc
        sel = doc.selection
        self.view.history.execute(
            FormatParaCommand(
                self._selected_para_indices(),
                style_id=style_id,
                description=f"Style {style_id}",
            ),
            doc,
        )
        doc.selection = sel
        self.view.refresh_layout(scroll_to_caret=False)

    def _insert_page_break(self) -> None:
        doc = self.view.doc
        sel = doc.selection
        self.view.history.execute(
            InsertTextCommand(sel.start, "\n", replace_length=sel.end - sel.start),
            doc,
        )
        p_idx = doc.paragraph_index_at(doc.selection.active)
        self.view.history.execute(
            FormatParaCommand([p_idx], direct_para=ParaProps(page_break_before=True), description="Page Break"),
            doc,
        )
        self.view.refresh_layout()

    def _insert_date_text(self) -> None:
        from datetime import date

        sel = self.view.doc.selection
        self.view.history.execute(
            InsertTextCommand(sel.start, date.today().strftime("%B %d, %Y"), replace_length=sel.end - sel.start),
            self.view.doc,
        )
        self.view.refresh_layout()

    def _insert_word_count(self) -> None:
        sel = self.view.doc.selection
        words = self.view.doc.word_count()
        self.view.history.execute(
            InsertTextCommand(sel.start, f"{words} words", replace_length=sel.end - sel.start),
            self.view.doc,
        )
        self.view.refresh_layout()

    def _insert_toc(self) -> None:
        sel = self.view.doc.selection
        toc_text = build_table_of_contents(self.view.doc, self.view.layout)
        self.view.history.execute(
            InsertTextCommand(sel.start, toc_text + "\n", replace_length=sel.end - sel.start),
            self.view.doc,
        )
        self.view.refresh_layout()

    def _enable_page_footer(self) -> None:
        sec = self.view.doc.section
        new_sec = SectionProps(
            page_name=sec.page_name,
            page_width=sec.page_width,
            page_height=sec.page_height,
            margin_top=sec.margin_top,
            margin_bottom=sec.margin_bottom,
            margin_left=sec.margin_left,
            margin_right=sec.margin_right,
            header_text=sec.header_text,
            footer_text="Page {PAGE} of {NUMPAGES}",
        )
        self.view.history.execute(UpdateSectionCommand(new_sec), self.view.doc)
        self.view.refresh_layout(scroll_to_caret=False)

    def _set_paper(self, name: str) -> None:
        sec = self.view.doc.section
        base = SectionProps.a4() if name == "A4" else SectionProps.letter()
        new_sec = SectionProps(
            page_name=base.page_name,
            page_width=base.page_width,
            page_height=base.page_height,
            margin_top=sec.margin_top,
            margin_bottom=sec.margin_bottom,
            margin_left=sec.margin_left,
            margin_right=sec.margin_right,
            header_text=sec.header_text,
            footer_text=sec.footer_text,
        )
        self.view.history.execute(UpdateSectionCommand(new_sec), self.view.doc)
        self.view.refresh_layout(scroll_to_caret=False)

    def _set_margins(self, pt: float) -> None:
        sec = self.view.doc.section
        new_sec = SectionProps(
            page_name=sec.page_name,
            page_width=sec.page_width,
            page_height=sec.page_height,
            margin_top=pt,
            margin_bottom=pt,
            margin_left=pt,
            margin_right=pt,
            header_text=sec.header_text,
            footer_text=sec.footer_text,
        )
        self.view.history.execute(UpdateSectionCommand(new_sec), self.view.doc)
        self.view.refresh_layout(scroll_to_caret=False)

    def sync_from_doc(self) -> None:
        """Highlight active character, paragraph, and style buttons for current selection."""
        self._syncing = True
        try:
            doc = self.view.doc
            sel = doc.selection
            cp = sel.active if sel.is_collapsed else sel.start
            cprops = doc.resolved_char_props_at(cp)
            p_idx = doc.paragraph_index_at(cp)
            pprops = doc.resolved_para_props(p_idx)
            style_id = doc.paragraphs[p_idx].style_id

            self.font_var.set(cprops.font_family or "Segoe UI")
            self.size_var.set(str(int(round(cprops.font_size or 11.0))))

            for btn, active in (
                (self.btn_bold, bool(cprops.bold)),
                (self.btn_italic, bool(cprops.italic)),
                (self.btn_underline, bool(cprops.underline)),
                (self.btn_strike, bool(cprops.strikethrough)),
                (self.btn_bullet, pprops.list_type == "bullet"),
                (self.btn_number, pprops.list_type == "number"),
            ):
                btn.configure(bg="#BFDBFE" if active else "#F8FAFC")

            for align_name, btn in self.align_btns.items():
                btn.configure(bg="#BFDBFE" if pprops.alignment == align_name else "#F8FAFC")

            for sid, btn in self.style_btns.items():
                btn.configure(bg="#BFDBFE" if style_id == sid else "#F8FAFC")
        finally:
            self._syncing = False
