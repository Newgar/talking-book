"""M0 验收：用真实模板跑一遍渲染，检查结构、页数、文字与图片。

模板路径可用环境变量 POINTREADING_TEMPLATE 覆盖；不存在则跳过。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

WIN_PY = Path(__file__).resolve().parents[1]
for extra in (WIN_PY, WIN_PY / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from core.docx_template import load_template  # noqa: E402
from core.docx_writer import Slot, render  # noqa: E402
from validate_docx import validate  # noqa: E402

DEFAULT_TEMPLATE = (
    Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo" / "template.docx"
)
TEMPLATE = Path(os.environ.get("POINTREADING_TEMPLATE", DEFAULT_TEMPLATE))

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
}


def make_png(path: Path, color) -> None:
    from PIL import Image

    Image.new("RGB", (240, 240), color).save(path, "PNG")


def paragraph_texts(docx: Path) -> list[str]:
    with zipfile.ZipFile(docx) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    body = root.find("w:body", NS)
    result = []
    for paragraph in body.findall("w:p", NS):
        parts = []
        for box in paragraph.findall(".//wps:txbx/w:txbxContent", NS):
            for run in box.findall(".//w:r", NS):
                parts.append("".join(t.text or "" for t in run.findall("w:t", NS)))
        result.append("".join(parts))
    return result


def body_paragraphs(docx: Path) -> list:
    with zipfile.ZipFile(docx) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    return root.find("w:body", NS).findall("w:p", NS)


def cover_paragraph(docx: Path):
    """第一张带图的段落就是封面。"""
    for paragraph in body_paragraphs(docx):
        if paragraph.find(".//pic:pic", NS) is not None:
            return paragraph
    raise AssertionError("导出文件里没有封面段落")


def is_latin(text: str) -> bool:
    return any(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in text)


@unittest.skipUnless(TEMPLATE.is_file(), f"缺少模板：{TEMPLATE}")
class ExportDocxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.template = load_template(TEMPLATE)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _book(self, page_count: int) -> tuple[Slot, list[Slot]]:
        cover_img = self.dir / "cover.png"
        make_png(cover_img, "white")
        cover = Slot(image=cover_img, en="Zoo Adventure", cn="动物园", label="封面")

        pages = []
        for number in range(1, page_count + 1):
            image = self.dir / f"{number}.png"
            make_png(image, (number * 20 % 256, number * 40 % 256, number * 60 % 256))
            pages.append(
                Slot(
                    image=image,
                    en=["Elephant", "Monkey", "Polar Bear", "Flamingo"][number % 4],
                    cn=["大象", "猴子", "北极熊", "火烈鸟"][number % 4],
                    label=f"第{number}页",
                )
            )
        return cover, pages

    def test_even_pages(self) -> None:
        cover, pages = self._book(20)
        out = self.dir / "even.docx"
        report = render(self.template, out, cover, pages)

        self.assertEqual(report.sheets, 1 + 10)
        self.assertEqual(report.slots, 21)
        self.assertEqual(validate(out), [])

        texts = paragraph_texts(out)
        joined = [text for text in texts if text]
        self.assertEqual(joined[0], "动物园Zoo Adventure")
        self.assertEqual(joined[1], "Monkey猴子Polar Bear北极熊")

        with zipfile.ZipFile(out) as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/")]
        self.assertEqual(len(media), 21)

    def test_odd_pages_leave_blank_slot(self) -> None:
        cover, pages = self._book(3)
        out = self.dir / "odd.docx"
        report = render(self.template, out, cover, pages)

        self.assertEqual(report.sheets, 1 + 2)
        self.assertEqual(report.slots, 4)
        self.assertEqual(validate(out), [])

        texts = paragraph_texts(out)
        joined = [text for text in texts if text]
        self.assertEqual(len(joined), 3)  # 封面 + 两张纸
        self.assertEqual(joined[0], "动物园Zoo Adventure")
        # 最后一张纸只有一个槽位有文字，另一个被清空
        self.assertIn("Flamingo火烈鸟", joined)
        self.assertEqual(joined[-1], "Flamingo火烈鸟")

    def test_text_is_split_across_runs(self) -> None:
        cover, pages = self._book(2)
        out = self.dir / "runs.docx"
        render(self.template, out, cover, pages)
        # 长单词不应被截断
        self.assertIn("Polar Bear", "".join(paragraph_texts(out)))

    # ---------------------------------------------------------------- 封面自适应

    def _render_cover(self, name: str, en: str, cn: str) -> Path:
        cover_img = self.dir / f"{name}.png"
        make_png(cover_img, "white")
        page_img = self.dir / f"{name}_page.png"
        make_png(page_img, "gray")
        out = self.dir / f"{name}.docx"
        render(
            self.template,
            out,
            Slot(image=cover_img, en=en, cn=cn, label="封面"),
            [Slot(image=page_img, en="Elephant", cn="大象", label="第1页")],
        )
        return out

    @staticmethod
    def _cover_runs(docx: Path) -> tuple[list[str], list[int]]:
        """封面文本框里非空 run 的文字与字号（半点）。"""
        texts: list[str] = []
        sizes: list[int] = []
        for run in cover_paragraph(docx).findall(".//wps:txbx/w:txbxContent//w:r", NS):
            text = "".join(node.text or "" for node in run.findall("w:t", NS))
            if not text.strip():
                continue
            texts.append(text)
            sz = run.find("w:rPr/w:sz", NS)
            if sz is not None:
                sizes.append(int(sz.get(f"{{{NS['w']}}}val")))
        return texts, sizes

    @staticmethod
    def _cover_title_paragraphs(docx: Path) -> list[str]:
        """封面标题文本框（带文字的框）里每个段落的文字。"""
        result: list[str] = []
        for box in cover_paragraph(docx).findall(".//wps:txbx/w:txbxContent", NS):
            texts = [
                "".join(node.text or "" for node in paragraph.findall(".//w:t", NS))
                for paragraph in box.findall("w:p", NS)
            ]
            if any(text.strip() for text in texts):
                result.extend(texts)
        return result

    @staticmethod
    def _cover_body_prs(docx: Path) -> list:
        """封面里带文字的文本框的 bodyPr（换行/自适应设置在这里）。"""
        result = []
        for box in cover_paragraph(docx).findall(".//wps:txbx/w:txbxContent", NS):
            text = "".join(node.text or "" for node in box.findall(".//w:t", NS))
            if not text.strip():
                continue
            body_pr = box.getparent().getparent().find("wps:bodyPr", NS)
            if body_pr is not None:
                result.append(body_pr)
        return result

    def test_long_cover_title_stays_single_line_at_20pt(self) -> None:
        out = self._render_cover(
            "long_cover", "NiuNiu Visits the Car Museum", "妞妞逛汽车博物馆"
        )
        texts, sizes = self._cover_runs(out)
        joined = "".join(texts)
        # 标题文字必须完整保留，不截断、不加省略号
        latin = "".join(t for t in texts if is_latin(t)).strip()
        self.assertEqual(latin, "NiuNiu Visits the Car Museum")
        self.assertNotIn("…", joined)
        self.assertIn("妞妞逛汽车博物馆", joined)

        # 封面文字框不换行、不自适应长高
        body_prs = self._cover_body_prs(out)
        self.assertTrue(body_prs)
        for body_pr in body_prs:
            self.assertEqual(body_pr.get("wrap"), "none")
            self.assertIsNotNone(body_pr.find(f"{{{NS['a']}}}noAutofit"))
            self.assertIsNone(body_pr.find(f"{{{NS['a']}}}normAutofit"))
            self.assertIsNone(body_pr.find(f"{{{NS['a']}}}spAutoFit"))

        # 单行缩字的下限是 20pt（40 半点）
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 40)

    def test_cover_title_box_has_no_blank_paragraphs(self) -> None:
        out = self._render_cover("cover_no_blank", "Zoo Adventure", "动物园")
        paragraphs = self._cover_title_paragraphs(out)
        self.assertTrue(paragraphs, "封面标题文本框里没有段落")
        # 模板里的空段落必须删掉，只留下实际标题文字
        for text in paragraphs:
            self.assertTrue(text.strip(), f"封面标题文本框里有空段落：{paragraphs!r}")
        self.assertIn("动物园", "".join(paragraphs))
        self.assertEqual(validate(out), [])

    def test_cover_image_is_not_cropped(self) -> None:
        cover, pages = self._book(2)
        out = self.dir / "nocrop.docx"
        render(self.template, out, cover, pages)

        pic = cover_paragraph(out).find(".//pic:pic", NS)
        blip_fill = pic.find("pic:blipFill", NS)
        self.assertIsNotNone(blip_fill)
        # 模板封面的 a:srcRect 不能保留，否则换图后被裁掉一圈
        self.assertIsNone(blip_fill.find("a:srcRect", NS))

        # 图片框宽高保持模板原值
        template_ext = self.template.cover_unit[0].find(
            ".//pic:pic/pic:spPr/a:xfrm/a:ext", NS
        )
        ext = pic.find("pic:spPr/a:xfrm/a:ext", NS)
        self.assertIsNotNone(ext)
        self.assertEqual(ext.get("cx"), template_ext.get("cx"))
        self.assertEqual(ext.get("cy"), template_ext.get("cy"))

        # 内页也不留裁剪
        for paragraph in body_paragraphs(out):
            for fill in paragraph.findall(".//pic:blipFill", NS):
                self.assertIsNone(fill.find("a:srcRect", NS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
