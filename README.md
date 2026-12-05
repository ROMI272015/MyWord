# MyWord — Clean-Room Local Word Processor

A license-free desktop word processor written in **Python 3.11 + Tkinter 8.6** with zero external dependencies, modeled directly on Microsoft Word's core architecture.

## Run

```powershell
cd D:\MS_WORD
python main.py
```

Or open a `.docx` / `.txt` file directly:

```powershell
python main.py path\to\document.docx
```

## Run Tests

```powershell
cd D:\MS_WORD
python -m unittest discover -s tests -v
```

## Architecture

- `core/` — Piece Table text buffer (`piece_table.py`), sparse formatting deltas (`properties.py`), style inheritance cascade (`styles.py`), logical document & selection model (`document_model.py`), reversible Undo/Redo command history (`commands.py`), and dynamic fields/TOC (`fields.py`).
- `layout/` — Abstract/Tkinter font metrics (`metrics.py`), line wrapping & alignment (`line_breaker.py`), and paginated flow engine with Widow/Orphan, Keep-with-Next, Page Break Before, and headers/footers (`paginator.py`).
- `formats/` — Standard OOXML `.docx` ZIP+XML reader/writer (`ooxml_reader.py`, `ooxml_writer.py`) and `~$` lock-file + AutoRecover snapshots (`recovery.py`).
- `ui/` — Scrollable multi-page sheet canvas (`page_canvas.py`), tabbed Ribbon (`ribbon.py`), Page Setup & Find/Replace dialogs (`dialogs.py`), and main window (`app_window.py`).
