"""Modal and modeless dialogs for Page Setup and Find/Replace."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from core.commands import DeleteTextCommand, InsertTextCommand, UpdateSectionCommand
from core.document_model import Selection
from core.properties import SectionProps
from ui.page_canvas import PageCanvas


class PageSetupDialog(tk.Toplevel):
    """Edit paper size, margins (in inches), and running header/footer text."""

    def __init__(self, parent: tk.Widget, canvas_view: PageCanvas) -> None:
        super().__init__(parent)
        self.title("Page Setup")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.view = canvas_view
        sec = canvas_view.doc.section

        frame = tk.Frame(self, padx=14, pady=12)
        frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(frame, text="Paper Size:").grid(row=0, column=0, sticky="w", pady=4)
        self.paper_var = tk.StringVar(value=sec.page_name)
        ttk.Combobox(frame, textvariable=self.paper_var, values=("A4", "Letter"), state="readonly", width=16).grid(
            row=0, column=1, sticky="w", pady=4
        )

        self.margin_vars = {}
        for idx, (label, val) in enumerate(
            (
                ("Top Margin (in):", sec.margin_top / 72.0),
                ("Bottom Margin (in):", sec.margin_bottom / 72.0),
                ("Left Margin (in):", sec.margin_left / 72.0),
                ("Right Margin (in):", sec.margin_right / 72.0),
            ),
            start=1,
        ):
            tk.Label(frame, text=label).grid(row=idx, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=f"{val:.2f}")
            tk.Entry(frame, textvariable=var, width=18).grid(row=idx, column=1, sticky="w", pady=3)
            self.margin_vars[label] = var

        tk.Label(frame, text="Header Text:").grid(row=5, column=0, sticky="w", pady=4)
        self.header_var = tk.StringVar(value=sec.header_text)
        tk.Entry(frame, textvariable=self.header_var, width=28).grid(row=5, column=1, sticky="w", pady=4)

        tk.Label(frame, text="Footer Text:").grid(row=6, column=0, sticky="w", pady=4)
        self.footer_var = tk.StringVar(value=sec.footer_text)
        tk.Entry(frame, textvariable=self.footer_var, width=28).grid(row=6, column=1, sticky="w", pady=4)

        btns = tk.Frame(frame)
        btns.grid(row=7, column=0, columnspan=2, sticky="e", pady=(10, 0))
        tk.Button(btns, text="Cancel", command=self.destroy, width=9).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(btns, text="Apply", command=self._apply, width=9).pack(side=tk.RIGHT)

    def _apply(self) -> None:
        try:
            mt = max(18.0, float(self.margin_vars["Top Margin (in):"].get()) * 72.0)
            mb = max(18.0, float(self.margin_vars["Bottom Margin (in):"].get()) * 72.0)
            ml = max(18.0, float(self.margin_vars["Left Margin (in):"].get()) * 72.0)
            mr = max(18.0, float(self.margin_vars["Right Margin (in):"].get()) * 72.0)
        except ValueError:
            messagebox.showerror("Invalid Margin", "Please enter numeric values in inches.", parent=self)
            return

        base = SectionProps.a4() if self.paper_var.get() == "A4" else SectionProps.letter()
        new_sec = SectionProps(
            page_name=base.page_name,
            page_width=base.page_width,
            page_height=base.page_height,
            margin_top=mt,
            margin_bottom=mb,
            margin_left=ml,
            margin_right=mr,
            header_text=self.header_var.get(),
            footer_text=self.footer_var.get(),
        )
        self.view.history.execute(UpdateSectionCommand(new_sec), self.view.doc)
        self.view.refresh_layout(scroll_to_caret=False)
        self.destroy()


class FindReplaceDialog(tk.Toplevel):
    """Modeless Find & Replace dialog backed by Undoable document commands."""

    def __init__(self, parent: tk.Widget, canvas_view: PageCanvas) -> None:
        super().__init__(parent)
        self.title("Find and Replace")
        self.resizable(False, False)
        self.transient(parent)
        self.view = canvas_view

        frame = tk.Frame(self, padx=12, pady=10)
        frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(frame, text="Find:").grid(row=0, column=0, sticky="w", pady=3)
        self.find_var = tk.StringVar()
        self.find_entry = tk.Entry(frame, textvariable=self.find_var, width=28)
        self.find_entry.grid(row=0, column=1, padx=6, pady=3)
        self.find_entry.focus_set()

        tk.Label(frame, text="Replace with:").grid(row=1, column=0, sticky="w", pady=3)
        self.repl_var = tk.StringVar()
        tk.Entry(frame, textvariable=self.repl_var, width=28).grid(row=1, column=1, padx=6, pady=3)

        self.match_case = tk.BooleanVar(value=False)
        tk.Checkbutton(frame, text="Match case", variable=self.match_case).grid(
            row=2, column=1, sticky="w", pady=3
        )

        btns = tk.Frame(frame)
        btns.grid(row=3, column=0, columnspan=2, sticky="e", pady=(8, 0))
        tk.Button(btns, text="Find Next", command=self.find_next).pack(side=tk.LEFT, padx=3)
        tk.Button(btns, text="Replace", command=self.replace_one).pack(side=tk.LEFT, padx=3)
        tk.Button(btns, text="Replace All", command=self.replace_all).pack(side=tk.LEFT, padx=3)

    def find_next(self) -> bool:
        needle = self.find_var.get()
        if not needle:
            return False
        text = self.view.doc.get_text()
        hay = text if self.match_case.get() else text.lower()
        key = needle if self.match_case.get() else needle.lower()

        start = self.view.doc.selection.end
        idx = hay.find(key, start)
        if idx == -1 and start > 0:
            idx = hay.find(key, 0)
        if idx == -1:
            messagebox.showinfo("Find", f"'{needle}' was not found.", parent=self)
            return False
        self.view.doc.selection = Selection(idx, idx + len(needle))
        self.view.redraw_only()
        self.view.ensure_caret_visible()
        self.view.on_state_changed()
        return True

    def replace_one(self) -> None:
        needle = self.find_var.get()
        if not needle:
            return
        sel = self.view.doc.selection
        selected = self.view.doc.get_text(sel.start, sel.end)
        matches = (selected == needle) if self.match_case.get() else (selected.lower() == needle.lower())
        if not matches:
            if not self.find_next():
                return
            sel = self.view.doc.selection
        self.view.history.execute(
            InsertTextCommand(sel.start, self.repl_var.get(), replace_length=sel.end - sel.start),
            self.view.doc,
        )
        self.view.refresh_layout()
        self.find_next()

    def replace_all(self) -> None:
        needle = self.find_var.get()
        if not needle:
            return
        repl = self.repl_var.get()
        text = self.view.doc.get_text()
        hay = text if self.match_case.get() else text.lower()
        key = needle if self.match_case.get() else needle.lower()

        positions: list[int] = []
        pos = 0
        while True:
            idx = hay.find(key, pos)
            if idx == -1:
                break
            positions.append(idx)
            pos = idx + len(needle)

        if not positions:
            messagebox.showinfo("Replace All", f"No matches for '{needle}'.", parent=self)
            return

        for idx in reversed(positions):
            self.view.history.execute(
                InsertTextCommand(idx, repl, replace_length=len(needle)),
                self.view.doc,
            )
        self.view.refresh_layout()
        messagebox.showinfo("Replace All", f"Replaced {len(positions)} occurrence(s).", parent=self)
