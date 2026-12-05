"""Legacy .doc importer supporting OLE2 CFBF (Word 97-2003 piece table), RTF, and ZIP-renamed .docx."""

from __future__ import annotations

import re
import struct

from core.document_model import DocumentModel, ParagraphMeta, Selection
from core.piece_table import PieceTable
from core.properties import ParaProps
from formats.ooxml_reader import read_docx

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FREESECT = 0xFFFFFFFF
_ENDOFCHAIN = 0xFFFFFFFE


def _read_rtf_text(raw: bytes) -> str:
    """Cleanly extract readable text, tabs, and paragraphs from an RTF stream."""
    text = raw.decode("latin-1", errors="replace")
    out: list[str] = []
    stack: list[bool] = [False]
    skip_destinations = {
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
        "header", "footer", "headerl", "headerr", "headerf", "footerl", "footerr", "footerf",
    }
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            stack.append(stack[-1])
            i += 1
        elif ch == "}":
            if len(stack) > 1:
                stack.pop()
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = text[i]
            if nxt in ("\\", "{", "}"):
                if not stack[-1]:
                    out.append(nxt)
                i += 1
            elif nxt == "'":
                hex_part = text[i + 1 : i + 3]
                if len(hex_part) == 2 and not stack[-1]:
                    try:
                        out.append(bytes([int(hex_part, 16)]).decode("cp1252", errors="replace"))
                    except ValueError:
                        pass
                i += 3
            elif nxt == "*":
                stack[-1] = True
                i += 1
            else:
                m = re.match(r"([A-Za-z]+)(-?\d+)? ?", text[i:])
                if m:
                    word = m.group(1)
                    param = m.group(2)
                    i += m.end()
                    if word in skip_destinations:
                        stack[-1] = True
                    elif not stack[-1]:
                        if word in ("par", "line"):
                            out.append("\n")
                        elif word == "tab":
                            out.append("\t")
                        elif word == "u" and param is not None:
                            code = int(param)
                            if code < 0:
                                code += 65536
                            out.append(chr(code))
                else:
                    i += 1
        elif ch in ("\r", "\n"):
            i += 1
        else:
            if not stack[-1]:
                out.append(ch)
            i += 1
    return "".join(out)


