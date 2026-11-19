"""把页面数据渲染成成品 docx。

核心思路：复制模板里的"封面段落 / 内页段落"，只做三件事——
换图片、换文字、重编号，其余几何与样式一律不动。
"""

from __future__ import annotations

import copy
import hashlib
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .docx_template import (
    NS,
    Template,
    clone_unit,
    has_text,
    is_cjk,
    is_latin,
    localname,
    q,
    run_text,
)
from .text_fit import (
    available_width_pt,
    enable_single_line,
    ensure_autofit,
    shrink_to_fit,
)
from .style import TemplateStyle, apply_style

RELS_PART = "word/_rels/document.xml.rels"
CONTENT_TYPES_PART = "[Content_Types].xml"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
IMAGE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
XML_NS = "http://www.w3.org/XML/1998/namespace"

CONTENT_TYPE_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
}

_white_png_cache: bytes | None = None


class BuildError(Exception):
    """数据或模板不匹配，无法生成。"""


@dataclass
class Slot:
    image: Path | None = None
    en: str = ""
    cn: str = ""
    label: str = ""

    @property
    def blank(self) -> bool:
        return self.image is None


@dataclass
class RenderReport:
    output: Path
    sheets: int = 0
    slots: int = 0
    media: int = 0
    warnings: list = field(default_factory=list)


class ImageRegistry:
    """按内容去重地登记图片，返回关系 ID。"""

    def __init__(self) -> None:
        self._by_hash: dict[str, str] = {}
        self._items: list[tuple[str, str, bytes]] = []
        self._exts: set[str] = set()

    def add(self, data: bytes, ext: str) -> str:
        digest = hashlib.sha1(data).hexdigest()
        if digest in self._by_hash:
            return self._by_hash[digest]
        ext = (ext or "png").lower().lstrip(".")
        index = len(self._items) + 1
        rel_id = f"rIdImg{index}"
        name = f"image{index}.{ext}"
        self._items.append((rel_id, name, data))
        self._exts.add(ext)
        self._by_hash[digest] = rel_id
        return rel_id

    @property
    def extensions(self) -> list[str]:
        return sorted(self._exts)

    def items(self) -> list[tuple[str, str, bytes]]:
        return list(self._items)


def _white_png() -> bytes:
    global _white_png_cache
    if _white_png_cache is None:
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (1254, 1254), "white").save(buffer, "PNG")
        _white_png_cache = buffer.getvalue()
    return _white_png_cache


def _slot_payload(slot: Slot) -> tuple[bytes, str]:
    if slot.image is None:
        return _white_png(), "png"
    path = Path(slot.image)
    if not path.is_file():
        raise BuildError(f"图片不存在：{path}")
    return path.read_bytes(), (path.suffix or ".png").lstrip(".")


