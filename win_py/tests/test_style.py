"""模板样式（边框 / 字体）验收。"""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path

from lxml import etree

WIN_PY = Path(__file__).resolve().parents[1]
for extra in (WIN_PY, WIN_PY / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from core.docx_template import NS, load_template  # noqa: E402
from core.docx_writer import Slot, render  # noqa: E402
from core.style import (  # noqa: E402
    BorderStyle,
    FontStyle,
    StyleError,
    TemplateStyle,
    apply_style,
    load_style,
    style_from_dict,
)
from validate_docx import validate  # noqa: E402

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo"
TEMPLATE = TEMPLATES / "template_clean.docx"
STYLE = TEMPLATES / "style.json"


def run_text(run) -> str:
    return "".join(node.text or "" for node in run.findall("w:t", NS))


def border_shapes(paragraph) -> list:
    found = []
    for shape in paragraph.findall(".//wps:wsp", NS):
        textbox = shape.find("wps:txbx", NS)
        if textbox is not None and "".join(textbox.itertext()).strip():
            continue
        geometry = shape.find("wps:spPr/a:prstGeom", NS)
        if geometry is None or geometry.get("prst") != "rect":
            continue
        if shape.find("wps:spPr/a:noFill", NS) is None:
            continue
        if shape.find("wps:spPr/a:ln", NS) is None:
            continue
        found.append(shape)
    return found


@unittest.skipUnless(TEMPLATE.is_file(), f"缺少模板：{TEMPLATE}")
class StyleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = load_template(TEMPLATE)

    def page_unit(self):
        return copy.deepcopy(self.template.page_unit[0])

    def test_border_override(self) -> None:
        paragraph = self.page_unit()
        apply_style(
            paragraph,
            TemplateStyle(border=BorderStyle(color="#C00000", dash="dash", width_pt=3)),
            "page",
        )

        shapes = border_shapes(paragraph)
        self.assertGreaterEqual(len(shapes), 2)  # 一张纸两页，各一条边框
        for shape in shapes:
            line = shape.find("wps:spPr/a:ln", NS)
            self.assertEqual(line.get("w"), "38100")  # 3pt
            dash = line.find("a:prstDash", NS)
            self.assertEqual(dash.get("val"), "dash")
            color = line.find("a:solidFill/a:srgbClr", NS)
            self.assertEqual(color.get("val"), "C00000")

    def test_font_override(self) -> None:
        paragraph = self.page_unit()
        apply_style(
            paragraph,
            TemplateStyle(
                page_en=FontStyle(family="Arial", size_pt=30),
                page_cn=FontStyle(family="微软雅黑", size_pt=20),
            ),
            "page",
        )

        latin = [r for r in paragraph.findall(".//w:r", NS) if run_text(r) == "Elephant"]
        chinese = [r for r in paragraph.findall(".//w:r", NS) if run_text(r) == "大象"]
        self.assertTrue(latin and chinese)

        latin_font = latin[0].find("w:rPr/w:rFonts", NS)
        self.assertEqual(latin_font.get(f"{{{NS['w']}}}ascii"), "Arial")
        self.assertEqual(latin[0].find("w:rPr/w:sz", NS).get(f"{{{NS['w']}}}val"), "60")

        chinese_font = chinese[0].find("w:rPr/w:rFonts", NS)
        self.assertEqual(chinese_font.get(f"{{{NS['w']}}}eastAsia"), "微软雅黑")
        self.assertEqual(chinese[0].find("w:rPr/w:sz", NS).get(f"{{{NS['w']}}}val"), "40")

    def test_letter_spacing(self) -> None:
        paragraph = self.page_unit()
        apply_style(
            paragraph,
            TemplateStyle(page_en=FontStyle(letter_spacing_pt=3), page_cn=FontStyle(letter_spacing_pt=-1)),
            "page",
        )
        latin = [r for r in paragraph.findall(".//w:r", NS) if run_text(r) == "Elephant"][0]
        chinese = [r for r in paragraph.findall(".//w:r", NS) if run_text(r) == "大象"][0]

        self.assertEqual(latin.find("w:rPr/w:spacing", NS).get(f"{{{NS['w']}}}val"), "60")
        self.assertEqual(chinese.find("w:rPr/w:spacing", NS).get(f"{{{NS['w']}}}val"), "-20")

    def test_line_spacing(self) -> None:
        paragraph = self.page_unit()
        apply_style(paragraph, TemplateStyle(page_cn=FontStyle(line_spacing=1.5)), "page")

        box_paragraphs = paragraph.findall(".//wps:txbx/w:txbxContent/w:p", NS)
        chinese_paragraph = [
            p
            for p in box_paragraphs
            if "大象" in "".join(node.text or "" for node in p.findall(".//w:t", NS))
        ]
        self.assertTrue(chinese_paragraph)
        spacing = chinese_paragraph[0].find("w:pPr/w:spacing", NS)
        self.assertEqual(spacing.get(f"{{{NS['w']}}}line"), "360")
        self.assertEqual(spacing.get(f"{{{NS['w']}}}lineRule"), "auto")

    def test_invalid_line_spacing(self) -> None:
        with self.assertRaises(StyleError):
            style_from_dict({"page": {"cn": {"line_spacing": 0}}})

    def test_same_style_is_noop(self) -> None:
        if not STYLE.is_file():
            self.skipTest(f"缺少样式文件：{STYLE}")
        paragraph = self.page_unit()
        before = etree.tostring(paragraph)
        apply_style(paragraph, load_style(STYLE), "page")
        self.assertEqual(before, etree.tostring(paragraph))

    def test_empty_style_is_noop(self) -> None:
        paragraph = self.page_unit()
        before = etree.tostring(paragraph)
        apply_style(paragraph, load_style(STYLE).__class__(), "page")
        self.assertEqual(before, etree.tostring(paragraph))

    def test_invalid_dash(self) -> None:
        with self.assertRaises(StyleError):
            style_from_dict({"border": {"dash": "wavy"}})

    def test_invalid_color(self) -> None:
        with self.assertRaises(StyleError):
            style_from_dict({"border": {"color": "red"}})

    def test_render_with_style(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            from PIL import Image

            cover = directory / "cover.png"
            page = directory / "page.png"
            Image.new("RGB", (200, 200), "white").save(cover)
            Image.new("RGB", (200, 200), "gray").save(page)

            style = style_from_dict(
                {
                    "border": {"color": "#00AA00", "dash": "dot", "width_pt": 2},
                    "page": {"en": {"family": "Arial", "size_pt": 28}},
                }
            )
            output = directory / "out.docx"
            report = render(
                self.template,
                output,
                Slot(image=cover, en="Title", cn="标题"),
                [Slot(image=page, en="Elephant", cn="大象")],
                style=style,
            )
            self.assertEqual(report.sheets, 2)
            self.assertEqual(validate(output), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
