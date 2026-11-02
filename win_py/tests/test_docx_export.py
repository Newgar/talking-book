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


if __name__ == "__main__":
    unittest.main(verbosity=2)
