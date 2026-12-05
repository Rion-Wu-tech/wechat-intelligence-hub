from __future__ import annotations

import argparse
from datetime import datetime
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import intelligence_views
import media_ingest
import wechat_intelligence_hub as hub


MINIMAL_PNG_HEADER = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _write_synthetic_docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def _write_synthetic_xlsx(path: Path) -> None:
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>项目</t></si><si><t>报价</t></si><si><t>AI企业培训</t></si>"
        "</sst>"
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>28000</v></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def _write_synthetic_pptx(path: Path, slide_text: str) -> None:
    slide = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{slide_text}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld>"
        "</p:sld>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide)


class MediaIngestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_office_plaintext_image_ocr_caching_and_dat_skip(self) -> None:
        docx_path = self.root / "contract.docx"
        xlsx_path = self.root / "quote.xlsx"
        pptx_path = self.root / "brief.pptx"
        png_path = self.root / "screenshot.png"
        fake_png_path = self.root / "not_really.png"
        dat_path = self.root / "encrypted_img.dat"

        _write_synthetic_docx(docx_path, ["甲方：示例品牌", "合作排期：2026年12月"])
        _write_synthetic_xlsx(xlsx_path)
        _write_synthetic_pptx(pptx_path, "年度内容合作方案 Brief")
        png_path.write_bytes(MINIMAL_PNG_HEADER)
        fake_png_path.write_bytes(b"\x07\x08V2\x08\x07fake-encrypted-payload")
        dat_path.write_bytes(b"\x07\x08V2\x08\x07encrypted")

        ocr_calls: list[Path] = []

        def fake_ocr(path: Path) -> tuple[str, str, str]:
            ocr_calls.append(path)
            return ("stub_ocr", "ok", "报价截图：单条视频 15000 元，需 12 月 10 日前确认")

        db_path = self.root / "radar.db"
        conn = hub.connect_radar_db(str(db_path))
        hub.init_radar_db(conn)
        try:
            meta = {"chat": "示例品牌方", "sender": "客户A", "time": "2026-12-05 15:00:00"}
            items = [
                (docx_path, meta),
                (xlsx_path, meta),
                (pptx_path, meta),
                (png_path, meta),
                (fake_png_path, meta),
                (dat_path, meta),
            ]
            summary1 = media_ingest.ingest_media_files(
                conn,
                items,
                enable_ocr=True,
                ocr_runner=fake_ocr,
                ocr_extractor_hint="stub_ocr",
            )
            self.assertEqual(summary1.skipped_dat, 1)
            self.assertEqual(summary1.extracted_ok, 4)
            self.assertEqual(summary1.skipped_unsupported, 1)  # fake_png_path rejected by magic check
            self.assertEqual(summary1.cache_hits, 0)
            self.assertEqual(len(ocr_calls), 1)

            by_name = {item.file_name: item for item in summary1.items}
            self.assertIn("合作排期：2026年12月", by_name["contract.docx"].extracted_text)
            self.assertIn("AI企业培训 | 28000", by_name["quote.xlsx"].extracted_text)
            self.assertIn("年度内容合作方案 Brief", by_name["brief.pptx"].extracted_text)
            self.assertEqual(by_name["screenshot.png"].evidence_label, "图片OCR｜待核实")
            self.assertEqual(by_name["not_really.png"].status, "skipped_non_standard_image")

            # Re-ingest same files: all 4 valid files should hit SQLite cache; OCR must NOT re-run
            summary2 = media_ingest.ingest_media_files(
                conn,
                items,
                enable_ocr=True,
                ocr_runner=fake_ocr,
                ocr_extractor_hint="stub_ocr",
            )
            self.assertEqual(summary2.cache_hits, 4)
            self.assertEqual(len(ocr_calls), 1)

            counts = media_ingest.media_extraction_counts(conn)
            self.assertEqual(counts["image_ocr"], 1)
            self.assertEqual(counts["document"], 3)
        finally:
            conn.close()

    def test_unverified_ocr_evidence_never_auto_promotes_opportunities(self) -> None:
        ocr_msg = hub.Message(
            chat="未核实客户",
            sender="附件提取",
            time="2026-12-05 16:00:00",
            content="[图片OCR｜待核实] quote.png: 合作报价 30000 元，请开发票并安排打款签约",
            source_file="media-ingest:stub_ocr:quote.png",
        )
        doc_msg = hub.Message(
            chat="未核实客户",
            sender="附件提取",
            time="2026-12-05 16:01:00",
            content="[附件提取｜待核实] contract.docx: 确认商单 20000 元，等待结算",
            source_file="media-ingest:office_docx:contract.docx",
        )
        self.assertTrue(media_ingest.is_unverified_media_evidence(ocr_msg.content))
        self.assertTrue(media_ingest.is_unverified_media_evidence(doc_msg.content))
        candidates = hub.build_opportunity_candidates([ocr_msg, doc_msg], set())
        self.assertEqual(candidates, [])

    def test_media_ingest_cli_and_db_status_output(self) -> None:
        inbox = self.root / "inbox"
        inbox.mkdir()
        (inbox / "notes.md").write_text("商单排期确认：12 月中旬交付初稿。", encoding="utf-8")
        (inbox / "skip.dat").write_bytes(b"encrypted")

        db_path = self.root / "radar.db"
        out_dir = self.root / "report"
        args = argparse.Namespace(
            inputs=[str(inbox)],
            chat="合作方Z",
            sender="联系人Z",
            time="2026-12-05 12:00:00",
            no_ocr=True,
            index_messages=True,
            db=str(db_path),
            out=str(out_dir),
        )
        stdout = io.StringIO()
        with mock.patch("sys.stdout", stdout):
            hub.media_ingest_command(args)

        self.assertIn("成功 1 个", stdout.getvalue())
        self.assertIn("跳过 .dat 1", stdout.getvalue())
        self.assertTrue((out_dir / "media_extractions.md").is_file())
        payload = json.loads((out_dir / "media_extractions.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["extracted_ok"], 1)
        self.assertEqual(payload["skipped_dat"], 1)

        # Verify db-status shows media cache count and opportunities table stays 0
        status_out = io.StringIO()
        with mock.patch("sys.stdout", status_out):
            hub.db_status(argparse.Namespace(db=str(db_path)))
        self.assertIn("附件/图片离线提取缓存：1 条（图片 OCR 0 条；文档解析 1 条）", status_out.getvalue())
        self.assertIn("商机：0 个", status_out.getvalue())

        conn = hub.connect_readonly_radar_db(str(db_path))
        try:
            brief_md, meta = intelligence_views.brief_report(
                conn, hours=24, now=datetime(2026, 12, 5, 18, 0, 0), self_names=["我"]
            )
            self.assertEqual(meta["media_extractions"], 1)
            self.assertIn("[附件提取｜待核实] notes.md", brief_md)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
