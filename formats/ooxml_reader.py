"""OOXML (.docx) ZIP + XML importer mapping paragraphs, runs, styles, lists, and sections."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile

from core.document_model import DocumentModel, ParagraphMeta, RunSpan, Selection
from core.properties import CharProps, ParaProps, SectionProps
from core.styles import Style

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _attr(el: ET.Element, name: str) -> str | None:
    return el.attrib.get(_w(name)) or el.attrib.get(name)


def _bool_prop(el: ET.Element | None) -> bool | None:
    if el is None:
        return None
    val = _attr(el, "val")
    if val is None:
        return True
    return val.lower() not in ("0", "false", "off")


def _twips_to_pt(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        return float(val) / 20.0
    except ValueError:
        return None


def _parse_rpr(rpr: ET.Element | None) -> tuple[str | None, CharProps]:
    if rpr is None:
        return None, CharProps()
    rstyle_el = rpr.find(_w("rStyle"))
    char_style_id = _attr(rstyle_el, "val") if rstyle_el is not None else None

    fonts_el = rpr.find(_w("rFonts"))
    font_family = None
    if fonts_el is not None:
        font_family = _attr(fonts_el, "ascii") or _attr(fonts_el, "hAnsi") or _attr(fonts_el, "cs")

    sz_el = rpr.find(_w("sz"))
    font_size = None
    if sz_el is not None:
        raw = _attr(sz_el, "val")
        if raw:
            try:
                font_size = float(raw) / 2.0
            except ValueError:
                pass

    bold = _bool_prop(rpr.find(_w("b")))
    italic = _bool_prop(rpr.find(_w("i")))
    strike = _bool_prop(rpr.find(_w("strike")))

    u_el = rpr.find(_w("u"))
    underline = None
    if u_el is not None:
        u_val = (_attr(u_el, "val") or "single").lower()
        underline = u_val != "none"

    color_el = rpr.find(_w("color"))
    color = None
    if color_el is not None:
        cval = _attr(color_el, "val")
        if cval and cval.lower() != "auto":
            color = f"#{cval}" if not cval.startswith("#") else cval

    shd_el = rpr.find(_w("shd"))
    highlight = None
    if shd_el is not None:
        fill = _attr(shd_el, "fill")
        if fill and fill.lower() != "auto":
            highlight = f"#{fill}" if not fill.startswith("#") else fill
    if highlight is None:
        hl_el = rpr.find(_w("highlight"))
        if hl_el is not None and _attr(hl_el, "val") == "yellow":
            highlight = "#FEF08A"

    vert_el = rpr.find(_w("vertAlign"))
    superscript = None
    subscript = None
    if vert_el is not None:
        v = _attr(vert_el, "val")
        if v == "superscript":
            superscript = True
        elif v == "subscript":
            subscript = True

    return char_style_id, CharProps(
        font_family=font_family,
        font_size=font_size,
        bold=bold,
        italic=italic,
        underline=underline,
        strikethrough=strike,
        color=color,
        highlight=highlight,
        superscript=superscript,
        subscript=subscript,
    )


def _parse_ppr(
    ppr: ET.Element | None,
    num_map: dict[str, str],
) -> tuple[str | None, ParaProps]:
    if ppr is None:
        return None, ParaProps()
    pstyle_el = ppr.find(_w("pStyle"))
    style_id = _attr(pstyle_el, "val") if pstyle_el is not None else None

    jc_el = ppr.find(_w("jc"))
    alignment = None
    if jc_el is not None:
        jval = (_attr(jc_el, "val") or "").lower()
        if jval == "both":
            alignment = "justify"
        elif jval in ("left", "center", "right", "justify"):
            alignment = jval  # type: ignore[assignment]

    sp_el = ppr.find(_w("spacing"))
    space_before = None
    space_after = None
    line_spacing = None
    if sp_el is not None:
        space_before = _twips_to_pt(_attr(sp_el, "before"))
        space_after = _twips_to_pt(_attr(sp_el, "after"))
        line_val = _attr(sp_el, "line")
        line_rule = (_attr(sp_el, "lineRule") or "auto").lower()
        if line_val and line_rule == "auto":
            try:
                line_spacing = round(float(line_val) / 240.0, 2)
            except ValueError:
                pass

    ind_el = ppr.find(_w("ind"))
    left_indent = None
    right_indent = None
    first_line_indent = None
    if ind_el is not None:
        left_indent = _twips_to_pt(_attr(ind_el, "left"))
        right_indent = _twips_to_pt(_attr(ind_el, "right"))
        hanging = _twips_to_pt(_attr(ind_el, "hanging"))
        first_line = _twips_to_pt(_attr(ind_el, "firstLine"))
        if hanging is not None:
            first_line_indent = -hanging
        elif first_line is not None:
            first_line_indent = first_line

    list_type = None
    list_level = None
    num_pr = ppr.find(_w("numPr"))
    if num_pr is not None:
        num_id_el = num_pr.find(_w("numId"))
        ilvl_el = num_pr.find(_w("ilvl"))
        if ilvl_el is not None:
            try:
                list_level = int(_attr(ilvl_el, "val") or "0")
            except ValueError:
                list_level = 0
        if num_id_el is not None:
            nid = _attr(num_id_el, "val") or ""
            fmt = num_map.get(nid, "bullet")
            list_type = "bullet" if fmt == "bullet" else "number"

    return style_id, ParaProps(
        alignment=alignment,  # type: ignore[arg-type]
        space_before=space_before,
        space_after=space_after,
        line_spacing=line_spacing,
        left_indent=left_indent,
        right_indent=right_indent,
        first_line_indent=first_line_indent,
        keep_with_next=_bool_prop(ppr.find(_w("keepNext"))),
        keep_together=_bool_prop(ppr.find(_w("keepLines"))),
        widow_control=_bool_prop(ppr.find(_w("widowControl"))),
        page_break_before=_bool_prop(ppr.find(_w("pageBreakBefore"))),
        list_type=list_type,  # type: ignore[arg-type]
        list_level=list_level,
    )


def _load_numbering_map(zf: zipfile.ZipFile) -> dict[str, str]:
    """Map numId -> 'bullet' | 'decimal' from word/numbering.xml."""
    if "word/numbering.xml" not in zf.namelist():
        return {}
    root = ET.fromstring(zf.read("word/numbering.xml"))
    abstract_fmt: dict[str, str] = {}
    for ab in root.findall(_w("abstractNum")):
        ab_id = _attr(ab, "abstractNumId")
        lvl0 = ab.find(_w("lvl"))
        if ab_id and lvl0 is not None:
            nfmt = lvl0.find(_w("numFmt"))
            if nfmt is not None:
                abstract_fmt[ab_id] = _attr(nfmt, "val") or "bullet"
    num_map: dict[str, str] = {}
    for num in root.findall(_w("num")):
        nid = _attr(num, "numId")
        ab_ref = num.find(_w("abstractNumId"))
        if nid and ab_ref is not None:
            ab_id = _attr(ab_ref, "val") or ""
            num_map[nid] = abstract_fmt.get(ab_id, "bullet")
    return num_map


def _load_styles(zf: zipfile.ZipFile, doc: DocumentModel) -> None:
    if "word/styles.xml" not in zf.namelist():
        return
    root = ET.fromstring(zf.read("word/styles.xml"))
    doc_defs = root.find(_w("docDefaults"))
    if doc_defs is not None:
        rdef = doc_defs.find(f"{_w('rPrDefault')}/{_w('rPr')}")
        if rdef is not None:
            _cs, cp = _parse_rpr(rdef)
            doc.styles.doc_default_char = doc.styles.doc_default_char.merge(cp)
        pdef = doc_defs.find(f"{_w('pPrDefault')}/{_w('pPr')}")
        if pdef is not None:
            _ps, pp = _parse_ppr(pdef, {})
            doc.styles.doc_default_para = doc.styles.doc_default_para.merge(pp)

    for st_el in root.findall(_w("style")):
        sid = _attr(st_el, "styleId")
        kind = _attr(st_el, "type")
        if not sid or kind not in ("paragraph", "character"):
            continue
        name_el = st_el.find(_w("name"))
        name = _attr(name_el, "val") if name_el is not None else sid
        based_el = st_el.find(_w("basedOn"))
        based_on = _attr(based_el, "val") if based_el is not None else None
        next_el = st_el.find(_w("next"))
        next_style = _attr(next_el, "val") if next_el is not None else None
        _, pp = _parse_ppr(st_el.find(_w("pPr")), {})
        _, cp = _parse_rpr(st_el.find(_w("rPr")))
        doc.styles.register(
            Style(
                style_id=sid,
                name=name or sid,
                kind=kind,  # type: ignore[arg-type]
                based_on=based_on,
                next_style=next_style,
                char_props=cp,
                para_props=pp,
            )
        )


def _extract_run_text_and_breaks(el: ET.Element) -> tuple[str, bool]:
    """Extract text + tabs from a <w:r> element and report if it contains a page break."""
    parts: list[str] = []
    has_page_break = False
    for child in el:
        if child.tag == _w("t") and child.text:
            parts.append(child.text)
        elif child.tag == _w("tab"):
            parts.append("\t")
        elif child.tag == _w("br"):
            if (_attr(child, "type") or "").lower() == "page":
                has_page_break = True
            else:
                parts.append(" ")
    return "".join(parts), has_page_break


def _iter_paragraphs(container: ET.Element) -> list[ET.Element]:
    """Collect <w:p> elements inside body, tables, or structured document tags."""
    out: list[ET.Element] = []
    for child in container:
        if child.tag == _w("p"):
            out.append(child)
        elif child.tag in (_w("tbl"), _w("tr"), _w("tc"), _w("sdt"), _w("sdtContent")):
            out.extend(_iter_paragraphs(child))
    return out


def _iter_runs(p_el: ET.Element) -> list[ET.Element]:
    """Collect <w:r> elements directly or wrapped inside hyperlinks/revisions."""
    out: list[ET.Element] = []
    for child in p_el:
        if child.tag == _w("r"):
            out.append(child)
        elif child.tag in (_w("hyperlink"), _w("ins"), _w("smartTag"), _w("sdtContent")):
            out.extend(_iter_runs(child))
    return out


def _extract_plain_xml_text(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    parts: list[str] = []
    for el in root.iter():
        if el.tag == _w("t") and el.text:
            parts.append(el.text)
        elif el.tag == _w("tab"):
            parts.append("\t")
    return "".join(parts)


def read_docx(path: str) -> DocumentModel:
    """Load a .docx OOXML archive into a fresh DocumentModel."""
    doc = DocumentModel("")
    with zipfile.ZipFile(path, "r") as zf:
        _load_styles(zf, doc)
        num_map = _load_numbering_map(zf)
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        body = doc_root.find(_w("body"))
        if body is None:
            return doc

        # Load document relationships for header/footer resolution.
        rels_map: dict[str, str] = {}
        if "word/_rels/document.xml.rels" in zf.namelist():
            rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
            for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship"):
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target")
                if rid and target:
                    rels_map[rid] = target

        p_elements = _iter_paragraphs(body)
        full_text_parts: list[str] = []
        paragraphs: list[ParagraphMeta] = []
        runs: list[RunSpan] = []
        cp_cursor = 0
        pending_page_break = False

        for p_idx, p_el in enumerate(p_elements):
            style_id, p_props = _parse_ppr(p_el.find(_w("pPr")), num_map)
            if pending_page_break:
                p_props = p_props.merge(ParaProps(page_break_before=True))
                pending_page_break = False

            eff_style = style_id or "Normal"
            if eff_style not in {s.style_id for s in doc.styles.list_styles()}:
                eff_style = "Normal"
            paragraphs.append(ParagraphMeta(style_id=eff_style, direct_para=p_props))

            p_text_parts: list[str] = []
            for r_el in _iter_runs(p_el):
                chunk, has_pb = _extract_run_text_and_breaks(r_el)
                if has_pb:
                    pending_page_break = True
                if not chunk:
                    continue
                c_style, c_props = _parse_rpr(r_el.find(_w("rPr")))
                start_cp = cp_cursor
                end_cp = cp_cursor + len(chunk)
                if c_style is not None or not c_props.is_empty():
                    runs.append(RunSpan(start_cp, end_cp, c_style, c_props))
                p_text_parts.append(chunk)
                cp_cursor = end_cp

            full_text_parts.append("".join(p_text_parts))
            if p_idx < len(p_elements) - 1:
                full_text_parts.append("\n")
                cp_cursor += 1

        if not paragraphs:
            paragraphs = [ParagraphMeta()]

        # Read section geometry & headers/footers.
        sect_pr = body.find(_w("sectPr"))
        sec = doc.section
        if sect_pr is not None:
            pg_sz = sect_pr.find(_w("pgSz"))
            pg_mar = sect_pr.find(_w("pgMar"))
            pw = _twips_to_pt(_attr(pg_sz, "w")) if pg_sz is not None else None
            ph = _twips_to_pt(_attr(pg_sz, "h")) if pg_sz is not None else None
            mt = _twips_to_pt(_attr(pg_mar, "top")) if pg_mar is not None else None
            mb = _twips_to_pt(_attr(pg_mar, "bottom")) if pg_mar is not None else None
            ml = _twips_to_pt(_attr(pg_mar, "left")) if pg_mar is not None else None
            mr = _twips_to_pt(_attr(pg_mar, "right")) if pg_mar is not None else None

            hdr_text = ""
            ftr_text = ""
            for href in sect_pr.findall(_w("headerReference")):
                rid = href.attrib.get(f"{{{R_NS}}}id")
                if rid and rid in rels_map:
                    part = f"word/{rels_map[rid].lstrip('/')}"
                    if part in zf.namelist():
                        hdr_text = _extract_plain_xml_text(zf.read(part))
                        break
            for fref in sect_pr.findall(_w("footerReference")):
                rid = fref.attrib.get(f"{{{R_NS}}}id")
                if rid and rid in rels_map:
                    part = f"word/{rels_map[rid].lstrip('/')}"
                    if part in zf.namelist():
                        ftr_text = _extract_plain_xml_text(zf.read(part))
                        break

            page_name = "Letter" if (pw and abs(pw - 612.0) < 2.0) else "A4"
            sec = SectionProps(
                page_name=page_name,
                page_width=pw or sec.page_width,
                page_height=ph or sec.page_height,
                margin_top=mt if mt is not None else sec.margin_top,
                margin_bottom=mb if mb is not None else sec.margin_bottom,
                margin_left=ml if ml is not None else sec.margin_left,
                margin_right=mr if mr is not None else sec.margin_right,
                header_text=hdr_text,
                footer_text=ftr_text,
            )

        from core.piece_table import PieceTable

        doc.piece_table = PieceTable("".join(full_text_parts))
        doc.paragraphs = paragraphs
        doc.runs = runs
        doc.section = sec
        doc.selection = Selection(0, 0)
        doc._normalize_runs()
        return doc
