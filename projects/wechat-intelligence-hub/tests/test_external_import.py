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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import external_import
import intelligence_views
import wechat_intelligence_hub as hub


class ExternalImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_weflow_chatlog_moect_csv_and_media_security(self) -> None:
        export_dir = self.root / "exports"
        media_dir = self.root / "media"
        export_dir.mkdir()
        media_dir.mkdir()

        quote_txt = media_dir / "quote.txt"
        quote_txt.write_text("品牌方A Q4 合作报价 25000 元", encoding="utf-8")
        secret_outside = self.root / "outside.txt"
        secret_outside.write_text("DO_NOT_READ_OUTSIDE", encoding="utf-8")

        # 1. WeFlow-style single conversation JSON envelope
        (export_dir / "weflow_conv.json").write_text(
            json.dumps(
                {
                    "session": {"name": "品牌方A", "id": "acct-brand-a"},
                    "messages": [
                        {
                            "senderName": "Alice",
                            "createTime": "2026-12-05 10:00:00",
                            "content": "发你一下 Q4 报价单，请确认排期",
                            "isSelf": False,
                            "mediaPath": "quote.txt",
                        },
                        {
                            "senderName": "本人",
                            "createTime": "2026-12-05 10:05:00",
                            "content": "收到，我明天整理回你",
                            "isSelf": True,
                            "mediaPath": "../outside.txt",
                        },
                        {
                            "senderName": "Alice",
                            "createTime": "2026-12-05 10:06:00",
                            "content": "补充一张加密缓存路径测试",
                            "isSelf": False,
                            "mediaPath": "legacy_cache.dat",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 2. chatlog-style flat JSON array with nested contents & ISO-8601 time
        (export_dir / "chatlog_msgs.json").write_text(
            json.dumps(
                [
                    {
                        "seq": 101,
                        "time": "2026-12-05T11:30:00+08:00",
                        "talker": "acct-brand-b",
                        "talkerName": "品牌方B",
                        "sender": "sender-bob",
                        "senderName": "Bob",
                        "isChatRoom": False,
                        "isSelf": False,
                        "content": "合作 Brief 链接",
                        "contents": {
                            "title": "Q4 Brief",
                            "url": "https://example.org/q4-brief",
                        },
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 3. Moect-style JSONL with one malformed line and millisecond epoch
        (export_dir / "moect_stream.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "conversation_id": "acct-partner-c",
                            "chat_name": "培训客户C",
                            "sender_name": "Carol",
                            "timestamp": 1764907200000,
                            "content": "想约一场企业 AI 培训",
                        },
                        ensure_ascii=False,
                    ),
                    "{not valid json line",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # 4. CSV export with UTF-8 BOM
        (export_dir / "simple_export.csv").write_text(
            "\ufeffchat,sender,time,content,isSelf\n"
            "顾问客户D,Dave,2026/12/05 14:00,请问咨询费用怎么算,0\n"
            "顾问客户D,本人,2026/12/05 14:10,晚点发报价表给你,1\n",
            encoding="utf-8",
        )

        result = external_import.load_external_export([export_dir], media_root=media_dir)
        self.assertEqual(result.files_read, 4)
        self.assertEqual(len(result.records), 7)
        self.assertEqual(result.malformed_lines, 1)
        self.assertEqual(result.media_paths_resolved, 1)
        self.assertEqual(result.media_paths_rejected, 1)
        self.assertEqual(result.skipped_dat_attachments, 1)

        by_chat = {}
        for rec in result.records:
            by_chat.setdefault(rec.chat, []).append(rec)

        self.assertEqual(by_chat["品牌方A"][0].source_file, "external-export:chat:acct-brand-a")
        self.assertEqual(by_chat["品牌方A"][0].media_paths, [quote_txt.resolve()])
        self.assertEqual(by_chat["品牌方A"][1].sender, "我")
        self.assertEqual(by_chat["品牌方A"][1].media_paths, [])
        self.assertIn("https://example.org/q4-brief", by_chat["品牌方B"][0].content)
        self.assertEqual(by_chat["顾问客户D"][1].sender, "我")
        self.assertEqual(by_chat["顾问客户D"][0].time, "2026-12-05 14:00:00")

    def test_import_export_cli_end_to_end_with_media_extract_and_views(self) -> None:
        export_file = self.root / "weflow.json"
        media_dir = self.root / "media"
        media_dir.mkdir()
        brief_md = media_dir / "q4_brief.md"
        brief_md.write_text("# Q4 推广 Brief\n交付内容：视频评测 1 条，预算待核实 18000 元。", encoding="utf-8")

        export_file.write_text(
            json.dumps(
                {
                    "session": {"name": "测试品牌方", "id": "acct-demo-1"},
                    "messages": [
                        {
                            "senderName": "市场负责人",
                            "createTime": "2026-12-05 09:30:00",
                            "content": "发你 Q4 合作 Brief，看看档期是否合适",
                            "isSelf": False,
                            "mediaPath": "q4_brief.md",
                        },
                        {
                            "senderName": "我自己",
                            "createTime": "2026-12-05 09:45:00",
                            "content": "好，我今天下午给你初版报价",
                            "isSelf": True,
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        db_path = self.root / "radar.db"
        out_dir = self.root / "out"
        args = argparse.Namespace(
            inputs=[str(export_file)],
            format="auto",
            media_root=str(media_dir),
            extract_media=True,
            no_ocr=True,
            self_name="我",
            watchlist=None,
            source_list=None,
            exclude_list=None,
            since=None,
            until=None,
            out=str(out_dir),
            db=str(db_path),
        )
        stdout = io.StringIO()
        with mock.patch("sys.stdout", stdout):
            hub.import_export_command(args)

        output_text = stdout.getvalue()
        self.assertIn("导入消息：2 条（新写入 2 条", output_text)
        self.assertIn("明文媒体/图片离线提取：1/1 成功", output_text)
        self.assertTrue((out_dir / "daily_digest.md").is_file())
        self.assertTrue((out_dir / "signals.json").is_file())

        conn = hub.connect_readonly_radar_db(str(db_path))
        try:
            person_md, person_meta = intelligence_views.person_report(
                conn, "测试品牌方", self_names=["我"]
            )
            self.assertEqual(person_meta["messages"], 2)
            self.assertEqual(person_meta["media_extractions"], 1)
            self.assertIn("## 附件与图片离线提取（待核实）", person_md)
            self.assertIn("[附件提取｜待核实] q4_brief.md", person_md)

            brief_md_out, brief_meta = intelligence_views.brief_report(
                conn, hours=24, now=datetime(2026, 12, 5, 18, 0, 0), self_names=["我"]
            )
            self.assertEqual(brief_meta["media_extractions"], 1)
            self.assertIn("q4_brief.md", brief_md_out)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
