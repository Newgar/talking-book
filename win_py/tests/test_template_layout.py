"""封面布局验收：模板封面图片为 1:1、标题框与内页几何与用户手工版一致。

用户手工调好的封面（导出文件 8e2a821f-…docx）几何：
  * 封面图片框 off (6616, 4285)、ext 6178 x 6178（1:1）
  * 封面标题框 off (6676, 1400)、ext 6146 x 2880（上移收紧空白，底边保持贴住图片）
内页与分组几何保持原样，这里一并锁死，避免模板被改坏。
"""

from __future__ import annotations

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

from core.docx_template import NS, has_text, load_template  # noqa: E402
from core.docx_writer import Slot, render  # noqa: E402

TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo"
TEMPLATES = [
    TEMPLATE_DIR / "template.docx",
    TEMPLATE_DIR / "template_clean.docx",
]

COVER_PIC_OFF = (6616, 4285)
COVER_PIC_EXT = (6178, 6178)
COVER_BOX_OFF = (6676, 1400)
COVER_BOX_EXT = (6146, 2880)
PAGE_PIC_EXT = (6427, 6427)
PAGE_BOX_RECTS = [(10424, 8171, 4073, 2816), (18581, 8171, 4073, 2816)]
PAGE_GROUP_RECT = (0, 0, 10695940, 7561580)
COVER_GROUP_RECT = (0, 0, 4425950, 6432550)


def xfrm_rect(xfrm) -> tuple[int, int, int, int]:
    """把 a:xfrm 读成 (x, y, cx, cy)。"""
    off = xfrm.find("a:off", NS)
    ext = xfrm.find("a:ext", NS)
    return (
        int(off.get("x")),
        int(off.get("y")),
        int(ext.get("cx")),
        int(ext.get("cy")),
    )


def text_shapes(paragraph) -> list:
    """段落里带文字的文本框形状（wps:wsp），按文档顺序。"""
    shapes = []
    for box in paragraph.findall(".//wps:txbx/w:txbxContent", NS):
        if not has_text(box):
            continue
        shape = box.getparent()
        while shape is not None and etree.QName(shape).localname not in ("sp", "wsp"):
            shape = shape.getparent()
        shapes.append(shape)
    return shapes


def shape_rect(shape) -> tuple[int, int, int, int]:
    return xfrm_rect(shape.find("wps:spPr/a:xfrm", NS))


def pic_rect(pic) -> tuple[int, int, int, int]:
    return xfrm_rect(pic.find("pic:spPr/a:xfrm", NS))


def first_cover_paragraph(docx: Path):
    """导出文件里第一个带图的段落 = 封面。"""
    with zipfile.ZipFile(docx) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    body = root.find("w:body", NS)
    for paragraph in body.findall("w:p", NS):
        if paragraph.find(".//pic:pic", NS) is not None:
            return paragraph
    raise AssertionError("导出文件里没有封面段落")


class CoverLayoutTest(unittest.TestCase):
    """两个模板的封面几何都必须与用户手工版一致。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.templates = {path.name: load_template(path) for path in TEMPLATES if path.is_file()}

    def test_both_templates_exist(self) -> None:
        for path in TEMPLATES:
            self.assertTrue(path.is_file(), f"缺少模板：{path}")

    def test_slot_counts(self) -> None:
        for name, template in self.templates.items():
            with self.subTest(template=name):
                self.assertEqual(template.cover_slots, 1)
                self.assertEqual(template.page_slots, 2)

    def test_cover_picture_is_square(self) -> None:
        for name, template in self.templates.items():
            with self.subTest(template=name):
                pics = template.cover_unit[0].findall(".//pic:pic", NS)
                self.assertEqual(len(pics), 1)

                x, y, cx, cy = pic_rect(pics[0])
                self.assertEqual(cx, cy, "封面图片框必须是 1:1")
                self.assertEqual((cx, cy), COVER_PIC_EXT)
                self.assertEqual((x, y), COVER_PIC_OFF)

    def test_cover_title_box(self) -> None:
        for name, template in self.templates.items():
            with self.subTest(template=name):
                shapes = text_shapes(template.cover_unit[0])
                self.assertTrue(shapes, "封面里没有带文字的文本框")

                x, y, cx, cy = shape_rect(shapes[0])
                self.assertEqual((x, y), COVER_BOX_OFF)
                self.assertEqual((cx, cy), COVER_BOX_EXT)

                grp = template.cover_unit[0].find(".//wpg:grpSpPr/a:xfrm", NS)
                self.assertIsNotNone(grp)
                self.assertEqual(xfrm_rect(grp), COVER_GROUP_RECT)

    def test_inner_page_geometry_untouched(self) -> None:
        for name, template in self.templates.items():
            with self.subTest(template=name):
                page = template.page_unit[0]

                pics = page.findall(".//pic:pic", NS)
                self.assertEqual(len(pics), 2)
                for pic in pics:
                    self.assertEqual(pic_rect(pic)[2:], PAGE_PIC_EXT)

                shapes = text_shapes(page)
                self.assertEqual(len(shapes), 2)
                self.assertEqual([shape_rect(s) for s in shapes], PAGE_BOX_RECTS)

                # 分组坐标系两版一致，不能被顺手改掉
                grp = page.find(".//wpg:grpSpPr/a:xfrm", NS)
                self.assertIsNotNone(grp)
                self.assertEqual(xfrm_rect(grp), PAGE_GROUP_RECT)


class ExportedCoverTest(unittest.TestCase):
    """用模板导出一次，成品封面图片框仍是 1:1。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _png(self, name: str, color) -> Path:
        from PIL import Image

        path = self.dir / f"{name}.png"
        Image.new("RGB", (240, 240), color).save(path, "PNG")
        return path

    def _render(self, template_path: Path) -> Path:
        template = load_template(template_path)
        cover = Slot(
            image=self._png(f"{template_path.stem}_cover", "white"),
            en="Zoo Adventure",
            cn="动物园",
            label="封面",
        )
        pages = [
            Slot(
                image=self._png(f"{template_path.stem}_page{index}", "gray"),
                en=f"Word{index}",
                cn=f"词{index}",
                label=f"第{index}页",
            )
            for index in (1, 2)
        ]
        out = self.dir / f"{template_path.stem}_export.docx"
        render(template, out, cover, pages)
        return out

    def test_exported_cover_keeps_square_picture(self) -> None:
        for path in TEMPLATES:
            with self.subTest(template=path.name):
                out = self._render(path)
                paragraph = first_cover_paragraph(out)

                pic = paragraph.find(".//pic:pic", NS)
                self.assertIsNotNone(pic)
                ext = pic.find("pic:spPr/a:xfrm/a:ext", NS)
                self.assertEqual(int(ext.get("cx")), int(ext.get("cy")))
                self.assertEqual((int(ext.get("cx")), int(ext.get("cy"))), COVER_PIC_EXT)

                shapes = text_shapes(paragraph)
                self.assertTrue(shapes)
                x, y, cx, cy = shape_rect(shapes[0])
                self.assertEqual((x, y), COVER_BOX_OFF)
                self.assertEqual((cx, cy), COVER_BOX_EXT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
