"""Main desktop application window coordinating DocumentModel, Ribbon, PageCanvas, and Menu."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox

from core.commands import CommandHistory
from core.document_model import DocumentModel
from formats.recovery import AutoRecoverManager, LockFileManager
from ui.dialogs import FindReplaceDialog, PageSetupDialog
from ui.page_canvas import PageCanvas
from ui.ribbon import Ribbon


class AppWindow:
    """Top-level Word-like application shell."""

    def __init__(self, root: tk.Tk, initial_path: str | None = None) -> None:
        self.root = root
        self.root.geometry("1120x820")
        self.root.minsize(780, 540)

        self.current_path: str | None = None
        self.lock_mgr = LockFileManager()
        self.recover_mgr = AutoRecoverManager()
        self._recover_after_id: str | None = None
        self.doc = DocumentModel(
            "Clean-Room Word Processor\n"
            "Built from scratch using a Piece Table, layered styles, and a headless pagination engine.\n"
            "Try editing text, switching styles on the Home ribbon, pressing Ctrl+Z / Ctrl+Y, or zooming with Ctrl+Wheel."
        )
        self.doc.apply_para_format([0], style_id="Title")
        self.doc.apply_para_format([1], style_id="Subtitle")
        self.history = CommandHistory()
        self._saved_snapshot = self.doc.snapshot()
        self._find_dialog: FindReplaceDialog | None = None

        self.page_canvas = PageCanvas(
            root,
            self.doc,
            self.history,
            on_state_changed=self._on_state_changed,
            on_save_shortcut=self.save_file,
            on_open_shortcut=self.open_file,
            on_find_shortcut=self.open_find_replace,
        )
        self.ribbon = Ribbon(
            root,
            self.page_canvas,
            on_page_setup=self.open_page_setup,
            on_find_replace=self.open_find_replace,
        )

        self.status_var = tk.StringVar()
        self.status_bar = tk.Label(
            root,
            textvariable=self.status_var,
            anchor="w",
            bg="#F1F5F9",
            fg="#334155",
            font=("Segoe UI", 9),
            padx=10,
            pady=4,
            relief=tk.SUNKEN,
            bd=1,
        )

        self._build_menu()
        self.ribbon.pack(side=tk.TOP, fill=tk.X)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.page_canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._on_state_changed()
        self._schedule_autorecover()
        if initial_path:
            self.load_path(initial_path)
        else:
            self._check_startup_recovery()
        self.page_canvas.canvas.focus_set()

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="New", accelerator="Ctrl+N", command=self.new_file)
        file_menu.add_command(label="Open (.docx/.doc/.pdf/.md/.txt)...", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Save As...", command=self.save_file_as)
        file_menu.add_separator()
        file_menu.add_command(label="Export PDF (.pdf)...", command=self.export_pdf)
        file_menu.add_command(label="Export PostScript (.ps)...", command=self.export_postscript)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Undo", accelerator="Ctrl+Z", command=self.page_canvas.undo)
        edit_menu.add_command(label="Redo", accelerator="Ctrl+Y", command=self.page_canvas.redo)
        edit_menu.add_separator()
        edit_menu.add_command(label="Cut", accelerator="Ctrl+X", command=self.page_canvas.cut_selection)
        edit_menu.add_command(label="Copy", accelerator="Ctrl+C", command=self.page_canvas.copy_selection)
        edit_menu.add_command(label="Paste", accelerator="Ctrl+V", command=self.page_canvas.paste_clipboard)
        edit_menu.add_separator()
        edit_menu.add_command(label="Find and Replace...", accelerator="Ctrl+F", command=self.open_find_replace)
        edit_menu.add_command(label="Select All", accelerator="Ctrl+A", command=self.page_canvas.select_all)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        layout_menu = tk.Menu(menubar, tearoff=0)
        layout_menu.add_command(label="Page Setup...", command=self.open_page_setup)
        menubar.add_cascade(label="Layout", menu=layout_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="About Architecture", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.configure(menu=menubar)
        self.root.bind("<Control-n>", lambda _e: self.new_file())

    def _is_dirty(self) -> bool:
        return self.doc.snapshot() != self._saved_snapshot

    def _on_state_changed(self) -> None:
        if hasattr(self, "ribbon"):
            self.ribbon.sync_from_doc()
        name = os.path.basename(self.current_path) if self.current_path else "Untitled"
        dirty_mark = " *" if self._is_dirty() else ""
        self.root.title(f"{name}{dirty_mark} — MyWord")

        if not hasattr(self, "status_var"):
            return
        page_num = self.page_canvas.current_page_index() + 1
        total_pages = self.page_canvas.layout.page_count
        words = self.doc.word_count()
        p_idx = self.doc.paragraph_index_at(self.doc.selection.active)
        style_id = self.doc.paragraphs[p_idx].style_id
        zoom_pct = int(round(self.page_canvas.zoom * 100))
        self.status_var.set(
            f"Page {page_num} of {total_pages}   |   Words: {words}   |   Style: {style_id}   |   Zoom: {zoom_pct}%"
        )

    def _confirm_discard(self) -> bool:
        if not self._is_dirty():
            return True
        ans = messagebox.askyesnocancel(
            "Unsaved Changes",
            "Do you want to save changes to the current document?",
            parent=self.root,
        )
        if ans is None:
            return False
        if ans:
            return self.save_file()
        return True

    def _recovery_key(self) -> str:
        return self.current_path or "__untitled__"

    def _schedule_autorecover(self) -> None:
        if self._recover_after_id is not None:
            self.root.after_cancel(self._recover_after_id)
        self._recover_after_id = self.root.after(15000, self._run_autorecover)

    def _run_autorecover(self) -> None:
        if self._is_dirty():
            try:
                self.recover_mgr.save_snapshot(self.doc, self._recovery_key())
            except OSError:
                pass
        self._schedule_autorecover()

    def _check_startup_recovery(self) -> None:
        try:
            recovered = self.recover_mgr.load_snapshot("__untitled__")
        except Exception:
            recovered = None
        if recovered is None:
            return
        if messagebox.askyesno(
            "AutoRecover",
            "An unsaved AutoRecover snapshot from a previous session was found.\nRestore it?",
            parent=self.root,
        ):
            self._replace_document(recovered, None)
        else:
            self.recover_mgr.clear_snapshot("__untitled__")

    def _replace_document(self, new_doc: DocumentModel, path: str | None) -> None:
        self.lock_mgr.release()
        self.doc = new_doc
        self.current_path = path
        if path:
            self.lock_mgr.acquire(path)
        self.history.clear()
        self._saved_snapshot = new_doc.snapshot()
        self.page_canvas.doc = new_doc
        self.page_canvas.refresh_layout(scroll_to_caret=False)

    def new_file(self) -> None:
        if not self._confirm_discard():
            return
        self.recover_mgr.clear_snapshot(self._recovery_key())
        self._replace_document(DocumentModel(""), None)

    def load_path(self, path: str) -> None:
        try:
            low = path.lower()
            if low.endswith(".docx"):
                from formats.ooxml_reader import read_docx

                loaded = read_docx(path)
            elif low.endswith(".doc"):
                from formats.doc_io import read_doc

                loaded = read_doc(path)
            elif low.endswith(".pdf"):
                from formats.pdf_io import read_pdf

                loaded = read_pdf(path)
            elif low.endswith((".md", ".markdown")):
                from formats.markdown_io import read_markdown

                loaded = read_markdown(path)
            else:
                with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                    loaded = DocumentModel(fh.read())
            self._replace_document(loaded, path)
        except Exception as exc:
            messagebox.showerror("Open Failed", f"Could not open file:\n{exc}", parent=self.root)

    def open_file(self) -> None:
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[
                ("All Supported Documents", "*.docx *.doc *.pdf *.md *.markdown *.txt"),
                ("Word Document (*.docx)", "*.docx"),
                ("Legacy Word (*.doc)", "*.doc"),
                ("PDF Document (*.pdf)", "*.pdf"),
                ("Markdown (*.md)", "*.md *.markdown"),
                ("Text Files (*.txt)", "*.txt"),
                ("All Files (*.*)", "*.*"),
            ],
        )
        if not path:
            return
        self.load_path(path)

    def save_file(self) -> bool:
        if self.current_path is None or self.current_path.lower().endswith((".pdf", ".doc")):
            return self.save_file_as()
        return self._write_to_path(self.current_path)

    def save_file_as(self) -> bool:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".docx",
            filetypes=[
                ("Word Document (*.docx)", "*.docx"),
                ("PDF Document (*.pdf)", "*.pdf"),
                ("Markdown (*.md)", "*.md"),
                ("Text Files (*.txt)", "*.txt"),
            ],
        )
        if not path:
            return False
        return self._write_to_path(path)

    def _write_to_path(self, path: str) -> bool:
        try:
            low = path.lower()
            if low.endswith(".docx"):
                from formats.ooxml_writer import write_docx

                write_docx(self.doc, path)
            elif low.endswith(".pdf"):
                from formats.pdf_io import write_pdf

                write_pdf(self.doc, self.page_canvas.layout, path)
                messagebox.showinfo("Export Complete", f"Saved PDF to:\n{path}", parent=self.root)
                return True
            elif low.endswith((".md", ".markdown")):
                from formats.markdown_io import write_markdown

                write_markdown(self.doc, path)
            else:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(self.doc.get_text())
            self.recover_mgr.clear_snapshot(self._recovery_key())
            self.current_path = path
            self.lock_mgr.acquire(path)
            self._saved_snapshot = self.doc.snapshot()
            self._on_state_changed()
            return True
        except Exception as exc:
            messagebox.showerror("Save Failed", f"Could not save file:\n{exc}", parent=self.root)
            return False

    def export_pdf(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".pdf",
            filetypes=[("PDF Document (*.pdf)", "*.pdf")],
        )
        if not path:
            return
        try:
            from formats.pdf_io import write_pdf

            write_pdf(self.doc, self.page_canvas.layout, path)
            messagebox.showinfo("Export Complete", f"Exported PDF to:\n{path}", parent=self.root)
        except Exception as exc:
            messagebox.showerror("Export Failed", f"Could not export PDF:\n{exc}", parent=self.root)

    def export_postscript(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".ps",
            filetypes=[("PostScript", "*.ps")],
        )
        if not path:
            return
        self.page_canvas.canvas.postscript(file=path, colormode="color")
        messagebox.showinfo("Export Complete", f"Exported canvas PostScript to:\n{path}", parent=self.root)

    def open_page_setup(self) -> None:
        PageSetupDialog(self.root, self.page_canvas)

    def open_find_replace(self) -> None:
        if self._find_dialog and self._find_dialog.winfo_exists():
            self._find_dialog.lift()
            return
        self._find_dialog = FindReplaceDialog(self.root, self.page_canvas)

    def _show_about(self) -> None:
        messagebox.showinfo(
            "About MyWord",
            "Clean-Room Word Processor (Python 3.11 + Tkinter 8.6)\n\n"
            "• Piece Table text buffer\n"
            "• Layered Style Inheritance Cascade\n"
            "• Headless Pagination Engine\n"
            "• Undo/Redo Command Stack",
            parent=self.root,
        )

    def _on_close(self) -> None:
        if self._confirm_discard():
            if self._recover_after_id is not None:
                self.root.after_cancel(self._recover_after_id)
            self.recover_mgr.clear_snapshot(self._recovery_key())
            self.lock_mgr.release()
            self.root.destroy()
