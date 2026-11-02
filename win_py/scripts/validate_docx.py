#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docx 结构自检：关系完整性、ID 唯一性、XML 合法性、内容类型齐全。

    python win_py\\scripts\\validate_docx.py output\\final_m0.docx
"""

from __future__ import annotations

import argparse
import posixpath
import sys
import zipfile
from collections import Counter
from pathlib import Path

from lxml import etree

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
WPS_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
WPG_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"

DOC = "word/document.xml"
RELS = "word/_rels/document.xml.rels"


def validate(path: Path) -> list[str]:
    problems: list[str] = []

    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        bad = zf.testzip()
        if bad:
            problems.append(f"压缩包损坏：{bad}")
        if DOC not in names:
            problems.append("缺少 word/document.xml")
            return problems

        # 1) 所有 XML 部件可解析
        for name in sorted(names):
            if not (name.endswith(".xml") or name.endswith(".rels")):
                continue
            try:
                etree.fromstring(zf.read(name))
            except etree.XMLSyntaxError as exc:
                problems.append(f"{name} 不是合法 XML：{exc}")

        doc = etree.fromstring(zf.read(DOC))
        rels = etree.fromstring(zf.read(RELS))
        rel_ids = {rel.get("Id") for rel in rels}

        # 2) 文档里引用的关系都存在
        used = {
            value
            for element in doc.iter()
            for key, value in element.attrib.items()
            if etree.QName(key).namespace == R_NS
        }
        missing = sorted(used - rel_ids)
        if missing:
            problems.append(f"引用了不存在的关系 ID：{missing}")

        # 3) 关系指向的部件都存在
        for rel in rels:
            target = rel.get("Target") or ""
            if rel.get("TargetMode") == "External" or target.startswith("http"):
                continue
            resolved = posixpath.normpath(posixpath.join("word", target))
            if resolved not in names:
                problems.append(f"关系 {rel.get('Id')} 指向的部件不存在：{resolved}")

        # 4) 图形 ID 唯一
        id_ns = {WP_NS, WPS_NS, PIC_NS, WPG_NS}
        ids = Counter()
        for element in doc.iter():
            if not isinstance(element.tag, str):
                continue
            for key, value in element.attrib.items():
                qname = etree.QName(key)
                if qname.localname == "id" and qname.namespace in id_ns:
                    ids[value] += 1
        duplicated = [value for value, count in ids.items() if count > 1]
        if duplicated:
            problems.append(f"图形 ID 重复：{duplicated[:5]}")

        # 5) 内容类型覆盖所有扩展名
        ct = etree.fromstring(zf.read("[Content_Types].xml"))
        defaults = {
            (node.get("Extension") or "").lower()
            for node in ct.findall(f"{{{CT_NS}}}Default")
        }
        overrides = {node.get("PartName") for node in ct.findall(f"{{{CT_NS}}}Override")}
        for name in names:
            if name.endswith("/"):
                continue
            ext = name.rsplit(".", 1)[-1].lower()
            if f"/{name}" not in overrides and ext not in defaults:
                problems.append(f"内容类型缺失：{name}")

        # 6) body 结尾必须有 sectPr
        body = doc.find(f"{{{W_NS}}}body")
        if body is None or body[-1].tag != f"{{{W_NS}}}sectPr":
            problems.append("w:body 结尾缺少 w:sectPr")

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="docx 结构自检")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()

    if not args.path.is_file():
        print(f"[失败] 文件不存在：{args.path}")
        return 2

    problems = validate(args.path)
    if problems:
        for problem in problems:
            print(f"[问题] {problem}")
        return 1
    print(f"[通过] {args.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
