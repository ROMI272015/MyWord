"""Pure-Python PDF 1.4 exporter and text-stream PDF reader (zero external dependencies)."""

from __future__ import annotations

import base64
import re
import zlib

from core.document_model import DocumentModel, ParagraphMeta, Selection
from core.piece_table import PieceTable
from core.properties import CharProps, ParaProps
from layout.paginator import DocumentLayout


def _pdf_escape_text(text: str) -> str:
    """Escape text for PDF literal string (...) using WinAnsi/Latin-1 safe characters."""
    safe = (
        text.replace("\u2022", "*")
        .replace("\u25e6", "-")
        .replace("\u2014", "--")
        .replace("\u2013", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\t", "    ")
    )
    encoded = safe.encode("latin-1", errors="replace").decode("latin-1")
    return encoded.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _hex_to_rgb(hex_color: str | None) -> tuple[float, float, float]:
    if not hex_color:
        return 0.1, 0.1, 0.1
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 0.1, 0.1, 0.1
    try:
        return int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    except ValueError:
        return 0.1, 0.1, 0.1


def _pick_pdf_font(cprops: CharProps) -> str:
    fam = (cprops.font_family or "").lower()
    bold = bool(cprops.bold)
    italic = bool(cprops.italic)
    if "consolas" in fam or "courier" in fam or "mono" in fam:
        base = "Courier"
        if bold and italic:
            return "Courier-BoldOblique"
        if bold:
            return "Courier-Bold"
        if italic:
            return "Courier-Oblique"
        return base
    if "times" in fam or "georgia" in fam or "serif" in fam:
        if bold and italic:
            return "Times-BoldItalic"
        if bold:
            return "Times-Bold"
        if italic:
            return "Times-Italic"
        return "Times-Roman"
    if bold and italic:
        return "Helvetica-BoldOblique"
    if bold:
        return "Helvetica-Bold"
    if italic:
        return "Helvetica-Oblique"
    return "Helvetica"


_PDF_BASE_FONTS = (
    ("F1", "Helvetica"),
    ("F2", "Helvetica-Bold"),
    ("F3", "Helvetica-Oblique"),
    ("F4", "Helvetica-BoldOblique"),
    ("F5", "Times-Roman"),
    ("F6", "Times-Bold"),
    ("F7", "Times-Italic"),
    ("F8", "Times-BoldItalic"),
    ("F9", "Courier"),
    ("F10", "Courier-Bold"),
    ("F11", "Courier-Oblique"),
    ("F12", "Courier-BoldOblique"),
)
_FONT_NAME_TO_ID = {name: fid for fid, name in _PDF_BASE_FONTS}


def write_pdf(doc: DocumentModel, layout: DocumentLayout, path: str) -> None:
    """Export paginated DocumentLayout to a standard multi-page PDF 1.4 file."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # Reserve 1 (Catalog) and 2 (Pages); fill after page objects are built.
    add_obj(b"")
    add_obj(b"")

    font_obj_ids: dict[str, int] = {}
    for fid, fname in _PDF_BASE_FONTS:
        font_obj_ids[fid] = add_obj(
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{fname} /Encoding /WinAnsiEncoding >>".encode("ascii")
        )

    font_res = " ".join(f"/{fid} {oid} 0 R" for fid, oid in font_obj_ids.items())
    page_ids: list[int] = []

    for page in layout.pages:
        cmds: list[str] = []

        # Running header / footer
        if page.header_text:
            hy = page.height - max(14.0, page.margin_top * 0.45) - 9.0
            cmds.append("BT /F1 9 Tf 0.39 0.45 0.55 rg " f"1 0 0 1 {page.margin_left:.2f} {hy:.2f} Tm ({_pdf_escape_text(page.header_text)}) Tj ET")
        if page.footer_text:
            fy = max(18.0, page.margin_bottom * 0.55)
            fx = page.width / 2.0 - len(page.footer_text) * 2.2
            cmds.append("BT /F1 9 Tf 0.39 0.45 0.55 rg " f"1 0 0 1 {fx:.2f} {fy:.2f} Tm ({_pdf_escape_text(page.footer_text)}) Tj ET")

        for line in page.lines:
            if line.list_marker:
                m_props = line.list_marker_props or CharProps()
                mfid = _FONT_NAME_TO_ID[_pick_pdf_font(m_props)]
                msize = m_props.font_size or 11.0
                mr, mg, mb = _hex_to_rgb(m_props.color)
                my = page.height - line.y - line.ascent
                cmds.append(
                    f"BT /{mfid} {msize:.2f} Tf {mr:.3f} {mg:.3f} {mb:.3f} rg "
                    f"1 0 0 1 {line.list_marker_x:.2f} {my:.2f} Tm ({_pdf_escape_text(line.list_marker)}) Tj ET"
                )

            for run in line.runs:
                cp_props = run.char_props
                if cp_props.highlight:
                    hr, hg, hb = _hex_to_rgb(cp_props.highlight)
                    ry_bot = page.height - (line.y + line.height)
                    cmds.append(
                        f"{hr:.3f} {hg:.3f} {hb:.3f} rg {run.x:.2f} {ry_bot:.2f} {run.width:.2f} {line.height:.2f} re f"
                    )

                if run.text:
                    fid = _FONT_NAME_TO_ID[_pick_pdf_font(cp_props)]
                    fsize = cp_props.font_size or 11.0
                    y_base = page.height - line.y - run.ascent
                    if cp_props.superscript:
                        fsize *= 0.68
                        y_base += run.ascent * 0.28
                    elif cp_props.subscript:
                        fsize *= 0.68
                        y_base -= run.ascent * 0.25
                    rr, rg, rb = _hex_to_rgb(cp_props.color)
                    cmds.append(
                        f"BT /{fid} {fsize:.2f} Tf {rr:.3f} {rg:.3f} {rb:.3f} rg "
                        f"1 0 0 1 {run.x:.2f} {y_base:.2f} Tm ({_pdf_escape_text(run.text)}) Tj ET"
                    )

                    if cp_props.underline:
                        uy = y_base - 1.8
                        cmds.append(f"{rr:.3f} {rg:.3f} {rb:.3f} RG 0.7 w {run.x:.2f} {uy:.2f} m {run.x + run.width:.2f} {uy:.2f} l S")
                    if cp_props.strikethrough:
                        sy = y_base + run.ascent * 0.35
                        cmds.append(f"{rr:.3f} {rg:.3f} {rb:.3f} RG 0.7 w {run.x:.2f} {sy:.2f} m {run.x + run.width:.2f} {sy:.2f} l S")

        raw_stream = "\n".join(cmds).encode("latin-1", errors="replace")
        comp = zlib.compress(raw_stream)
        content_oid = add_obj(
            f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp + b"\nendstream"
        )
        page_oid = add_obj(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page.width:.2f} {page.height:.2f}] "
                f"/Resources << /Font << {font_res} >> >> /Contents {content_oid} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_oid)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [ {kids} ] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    with open(path, "wb") as fh:
        fh.write(out)


# ---------------------------------------------------------------------------
# Pure-Python PDF Text Extractor
# ---------------------------------------------------------------------------

_OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj", re.S)
_STREAM_RE = re.compile(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)


def _decode_stream(dict_bytes: bytes, stream_bytes: bytes) -> bytes:
    """Decode ASCII85/ASCIIHex/FlateDecode PDF stream filter chains."""
    filters = re.findall(rb"/([A-Za-z0-9]+)", dict_bytes)
    data = stream_bytes
    for flt in filters:
        if flt == b"ASCII85Decode":
            try:
                data = base64.a85decode(data.strip(), adobe=True)
            except Exception:
                # Some generators omit ~> end marker when splitting streams.
                try:
                    data = base64.a85decode(data.strip() + b"~>", adobe=True)
                except Exception:
                    return b""
        elif flt == b"ASCIIHexDecode":
            cleaned = re.sub(rb"[^0-9A-Fa-f]", b"", data)
            if len(cleaned) % 2:
                cleaned += b"0"
            data = bytes.fromhex(cleaned.decode("ascii"))
        elif flt == b"FlateDecode":
            try:
                data = zlib.decompress(data)
            except Exception:
                return b""
    return data


def _parse_tounicode_cmaps(decoded_streams: list[bytes]) -> dict[bytes, str]:
    """Build combined glyph-bytes -> Unicode mapping from any ToUnicode CMaps."""
    cmap: dict[bytes, str] = {}
    for st in decoded_streams:
        if b"beginbfchar" not in st and b"beginbfrange" not in st:
            continue
        text = st.decode("latin-1", errors="ignore")
        for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
            for src_hex, dst_hex in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                try:
                    cmap[bytes.fromhex(src_hex)] = bytes.fromhex(dst_hex).decode("utf-16-be", errors="replace")
                except Exception:
                    pass
        for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
            for s_hex, e_hex, d_hex in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
            ):
                try:
                    start_i = int(s_hex, 16)
                    end_i = int(e_hex, 16)
                    dst_i = int(d_hex, 16)
                    width = len(s_hex) // 2
                    d_width = len(d_hex) // 2
                    for code in range(start_i, min(end_i + 1, start_i + 512)):
                        src_b = code.to_bytes(width, "big")
                        dst_b = (dst_i + (code - start_i)).to_bytes(max(2, d_width), "big")
                        cmap[src_b] = dst_b.decode("utf-16-be", errors="replace")
                except Exception:
                    pass
    return cmap


def _decode_pdf_literal(raw: bytes) -> str:
    """Decode PDF (...) string literal escapes including octal \\ddd."""
    out = bytearray()
    i = 0
    n = len(raw)
    escapes = {
        ord("n"): ord("\n"),
        ord("r"): ord("\r"),
        ord("t"): ord("\t"),
        ord("b"): ord("\b"),
        ord("f"): ord("\f"),
        ord("("): ord("("),
        ord(")"): ord(")"),
        ord("\\"): ord("\\"),
    }
    while i < n:
        ch = raw[i]
        if ch == ord("\\") and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif ord("0") <= nxt <= ord("7"):
                oct_digits = bytes([nxt])
                j = i + 2
                while j < n and len(oct_digits) < 3 and ord("0") <= raw[j] <= ord("7"):
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
            elif nxt in (ord("\r"), ord("\n")):
                i += 2
                if nxt == ord("\r") and i < n and raw[i] == ord("\n"):
                    i += 1
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="replace")
    return out.decode("latin-1", errors="replace")


def _decode_pdf_hex(hex_bytes: bytes, cmap: dict[bytes, str]) -> str:
    cleaned = re.sub(rb"[^0-9A-Fa-f]", b"", hex_bytes)
    if not cleaned:
        return ""
    if len(cleaned) % 2:
        cleaned += b"0"
    raw = bytes.fromhex(cleaned.decode("ascii"))
    if cmap:
        # Try 2-byte then 1-byte lookups.
        if len(raw) % 2 == 0 and any(len(k) == 2 for k in cmap):
            pieces = [cmap.get(raw[i : i + 2], raw[i : i + 2].decode("latin-1", errors="ignore")) for i in range(0, len(raw), 2)]
            return "".join(pieces)
        pieces = [cmap.get(raw[i : i + 1], raw[i : i + 1].decode("latin-1", errors="ignore")) for i in range(len(raw))]
        return "".join(pieces)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    # Heuristic: UTF-16BE ASCII strings often have leading zero bytes.
    if len(raw) >= 2 and len(raw) % 2 == 0 and raw[0] == 0 and raw[1] != 0:
        return raw.decode("utf-16-be", errors="replace")
    return raw.decode("latin-1", errors="replace")


def _extract_bt_lines(stream: bytes, cmap: dict[bytes, str]) -> list[str]:
    """Extract readable text lines from BT ... ET blocks in a decoded PDF content stream."""
    lines: list[str] = []
    for bt_match in re.finditer(rb"\bBT\b(.*?)\bET\b", stream, re.S):
        block = bt_match.group(1)
        cur_line: list[str] = []
        last_y: float | None = None
        i = 0
        n = len(block)

        def flush_line() -> None:
            joined = "".join(cur_line).strip()
            if joined:
                lines.append(joined)
            cur_line.clear()

        while i < n:
            ch = block[i]
            if ch in b" \t\r\n":
                i += 1
                continue
            if ch == ord("%"):
                nl = block.find(b"\n", i)
                i = n if nl == -1 else nl + 1
                continue
            if ch == ord("("):
                # Scan balanced literal string
                depth = 1
                j = i + 1
                while j < n and depth > 0:
                    if block[j] == ord("\\"):
                        j += 2
                        continue
                    if block[j] == ord("("):
                        depth += 1
                    elif block[j] == ord(")"):
                        depth -= 1
                    j += 1
                lit = _decode_pdf_literal(block[i + 1 : j - 1])
                i = j
                # Peek operator
                rest = block[i : i + 8].lstrip()
                if rest.startswith(b"Tj"):
                    cur_line.append(lit)
                elif rest.startswith((b"'", b'"')):
                    flush_line()
                    cur_line.append(lit)
                else:
                    cur_line.append(lit)
                continue
            if ch == ord("<") and i + 1 < n and block[i + 1] != ord("<"):
                end_h = block.find(b">", i + 1)
                if end_h != -1:
                    cur_line.append(_decode_pdf_hex(block[i + 1 : end_h], cmap))
                    i = end_h + 1
                    continue
            if ch == ord("["):
                # TJ array: collect strings and add space on large negative kerning.
                j = i + 1
                while j < n and block[j] != ord("]"):
                    if block[j] == ord("("):
                        depth = 1
                        k = j + 1
                        while k < n and depth > 0:
                            if block[k] == ord("\\"):
                                k += 2
                                continue
                            if block[k] == ord("("):
                                depth += 1
                            elif block[k] == ord(")"):
                                depth -= 1
                            k += 1
                        cur_line.append(_decode_pdf_literal(block[j + 1 : k - 1]))
                        j = k
                    elif block[j] == ord("<") and j + 1 < n and block[j + 1] != ord("<"):
                        end_h = block.find(b">", j + 1)
                        if end_h != -1:
                            cur_line.append(_decode_pdf_hex(block[j + 1 : end_h], cmap))
                            j = end_h + 1
                        else:
                            j += 1
                    elif block[j : j + 1] in b"-0123456789.":
                        k = j + 1
                        while k < n and block[k : k + 1] in b"0123456789.":
                            k += 1
                        try:
                            kern = float(block[j:k])
                            if kern < -180.0 and cur_line and not cur_line[-1].endswith(" "):
                                cur_line.append(" ")
                        except ValueError:
                            pass
                        j = k
                    else:
                        j += 1
                i = j + 1
                continue

            # Detect Tm / Td / TD / T* line transitions
            m_op = re.match(rb"([+-]?\d*\.?\d+)\s+([+-]?\d*\.?\d+)\s+(Td|TD)\b", block[i : i + 40])
            if m_op:
                try:
                    dy = float(m_op.group(2))
                    if abs(dy) > 1.0:
                        flush_line()
                except ValueError:
                    pass
                i += m_op.end()
                continue
            m_tm = re.match(
                rb"[+-]?\d*\.?\d+\s+[+-]?\d*\.?\d+\s+[+-]?\d*\.?\d+\s+[+-]?\d*\.?\d+\s+[+-]?\d*\.?\d+\s+([+-]?\d*\.?\d+)\s+Tm\b",
                block[i : i + 90],
            )
            if m_tm:
                try:
                    y_val = float(m_tm.group(1))
                    if last_y is not None and abs(y_val - last_y) > 2.0:
                        flush_line()
                    last_y = y_val
                except ValueError:
                    pass
                i += m_tm.end()
                continue
            if block[i : i + 2] == b"T*":
                flush_line()
                i += 2
                continue
            i += 1

        flush_line()
    return lines


def read_pdf(path: str) -> DocumentModel:
    """Extract text pages from an unencrypted PDF into a DocumentModel."""
    with open(path, "rb") as fh:
        raw = fh.read()

    if not raw.lstrip().startswith(b"%PDF-"):
        raise ValueError("Not a valid PDF file.")
    if b"/Encrypt" in raw:
        raise ValueError("Encrypted PDFs are not supported without external decryption.")

    # Decode all object streams and standalone streams.
    obj_streams: dict[int, bytes] = {}
    all_decoded: list[bytes] = []
    obj_bodies: dict[int, bytes] = {}

    for m in _OBJ_RE.finditer(raw):
        oid = int(m.group(1))
        body = m.group(3)
        obj_bodies[oid] = body
        sm = _STREAM_RE.search(body)
        if sm:
            dec = _decode_stream(sm.group(1), sm.group(2))
            if dec:
                obj_streams[oid] = dec
                all_decoded.append(dec)

    if not all_decoded:
        for sm in _STREAM_RE.finditer(raw):
            dec = _decode_stream(sm.group(1), sm.group(2))
            if dec:
                all_decoded.append(dec)

    cmap = _parse_tounicode_cmaps(all_decoded)

    # Order content streams by /Type /Page /Contents references when available.
    page_groups: list[list[str]] = []
    for oid, body in obj_bodies.items():
        if re.search(rb"/Type\s*/Page\b(?!s)", body):
            ref_ids = [int(r) for r in re.findall(rb"/Contents\s+(\d+)\s+\d+\s+R", body)]
            if not ref_ids:
                arr_m = re.search(rb"/Contents\s*\[(.*?)\]", body, re.S)
                if arr_m:
                    ref_ids = [int(r) for r in re.findall(rb"(\d+)\s+\d+\s+R", arr_m.group(1))]
            page_lines: list[str] = []
            for cid in ref_ids:
                if cid in obj_streams:
                    page_lines.extend(_extract_bt_lines(obj_streams[cid], cmap))
            if page_lines:
                page_groups.append(page_lines)

    if not page_groups:
        fallback_lines: list[str] = []
        for dec in all_decoded:
            if b"BT" in dec:
                fallback_lines.extend(_extract_bt_lines(dec, cmap))
        if fallback_lines:
            page_groups.append(fallback_lines)

    if not page_groups:
        raise ValueError(
            "No extractable text streams found in this PDF (it may be scanned images or unsupported compression)."
        )

    paragraphs: list[ParagraphMeta] = []
    text_lines: list[str] = []
    for p_idx, p_lines in enumerate(page_groups):
        for l_idx, ln in enumerate(p_lines):
            p_props = ParaProps(page_break_before=True) if (p_idx > 0 and l_idx == 0) else ParaProps()
            paragraphs.append(ParagraphMeta(style_id="Normal", direct_para=p_props))
            text_lines.append(ln)

    doc = DocumentModel("")
    doc.piece_table = PieceTable("\n".join(text_lines))
    doc.paragraphs = paragraphs
    doc.selection = Selection(0, 0)
    return doc
