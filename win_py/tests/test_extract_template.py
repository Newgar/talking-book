"""模板清洗（extract_template）验收。"""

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

from core.docx_template import (  # noqa: E402
    NS,
    _template_notes,
    is_blank_paragraph,
    load_template,
    localname,
)
from core.docx_writer import Slot, render  # noqa: E402
from extract_template import extract_template  # noqa: E402
from validate_docx import validate  # noqa: E402

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo"
SOURCE = Path(os.environ.get("POINTREADING_TEMPLATE", TEMPLATES / "template.docx"))


def paragraph_texts(docx: Path) -> list[str]:
    with zipfile.ZipFile(docx) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    body = root.find("w:body", NS)
    texts = []
    for paragraph in body.findall("w:p", NS):
        parts = [
            "".join(t.text or "" for t in run.findall("w:t", NS))
            for box in paragraph.findall(".//wps:txbx/w:txbxContent", NS)
            for run in box.findall(".//w:r", NS)
        ]
        texts.append("".join(parts))
    return texts


@unittest.skipUnless(SOURCE.is_file(), f"缺少模板：{SOURCE}")
class ExtractTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.clean = extract_template(SOURCE, cls.dir / "template_clean.docx")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_structure_is_minimal(self) -> None:
        self.assertTrue(self.clean.is_file())
        self.assertEqual(validate(self.clean), [])

        template = load_template(self.clean)
        paragraphs = [p for p in template.body if localname(p) == "p"]

        # 封面 + 封面的分节段 + 内页原型
        self.assertEqual(len(paragraphs), 3)
        self.assertEqual(sum(1 for p in paragraphs if not is_blank_paragraph(p)), 2)
        self.assertEqual(template.cover_slots, 1)
        self.assertEqual(template.page_slots, 2)

        with zipfile.ZipFile(self.clean) as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/")]
        self.assertEqual(len(media), 3)  # 封面 1 + 内页 2

    def test_clean_template_renders_like_source(self) -> None:
        original = load_template(SOURCE)

        def slots(prefix: str, count: int) -> tuple[Slot, list[Slot]]:
            from PIL import Image

            cover = self.dir / f"{prefix}_cover.png"
            Image.new("RGB", (200, 200), "white").save(cover)
            pages = []
            for number in range(1, count + 1):
                path = self.dir / f"{prefix}_{number}.png"
                Image.new(
                    "RGB",
                    (200, 200),
                    (number * 30 % 256, number * 50 % 256, number * 70 % 256),
                ).save(path)
                pages.append(
                    Slot(image=path, en=f"Word{number}", cn=f"词{number}", label=f"第{number}页")
                )
            return Slot(image=cover, en="Title", cn="标题", label="封面"), pages

        cover_a, pages_a = slots("a", 4)
        cover_b, pages_b = slots("b", 4)  # 同样内容、不同文件，避免相互影响

        report_a = render(original, self.dir / "a.docx", cover_a, pages_a)
        report_b = render(load_template(self.clean), self.dir / "b.docx", cover_b, pages_b)

        self.assertEqual(report_a.sheets, report_b.sheets)
        self.assertEqual(report_a.slots, report_b.slots)
        self.assertEqual(
            [t for t in paragraph_texts(self.dir / "a.docx") if t],
            [t for t in paragraph_texts(self.dir / "b.docx") if t],
        )

    def test_notes_warn_about_leftovers(self) -> None:
        xml = (
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p/><w:p/><w:p/></w:body></w:document>"
        )
        root = etree.fromstring(xml.encode())
        paragraphs = list(root.find("w:body", NS))
        notes = _template_notes(paragraphs, prototype_count=3)

        self.assertEqual(len(notes), 2)
        self.assertIn("带图段落", notes[0])
        self.assertIn("空段落", notes[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
