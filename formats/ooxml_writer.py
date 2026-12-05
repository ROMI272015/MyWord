"""OOXML (.docx) ZIP + XML exporter compatible with Word, LibreOffice, and Google Docs."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from typing import Iterable

from core.document_model import DocumentModel
from core.properties import CharProps, ParaProps

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _r(tag: str) -> str:
    return f"{{{R_NS}}}{tag}"


def _sub(parent: ET.Element, tag: str, attrib: dict[str, str] | None = None, text: str | None = None) -> ET.Element:
    el = ET.SubElement(parent, _w(tag), attrib or {})
    if text is not None:
        el.text = text
    return el


def _pt_to_twips(pt: float) -> str:
    return str(int(round(pt * 20.0)))


def _append_rpr(parent: ET.Element, cprops: CharProps, char_style_id: str | None = None) -> ET.Element | None:
    if char_style_id is None and cprops.is_empty():
        return None
    rpr = ET.SubElement(parent, _w("rPr"))
    if char_style_id:
        _sub(rpr, "rStyle", {_w("val"): char_style_id})
    if cprops.font_family:
        _sub(rpr, "rFonts", {_w("ascii"): cprops.font_family, _w("hAnsi"): cprops.font_family})
    if cprops.bold is not None:
        _sub(rpr, "b", {} if cprops.bold else {_w("val"): "0"})
    if cprops.italic is not None:
        _sub(rpr, "i", {} if cprops.italic else {_w("val"): "0"})
    if cprops.underline is not None:
        _sub(rpr, "u", {_w("val"): "single" if cprops.underline else "none"})
    if cprops.strikethrough is not None:
        _sub(rpr, "strike", {} if cprops.strikethrough else {_w("val"): "0"})
    if cprops.color:
        _sub(rpr, "color", {_w("val"): cprops.color.lstrip("#").upper()})
    if cprops.font_size is not None:
        hp = str(int(round(cprops.font_size * 2.0)))
        _sub(rpr, "sz", {_w("val"): hp})
        _sub(rpr, "szCs", {_w("val"): hp})
    if cprops.highlight:
        # Store hex or named highlight via w:shd for lossless hex fidelity.
        _sub(rpr, "shd", {_w("val"): "clear", _w("color"): "auto", _w("fill"): cprops.highlight.lstrip("#").upper()})
    if cprops.superscript:
        _sub(rpr, "vertAlign", {_w("val"): "superscript"})
    elif cprops.subscript:
        _sub(rpr, "vertAlign", {_w("val"): "subscript"})
    return rpr


def _append_ppr(
    parent: ET.Element,
    pprops: ParaProps,
    style_id: str | None = None,
) -> ET.Element | None:
    if style_id in (None, "Normal") and pprops.is_empty():
        return None
    ppr = ET.SubElement(parent, _w("pPr"))
    if style_id and style_id != "Normal":
        _sub(ppr, "pStyle", {_w("val"): style_id})
    if pprops.keep_with_next:
        _sub(ppr, "keepNext")
    if pprops.keep_together:
        _sub(ppr, "keepLines")
    if pprops.page_break_before:
        _sub(ppr, "pageBreakBefore")
    if pprops.widow_control is not None:
        _sub(ppr, "widowControl", {} if pprops.widow_control else {_w("val"): "0"})

    if pprops.list_type in ("bullet", "number"):
        num_pr = _sub(ppr, "numPr")
        _sub(num_pr, "ilvl", {_w("val"): str(pprops.list_level or 0)})
        _sub(num_pr, "numId", {_w("val"): "1" if pprops.list_type == "bullet" else "2"})

    if any(v is not None for v in (pprops.space_before, pprops.space_after, pprops.line_spacing)):
        sp_attrs: dict[str, str] = {}
        if pprops.space_before is not None:
            sp_attrs[_w("before")] = _pt_to_twips(pprops.space_before)
        if pprops.space_after is not None:
            sp_attrs[_w("after")] = _pt_to_twips(pprops.space_after)
        if pprops.line_spacing is not None:
            sp_attrs[_w("line")] = str(int(round(pprops.line_spacing * 240.0)))
            sp_attrs[_w("lineRule")] = "auto"
        _sub(ppr, "spacing", sp_attrs)

    if any(v is not None for v in (pprops.left_indent, pprops.right_indent, pprops.first_line_indent)):
        ind_attrs: dict[str, str] = {}
        if pprops.left_indent is not None:
            ind_attrs[_w("left")] = _pt_to_twips(pprops.left_indent)
        if pprops.right_indent is not None:
            ind_attrs[_w("right")] = _pt_to_twips(pprops.right_indent)
        if pprops.first_line_indent is not None:
            if pprops.first_line_indent < 0:
                ind_attrs[_w("hanging")] = _pt_to_twips(-pprops.first_line_indent)
            else:
                ind_attrs[_w("firstLine")] = _pt_to_twips(pprops.first_line_indent)
        _sub(ppr, "ind", ind_attrs)

    if pprops.alignment is not None:
        jc_val = "both" if pprops.alignment == "justify" else pprops.alignment
        _sub(ppr, "jc", {_w("val"): jc_val})
    return ppr


def _emit_run_text(r_el: ET.Element, text: str) -> None:
    """Split tabs cleanly into <w:tab/> and <w:t xml:space='preserve'> segments."""
    parts = text.split("\t")
    for idx, chunk in enumerate(parts):
        if chunk:
            t_el = _sub(r_el, "t", text=chunk)
            if chunk[0].isspace() or chunk[-1].isspace():
                t_el.set(f"{{{XML_NS}}}space", "preserve")
        if idx < len(parts) - 1:
            _sub(r_el, "tab")


def _build_styles_xml(doc: DocumentModel) -> bytes:
    ET.register_namespace("w", W_NS)
    root = ET.Element(_w("styles"))
    doc_defs = _sub(root, "docDefaults")
    rpr_def = _sub(doc_defs, "rPrDefault")
    _append_rpr(rpr_def, doc.styles.doc_default_char)
    ppr_def = _sub(doc_defs, "pPrDefault")
    _append_ppr(ppr_def, doc.styles.doc_default_para)

    for st in doc.styles.list_styles():
        st_el = _sub(root, "style", {_w("type"): st.kind, _w("styleId"): st.style_id})
        if st.style_id == "Normal":
            st_el.set(_w("default"), "1")
        _sub(st_el, "name", {_w("val"): st.name})
        if st.based_on:
            _sub(st_el, "basedOn", {_w("val"): st.based_on})
        if st.next_style:
            _sub(st_el, "next", {_w("val"): st.next_style})
        _append_ppr(st_el, st.para_props)
        _append_rpr(st_el, st.char_props)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _build_numbering_xml() -> bytes:
    ET.register_namespace("w", W_NS)
    root = ET.Element(_w("numbering"))

    # Abstract 0: bullets
    ab_b = _sub(root, "abstractNum", {_w("abstractNumId"): "0"})
    lvl_b = _sub(ab_b, "lvl", {_w("ilvl"): "0"})
    _sub(lvl_b, "start", {_w("val"): "1"})
    _sub(lvl_b, "numFmt", {_w("val"): "bullet"})
    _sub(lvl_b, "lvlText", {_w("val"): "•"})
    _sub(lvl_b, "lvlJc", {_w("val"): "left"})

    # Abstract 1: decimal numbers
    ab_n = _sub(root, "abstractNum", {_w("abstractNumId"): "1"})
    lvl_n = _sub(ab_n, "lvl", {_w("ilvl"): "0"})
    _sub(lvl_n, "start", {_w("val"): "1"})
    _sub(lvl_n, "numFmt", {_w("val"): "decimal"})
    _sub(lvl_n, "lvlText", {_w("val"): "%1."})
    _sub(lvl_n, "lvlJc", {_w("val"): "left"})

    num1 = _sub(root, "num", {_w("numId"): "1"})
    _sub(num1, "abstractNumId", {_w("val"): "0"})
    num2 = _sub(root, "num", {_w("numId"): "2"})
    _sub(num2, "abstractNumId", {_w("val"): "1"})

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _build_hdr_ftr_xml(tag_root: str, text: str) -> bytes:
    ET.register_namespace("w", W_NS)
    root = ET.Element(_w(tag_root))
    p = _sub(root, "p")
    r = _sub(p, "r")
    _emit_run_text(r, text)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _build_document_xml(doc: DocumentModel, has_header: bool, has_footer: bool) -> bytes:
    ET.register_namespace("w", W_NS)
    ET.register_namespace("r", R_NS)
    root = ET.Element(_w("document"))
    body = _sub(root, "body")

    ranges = doc.paragraph_ranges()
    for p_idx, (_p_start, _p_end, meta) in enumerate(ranges):
        p_el = _sub(body, "p")
        _append_ppr(p_el, meta.direct_para, style_id=meta.style_id)
        for _rs, _re, chunk, _resolved, c_style, d_char in doc.iter_paragraph_runs(p_idx):
            r_el = _sub(p_el, "r")
            _append_rpr(r_el, d_char, char_style_id=c_style)
            _emit_run_text(r_el, chunk)

    sec = doc.section
    sect_pr = _sub(body, "sectPr")
    if has_header:
        _sub(sect_pr, "headerReference", {_w("type"): "default", _r("id"): "rId3"})
    if has_footer:
        _sub(sect_pr, "footerReference", {_w("type"): "default", _r("id"): "rId4"})
    _sub(sect_pr, "pgSz", {_w("w"): _pt_to_twips(sec.page_width), _w("h"): _pt_to_twips(sec.page_height)})
    _sub(
        sect_pr,
        "pgMar",
        {
            _w("top"): _pt_to_twips(sec.margin_top),
            _w("right"): _pt_to_twips(sec.margin_right),
            _w("bottom"): _pt_to_twips(sec.margin_bottom),
            _w("left"): _pt_to_twips(sec.margin_left),
            _w("header"): "720",
            _w("footer"): "720",
            _w("gutter"): "0",
        },
    )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _build_content_types_xml(has_header: bool, has_footer: bool) -> bytes:
    ET.register_namespace("", CT_NS)
    root = ET.Element(f"{{{CT_NS}}}Types")
    ET.SubElement(root, f"{{{CT_NS}}}Default", {"Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml"})
    ET.SubElement(root, f"{{{CT_NS}}}Default", {"Extension": "xml", "ContentType": "application/xml"})
    overrides: list[tuple[str, str]] = [
        ("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
        ("/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"),
        ("/word/numbering.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"),
    ]
    if has_header:
        overrides.append(("/word/header1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"))
    if has_footer:
        overrides.append(("/word/footer1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"))
    for part, ctype in overrides:
        ET.SubElement(root, f"{{{CT_NS}}}Override", {"PartName": part, "ContentType": ctype})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _build_rels_xml(entries: Iterable[tuple[str, str, str]]) -> bytes:
    ET.register_namespace("", PKG_REL_NS)
    root = ET.Element(f"{{{PKG_REL_NS}}}Relationships")
    for rid, rtype, target in entries:
        ET.SubElement(root, f"{{{PKG_REL_NS}}}Relationship", {"Id": rid, "Type": rtype, "Target": target})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_docx(doc: DocumentModel, path: str) -> None:
    """Serialize DocumentModel as a valid OOXML .docx archive at path."""
    has_header = bool(doc.section.header_text)
    has_footer = bool(doc.section.footer_text)

    doc_rels = [
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles", "styles.xml"),
        ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering", "numbering.xml"),
    ]
    if has_header:
        doc_rels.append(("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header", "header1.xml"))
    if has_footer:
        doc_rels.append(("rId4", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer", "footer1.xml"))

    root_rels = [
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "word/document.xml")
    ]

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _build_content_types_xml(has_header, has_footer))
        zf.writestr("_rels/.rels", _build_rels_xml(root_rels))
        zf.writestr("word/_rels/document.xml.rels", _build_rels_xml(doc_rels))
        zf.writestr("word/styles.xml", _build_styles_xml(doc))
        zf.writestr("word/numbering.xml", _build_numbering_xml())
        zf.writestr("word/document.xml", _build_document_xml(doc, has_header, has_footer))
        if has_header:
            zf.writestr("word/header1.xml", _build_hdr_ftr_xml("hdr", doc.section.header_text))
        if has_footer:
            zf.writestr("word/footer1.xml", _build_hdr_ftr_xml("ftr", doc.section.footer_text))
