"""Owner lock files (~$...) and JSON AutoRecover snapshot manager."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from dataclasses import asdict

from core.document_model import DocumentModel, ParagraphMeta, RunSpan
from core.piece_table import PieceTable
from core.properties import CharProps, ParaProps, SectionProps


def _lock_path_for(doc_path: str) -> str:
    folder, name = os.path.split(doc_path)
    return os.path.join(folder, f"~${name}")


class LockFileManager:
    """Manages Word-style ~$ lock files next to opened documents."""

    def __init__(self) -> None:
        self._active_lock: str | None = None

    def acquire(self, doc_path: str) -> None:
        self.release()
        lock_path = _lock_path_for(doc_path)
        try:
            with open(lock_path, "w", encoding="utf-8") as fh:
                fh.write(f"pid={os.getpid()}\ntime={time.time()}\n")
            self._active_lock = lock_path
        except OSError:
            self._active_lock = None

    def release(self) -> None:
        if self._active_lock and os.path.exists(self._active_lock):
            try:
                os.remove(self._active_lock)
            except OSError:
                pass
        self._active_lock = None


class AutoRecoverManager:
    """Periodic JSON recovery snapshots enabling crash recovery without data loss."""

    def __init__(self, recovery_dir: str | None = None) -> None:
        candidates = (
            [recovery_dir]
            if recovery_dir is not None
            else [
                os.path.join(os.environ.get("LOCALAPPDATA") or "", "MyWord", "AutoRecover"),
                os.path.join(tempfile.gettempdir(), "MyWord_AutoRecover"),
                os.path.join(os.path.dirname(os.path.dirname(__file__)), ".autorecover"),
            ]
        )
        chosen: str | None = None
        for cand in candidates:
            if not cand:
                continue
            try:
                os.makedirs(cand, exist_ok=True)
                chosen = cand
                break
            except OSError:
                continue
        self.recovery_dir = chosen or tempfile.gettempdir()

    def _snapshot_path(self, key: str) -> str:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
        return os.path.join(self.recovery_dir, f"recover_{digest}.json")

    def save_snapshot(self, doc: DocumentModel, doc_key: str) -> str:
        payload = {
            "doc_key": doc_key,
            "timestamp": time.time(),
            "text": doc.get_text(),
            "paragraphs": [
                {"style_id": p.style_id, "direct_para": asdict(p.direct_para)}
                for p in doc.paragraphs
            ],
            "runs": [
                {
                    "start": r.start,
                    "end": r.end,
                    "char_style_id": r.char_style_id,
                    "direct_char": asdict(r.direct_char),
                }
                for r in doc.runs
            ],
            "section": asdict(doc.section),
        }
        path = self._snapshot_path(doc_key)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        return path

    def load_snapshot(self, doc_key: str) -> DocumentModel | None:
        path = self._snapshot_path(doc_key)
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        doc = DocumentModel("")
        doc.piece_table = PieceTable(data["text"])
        doc.paragraphs = [
            ParagraphMeta(
                style_id=p["style_id"],
                direct_para=ParaProps(**p["direct_para"]),
            )
            for p in data["paragraphs"]
        ]
        doc.runs = [
            RunSpan(
                start=r["start"],
                end=r["end"],
                char_style_id=r["char_style_id"],
                direct_char=CharProps(**r["direct_char"]),
            )
            for r in data["runs"]
        ]
        doc.section = SectionProps(**data["section"])
        return doc

    def clear_snapshot(self, doc_key: str) -> None:
        path = self._snapshot_path(doc_key)
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