def _read_ole2_streams(data: bytes) -> dict[str, bytes]:
    """Parse OLE2 Compound File Binary Format (CFBF) streams in pure Python."""
    if len(data) < 512 or data[:8] != _OLE2_MAGIC:
        raise ValueError("Invalid OLE2 header.")

    sector_shift = struct.unpack_from("<H", data, 0x1E)[0]
    mini_sector_shift = struct.unpack_from("<H", data, 0x20)[0]
    sec_size = 1 << sector_shift
    mini_sec_size = 1 << mini_sector_shift

    first_dir_sec = struct.unpack_from("<I", data, 0x30)[0]
    mini_cutoff = struct.unpack_from("<I", data, 0x38)[0]
    first_minifat_sec = struct.unpack_from("<I", data, 0x3C)[0]
    num_minifat_secs = struct.unpack_from("<I", data, 0x40)[0]
    first_difat_sec = struct.unpack_from("<I", data, 0x44)[0]

    def read_sector(sec_id: int) -> bytes:
        off = (sec_id + 1) * sec_size
        return data[off : off + sec_size]

    # Collect FAT sector IDs from header DIFAT (109 entries at 0x4C) + DIFAT chain.
    fat_secs: list[int] = [
        s for s in struct.unpack_from("<109I", data, 0x4C) if s < 0xFFFFFFFA
    ]
    difat_sec = first_difat_sec
    visited_difat: set[int] = set()
    while difat_sec < 0xFFFFFFFA and difat_sec not in visited_difat:
        visited_difat.add(difat_sec)
        sec_bytes = read_sector(difat_sec)
        entries_per_sec = (sec_size // 4) - 1
        vals = struct.unpack_from(f"<{entries_per_sec + 1}I", sec_bytes, 0)
        fat_secs.extend(s for s in vals[:-1] if s < 0xFFFFFFFA)
        difat_sec = vals[-1]

    fat: list[int] = []
    for fs in fat_secs:
        sec_bytes = read_sector(fs)
        fat.extend(struct.unpack_from(f"<{sec_size // 4}I", sec_bytes, 0))

    def read_chain(start_sec: int, max_bytes: int | None = None) -> bytes:
        buf = bytearray()
        sec = start_sec
        seen: set[int] = set()
        while sec < 0xFFFFFFFA and sec not in seen and sec < len(fat):
            seen.add(sec)
            buf.extend(read_sector(sec))
            if max_bytes is not None and len(buf) >= max_bytes:
                return bytes(buf[:max_bytes])
            sec = fat[sec]
        return bytes(buf[:max_bytes]) if max_bytes is not None else bytes(buf)

    dir_bytes = read_chain(first_dir_sec)
    entries = []
    for off in range(0, len(dir_bytes), 128):
        entry = dir_bytes[off : off + 128]
        if len(entry) < 128:
            break
        name_len = struct.unpack_from("<H", entry, 0x40)[0]
        obj_type = entry[0x42]
        start_sec = struct.unpack_from("<I", entry, 0x74)[0]
        stream_size = struct.unpack_from("<Q", entry, 0x78)[0] & 0xFFFFFFFF
        raw_name = entry[: max(0, min(64, name_len - 2))]
        name = raw_name.decode("utf-16-le", errors="ignore")
        entries.append((name, obj_type, start_sec, stream_size))

    if not entries:
        return {}

    # Root entry (index 0) owns the mini-stream container.
    _, _, root_start, root_size = entries[0]
    mini_stream = read_chain(root_start, root_size) if root_start < 0xFFFFFFFA else b""
    minifat: list[int] = []
    if first_minifat_sec < 0xFFFFFFFA and num_minifat_secs > 0:
        mf_bytes = read_chain(first_minifat_sec, num_minifat_secs * sec_size)
        minifat.extend(struct.unpack_from(f"<{len(mf_bytes) // 4}I", mf_bytes, 0))

    def read_mini_chain(start_sec: int, size: int) -> bytes:
        buf = bytearray()
        sec = start_sec
        seen: set[int] = set()
        while sec < 0xFFFFFFFA and sec not in seen and sec < len(minifat):
            seen.add(sec)
            off = sec * mini_sector_size()
            buf.extend(mini_stream[off : off + mini_sector_size()])
            if len(buf) >= size:
                break
            sec = minifat[sec]
        return bytes(buf[:size])

    def mini_sector_size() -> int:
        return mini_sec_size

    streams: dict[str, bytes] = {}
    for name, obj_type, start_sec, size in entries[1:]:
        if obj_type != 2 or not name or size == 0:
            continue
        if size < mini_cutoff and mini_stream and minifat:
            streams[name] = read_mini_chain(start_sec, size)
        else:
            streams[name] = read_chain(start_sec, size)
    return streams


def _extract_word_binary_text(word_doc: bytes, table_stream: bytes) -> str:
    """Extract main document text using Word FIB + PlcPcd piece table."""
    if len(word_doc) < 0x0200:
        raise ValueError("WordDocument stream too short.")

    flags = struct.unpack_from("<H", word_doc, 0x000A)[0]
    encrypted = bool(flags & 0x0100)
    if encrypted:
        raise ValueError("Password-protected/encrypted .doc files are not supported.")

    ccp_text = struct.unpack_from("<I", word_doc, 0x004C)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", word_doc, 0x01A2)

    if table_stream and lcb_clx > 0 and fc_clx + lcb_clx <= len(table_stream):
        clx = table_stream[fc_clx : fc_clx + lcb_clx]
        pos = 0
        # Skip optional Prc blocks (clxt == 0x01)
        while pos < len(clx) and clx[pos] == 0x01:
            if pos + 3 > len(clx):
                break
            cb_grpprl = struct.unpack_from("<H", clx, pos + 1)[0]
            pos += 3 + cb_grpprl

        if pos + 5 <= len(clx) and clx[pos] == 0x02:
            lcb_pcd = struct.unpack_from("<I", clx, pos + 1)[0]
            plc = clx[pos + 5 : pos + 5 + lcb_pcd]
            # PlcPcd has (n + 1) 4-byte CPs followed by n 8-byte Pcds: 4*(n+1) + 8*n = 12*n + 4
            n_pieces = (len(plc) - 4) // 12
            if n_pieces > 0:
                cps = struct.unpack_from(f"<{n_pieces + 1}I", plc, 0)
                pcd_offset = 4 * (n_pieces + 1)
                parts: list[str] = []
                for idx in range(n_pieces):
                    cp_start, cp_end = cps[idx], cps[idx + 1]
                    if cp_start >= ccp_text:
                        break
                    char_count = min(cp_end, ccp_text) - cp_start
                    fc_raw = struct.unpack_from("<I", plc, pcd_offset + idx * 8 + 2)[0]
                    compressed = bool(fc_raw & 0x40000000)
                    fc_val = fc_raw & 0x3FFFFFFF
                    if compressed:
                        byte_off = fc_val // 2
                        chunk = word_doc[byte_off : byte_off + char_count]
                        parts.append(chunk.decode("cp1252", errors="replace"))
                    else:
                        byte_off = fc_val
                        chunk = word_doc[byte_off : byte_off + char_count * 2]
                        parts.append(chunk.decode("utf-16-le", errors="replace"))
                if parts:
                    return "".join(parts)

    # Fallback: direct fcMin..fcMac range in older non-complex .doc files.
    fc_min, fc_mac = struct.unpack_from("<II", word_doc, 0x0018)
    if fc_mac > fc_min and fc_mac <= len(word_doc):
        return word_doc[fc_min:fc_mac].decode("cp1252", errors="replace")
    raise ValueError("Could not locate text piece table in .doc file.")


def _clean_word_control_chars(raw_text: str) -> DocumentModel:
    """Convert Word internal field/cell/page markers into a clean DocumentModel."""
    # Strip hidden field instruction spans (\x13 ... \x14) keeping visible result before \x15.
    cleaned_chars: list[str] = []
    in_field_instr = False
    for ch in raw_text:
        code = ord(ch)
        if code == 0x13:
            in_field_instr = True
        elif code == 0x14:
            in_field_instr = False
        elif code == 0x15:
            in_field_instr = False
        elif in_field_instr:
            continue
        elif code == 0x07:
            cleaned_chars.append("\t")
        elif ch == "\r":
            cleaned_chars.append("\n")
        elif ch == "\x0c":
            cleaned_chars.append("\x0c")
        elif code >= 32 or ch in ("\n", "\t"):
            cleaned_chars.append(ch)

    joined = "".join(cleaned_chars).rstrip("\n")
    raw_paras = joined.split("\n")
    paragraphs: list[ParagraphMeta] = []
    final_lines: list[str] = []
    for p in raw_paras:
        has_pb = p.startswith("\x0c")
        txt = p.replace("\x0c", "")
        paragraphs.append(
            ParagraphMeta(style_id="Normal", direct_para=ParaProps(page_break_before=True) if has_pb else ParaProps())
        )
        final_lines.append(txt)

    doc = DocumentModel("")
    doc.piece_table = PieceTable("\n".join(final_lines))
    doc.paragraphs = paragraphs or [ParagraphMeta()]
    doc.selection = Selection(0, 0)
    return doc


def read_doc(path: str) -> DocumentModel:
    """Load a legacy .doc (OLE2 CFBF), RTF-disguised .doc, or ZIP-renamed .docx file."""
    with open(path, "rb") as fh:
        data = fh.read()

    if data.startswith(b"PK\x03\x04"):
        return read_docx(path)
    if data.lstrip().startswith(b"{\\rtf"):
        return DocumentModel(_read_rtf_text(data))
    if not data.startswith(_OLE2_MAGIC):
        raise ValueError("Unsupported .doc file format.")

    streams = _read_ole2_streams(data)
    word_doc = streams.get("WordDocument")
    if not word_doc:
        raise ValueError("Missing WordDocument stream in .doc file.")

    flags = struct.unpack_from("<H", word_doc, 0x000A)[0]
    table_name = "1Table" if (flags & 0x0200) else "0Table"
    table_stream = streams.get(table_name) or streams.get("1Table") or streams.get("0Table") or b""
    raw_text = _extract_word_binary_text(word_doc, table_stream)
    return _clean_word_control_chars(raw_text)