def render(
    template: Template,
    output: str | Path,
    cover: Slot,
    pages: list[Slot],
    autofit: bool = True,
    style: TemplateStyle | None = None,
) -> RenderReport:
    """生成 docx：1 页封面 + 若干内页，按模板的每张纸页数自动拼版。"""
    output = Path(output)
    report = RenderReport(output=output)

    if template.cover_slots != 1:
        raise BuildError(f"封面模板需要正好 1 张图，当前有 {template.cover_slots} 张")

    registry = ImageRegistry()
    doc = copy.deepcopy(template.document)
    body = doc.find("w:body", NS)
    for child in list(body):
        body.remove(child)

    cover_unit = clone_unit(template.cover_unit)
    if style is not None:
        apply_style(cover_unit[0], style, "cover")
    # 封面标题单行渲染：不换行、框高固定，最小 20pt
    _fill_sheet(cover_unit[0], [cover], registry, report, autofit, cover_title=True)
    for el in cover_unit:
        body.append(el)
    report.sheets += 1
    report.slots += 0 if cover.blank else 1

    per_sheet = template.page_slots
    total = len(pages)
    for start in range(0, total, per_sheet):
        chunk = list(pages[start : start + per_sheet])
        while len(chunk) < per_sheet:
            chunk.append(Slot())
        unit = clone_unit(template.page_unit)
        if style is not None:
            apply_style(unit[0], style, "page")
        if start + per_sheet >= total:
            # 最后一页沿用 body 末尾的 sectPr，避免多出一个空节（多一页空白）
            _drop_inner_section(unit)
        _fill_sheet(unit[0], chunk, registry, report, autofit)
        for el in unit:
            body.append(el)
        report.sheets += 1
        report.slots += sum(0 if slot.blank else 1 for slot in chunk)

    body.append(copy.deepcopy(template.sect_pr))
    _renumber_ids(doc)

    xml = etree.tostring(
        doc, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    _write_package(template.path, output, xml, registry)
    report.media = len(registry.items())
    return report


def _drop_inner_section(unit: list) -> None:
    """去掉段落级 sectPr，让这一节沿用 body 末尾的页面设置。"""
    for element in unit:
        p_pr = element.find("w:pPr", NS)
        if p_pr is None:
            continue
        sect = p_pr.find("w:sectPr", NS)
        if sect is not None:
            p_pr.remove(sect)


def _fill_sheet(
    paragraph,
    slots: list[Slot],
    registry: ImageRegistry,
    report: RenderReport,
    autofit: bool,
    cover_title: bool = False,
) -> None:
    blips = paragraph.findall(".//a:blip", NS)
    if len(blips) != len(slots):
        raise BuildError(f"模板这一页有 {len(blips)} 张图，但数据有 {len(slots)} 页")

    for blip, slot in zip(blips, slots):
        data, ext = _slot_payload(slot)
        blip.set(q("r", "embed"), registry.add(data, ext))
        link = q("r", "link")
        if blip.get(link) is not None:
            del blip.attrib[link]
        _drop_src_rect(blip)

    boxes = [
        box
        for box in paragraph.findall(".//wps:txbx/w:txbxContent", NS)
        if has_text(box)
    ]
    if not boxes:
        report.warnings.append("这一页没有找到文本框，只能换图不能换字")
        return
    if len(boxes) != len(slots):
        report.warnings.append(
            f"文本框数量（{len(boxes)}）与页面数（{len(slots)}）不一致，文字按顺序填充"
        )

    for index, slot in enumerate(slots):
        if index >= len(boxes):
            break
        _apply_text(boxes[index], slot, report, autofit, cover_title)

    if autofit:
        ensure_autofit(paragraph)


def _drop_src_rect(blip) -> None:
    """删掉模板图片的裁剪（a:srcRect）。

    模板封面图按原图比例裁过（l/t/r/b 非 0），换图后会把新图切掉一圈。
    只动裁剪，不碰 a:ext / wp:extent，图片框宽高保持模板原值。
    """
    blip_fill = blip.getparent()
    if blip_fill is None or localname(blip_fill) != "blipFill":
        return
    for src_rect in blip_fill.findall("a:srcRect", NS):
        blip_fill.remove(src_rect)


def _apply_text(
    box,
    slot: Slot,
    report: RenderReport,
    autofit: bool,
    cover_title: bool = False,
) -> None:
    en = "" if slot.blank else (slot.en or "").strip()
    cn = "" if slot.blank else (slot.cn or "").strip()
    shape = box.getparent().getparent()
    if cover_title:
        # 封面标题固定单行：不换行、不自动长高，缩字下限 20pt
        enable_single_line(shape)
    width = available_width_pt(shape)
    found_en = found_cn = False

    for paragraph in box.findall("w:p", NS):
        runs = paragraph.findall("w:r", NS)
        classes = [_run_class(run_text(r)) for r in runs]
        has_en = "latin" in classes
        has_cn = "cjk" in classes
        found_en = found_en or has_en
        found_cn = found_cn or has_cn
        if not has_en and not has_cn:
            continue

        _rewrite_paragraph(paragraph, en if has_en else None, cn if has_cn else None)
        if autofit:
            min_size = 20 if cover_title else None
            if has_en and en:
                shrink_to_fit(
                    paragraph, en, width, max_lines=1, min_size_pt=min_size
                )
            if has_cn and cn:
                shrink_to_fit(
                    paragraph, cn, width, max_lines=1, min_size_pt=min_size
                )

    label = slot.label or en or cn or "空白页"
    if en and not found_en:
        report.warnings.append(f"{label}: 没有可用的英文文字框")
    if cn and not found_cn:
        report.warnings.append(f"{label}: 没有可用的中文文字框")

    if cover_title:
        _drop_empty_paragraphs(box)


def _drop_empty_paragraphs(box) -> None:
    """删掉文本框里没有文字的 w:p，至少保留一个。

    模板封面标题框末尾常带一个空段落，导出后会在标题下方多占一行高度。
    只清理封面标题框，内页文本框保持模板原样。
    """
    paragraphs = box.findall("w:p", NS)
    if len(paragraphs) <= 1:
        return
    empties = []
    for paragraph in paragraphs:
        if has_text(paragraph):
            continue
        if paragraph.findall(".//w:drawing", NS) or paragraph.findall(".//w:pict", NS):
            continue
        empties.append(paragraph)
    for paragraph in empties[: len(paragraphs) - 1]:
        box.remove(paragraph)


def _run_class(text: str) -> str:
    if is_cjk(text):
        return "cjk"
    if is_latin(text):
        return "latin"
    return ""


def _rewrite_paragraph(paragraph, en: str | None, cn: str | None) -> None:
    """按原 run 的字符占比重新分配文字，保留逐字配色/描边等艺术字效果。"""
    runs = paragraph.findall("w:r", NS)
    texts = [run_text(run) for run in runs]
    classes = [_run_class(text) for text in texts]

    for cls, target in (("latin", en), ("cjk", cn)):
        if target is None:
            continue
        indexes = [i for i, value in enumerate(classes) if value == cls]
        if not indexes:
            continue
        # 把首尾之间的标点/空格 run 也算进来，避免它们被留在原地造成重复
        items = [
            (runs[i], texts[i]) for i in range(indexes[0], indexes[-1] + 1) if texts[i]
        ]
        _distribute_text(items, target)


def _distribute_text(items: list, text: str) -> None:
    """把 text 按各 run 原有文字长度等比切开，尽量保持每个 run 的样式。"""
    if not items:
        return
    if not text:
        for run, _old in items:
            _clear_run_text(run)
        return

    lengths = [len(old) for _run, old in items]
    total = sum(lengths) or len(items)
    boundaries = [0]
    for length in lengths:
        boundaries.append(boundaries[-1] + length)
    scaled = [round(point * len(text) / total) for point in boundaries]

    for (run, _old), start, end in zip(items, scaled, scaled[1:]):
        _write_run_text(run, text[start:end])


def _write_run_text(run, text: str) -> None:
    node = run.find("w:t", NS)
    if node is None:
        node = etree.SubElement(run, q("w", "t"))
    node.text = text
    if text != text.strip():
        node.set(f"{{{XML_NS}}}space", "preserve")


def _clear_run_text(run) -> None:
    for node in run.findall("w:t", NS):
        run.remove(node)


def _renumber_ids(root) -> None:
    """重排所有 id / paraId，避免复制段落导致 Word 报"文件损坏"。"""
    id_ns = {NS["wp"], NS["wps"], NS["pic"], NS["wpg"]}
    counter = 1000
    hex_counter = 1
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for key in list(el.attrib):
            qname = etree.QName(key)
            if qname.localname == "id" and qname.namespace in id_ns:
                counter += 1
                el.set(key, str(counter))
            elif qname.localname in ("paraId", "textId"):
                el.set(key, f"{hex_counter:08X}")
                hex_counter += 1
            elif qname.localname == "anchorId":
                el.set(key, f"{hex_counter:08X}")
                hex_counter += 1


def _write_package(
    template_path: Path,
    output: Path,
    document_xml: bytes,
    registry: ImageRegistry,
) -> None:
    with zipfile.ZipFile(template_path) as zf:
        parts: list[tuple[str, bytes]] = []
        for info in zf.infolist():
            name = info.filename
            if name in ("word/document.xml", RELS_PART) or name.startswith("word/media/"):
                continue
            parts.append((name, zf.read(name)))
        rels_raw = zf.read(RELS_PART)

    parts = _ensure_content_types(parts, registry.extensions)
    rels = _build_rels(rels_raw, registry)

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in parts:
            zout.writestr(name, data)
        zout.writestr("word/document.xml", document_xml)
        zout.writestr(RELS_PART, rels)
        for _rel_id, name, data in registry.items():
            zout.writestr(f"word/media/{name}", data)


def _ensure_content_types(
    parts: list[tuple[str, bytes]], extensions: list[str]
) -> list[tuple[str, bytes]]:
    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    for index, (name, data) in enumerate(parts):
        if name != CONTENT_TYPES_PART:
            continue
        root = etree.fromstring(data)
        existing = {
            (node.get("Extension") or "").lower()
            for node in root.findall(f"{{{ct_ns}}}Default")
        }
        for ext in extensions:
            if ext.lower() in existing:
                continue
            etree.SubElement(
                root,
                f"{{{ct_ns}}}Default",
                Extension=ext,
                ContentType=CONTENT_TYPE_BY_EXT.get(ext.lower(), "application/octet-stream"),
            )
        parts[index] = (
            name,
            etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True),
        )
        break
    return parts


def _build_rels(raw: bytes, registry: ImageRegistry) -> bytes:
    root = etree.fromstring(raw)
    for rel in list(root):
        if (rel.get("Type") or "").endswith("/image"):
            root.remove(rel)
    for rel_id, name, _data in registry.items():
        etree.SubElement(
            root,
            f"{{{PKG_REL_NS}}}Relationship",
            Id=rel_id,
            Type=IMAGE_REL_TYPE,
            Target=f"media/{name}",
        )
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
