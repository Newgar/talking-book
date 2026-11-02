#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把编辑过的 docx 洗成干净模板：只保留「封面 + 一个内页原型 + 裁剪线」。

手动删页经常留下大量空段落、多余页面，这份工具会把它们全部去掉，
输出一个正好 2 页的模板，供 export_docx.py 使用。

    python win_py\\scripts\\extract_template.py ^
        --src "output\\pdf\\final - 副本.docx" ^
        --out "templates\\peppa-zoo\\template_clean.docx"
"""

from __future__ import annotations

import argparse
import copy
import posixpath
import sys
import zipfile
from pathlib import Path

from lxml import etree

WIN_PY = Path(__file__).resolve().parents[1]
if str(WIN_PY) not in sys.path:
    sys.path.insert(0, str(WIN_PY))

from core.docx_template import (  # noqa: E402
    NS,
    TemplateError,
    is_blank_paragraph,
    load_template,
    localname,
)
from core.docx_writer import RELS_PART, _renumber_ids  # noqa: E402

R_NS = NS["r"]


def _used_rel_ids(document) -> set[str]:
    used: set[str] = set()
    for element in document.iter():
        if not isinstance(element.tag, str):
            continue
        for key, value in element.attrib.items():
            if etree.QName(key).namespace == R_NS:
                used.add(value)
    return used


def _strip_section(paragraph) -> None:
    """去掉段落自带的分节符，交给文末 sectPr 收尾。"""
    p_pr = paragraph.find("w:pPr", NS)
    if p_pr is None:
        return
    section = p_pr.find("w:sectPr", NS)
    if section is not None:
        p_pr.remove(section)


def _prune_package(
    source: Path, output: Path, document_xml: bytes, used_ids: set[str]
) -> None:
    """只保留被引用的图片，其余部件（字体、样式等）原样带走。"""
    with zipfile.ZipFile(source) as zin:
        rels = etree.fromstring(zin.read(RELS_PART))
        keep_targets: set[str] = set()
        for rel in list(rels):
            if rel.get("TargetMode") == "External":
                continue
            if (rel.get("Type") or "").endswith("/image"):
                if rel.get("Id") in used_ids:
                    target = rel.get("Target") or ""
                    keep_targets.add(posixpath.normpath(posixpath.join("word", target)))
                else:
                    rels.remove(rel)

        parts: list[tuple[str, bytes]] = []
        for info in zin.infolist():
            name = info.filename
            if name in ("word/document.xml", RELS_PART):
                continue
            if name.startswith("word/media/") and name not in keep_targets:
                continue
            parts.append((name, zin.read(name)))

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in parts:
            zout.writestr(name, data)
        zout.writestr("word/document.xml", document_xml)
        zout.writestr(
            RELS_PART,
            etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True),
        )


def extract_template(source: str | Path, output: str | Path) -> Path:
    source = Path(source)
    output = Path(output)

    template = load_template(source)
    doc = copy.deepcopy(template.document)
    body = doc.find("w:body", NS)
    for child in list(body):
        body.remove(child)

    # 封面页（含它自己的分节段）
    for element in template.cover_unit:
        body.append(copy.deepcopy(element))

    # 内页原型：只留内容段，分节交给文末 sectPr
    page_clone = copy.deepcopy(template.page_unit[0])
    _strip_section(page_clone)
    body.append(page_clone)

    body.append(copy.deepcopy(template.sect_pr))
    _renumber_ids(doc)

    xml = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
    _prune_package(template.path, output, xml, _used_rel_ids(doc))
    return output


def _describe(path: Path) -> str:
    template = load_template(path)
    paragraphs = [p for p in template.body if localname(p) == "p"]
    blanks = sum(1 for p in paragraphs if is_blank_paragraph(p))
    return (
        f"{path.name}: {len(paragraphs)} 段（空段 {blanks}），"
        f"封面图 {template.cover_slots} 张，内页图 {template.page_slots} 张，"
        f"{path.stat().st_size / 1024 / 1024:.1f} MB"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="把编辑过的 docx 洗成干净模板（封面 + 一个内页原型）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--src", required=True, type=Path, help="原始 docx")
    parser.add_argument("--out", required=True, type=Path, help="输出的干净模板")
    args = parser.parse_args(argv)

    if not args.src.is_file():
        print(f"[失败] 源文件不存在：{args.src}", file=sys.stderr)
        return 2

    try:
        print(f"[输入] {_describe(args.src)}")
        output = extract_template(args.src, args.out)
    except (TemplateError, ValueError, KeyError) as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 1

    print(f"[输出] {_describe(output)}")
    print(f"[完成] {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
