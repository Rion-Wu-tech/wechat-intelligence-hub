"""Windows CI checks use synthetic data only, never a WeChat installation."""

import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rion_wechat_reader as reader
import rion_wechat_access as access


def _create_plaintext_fixture_dbs(target_dir: Path) -> tuple[Path, Path, Path]:
    """Create minimal realistic WeChat 4.x plaintext fixtures and close all handles (Windows-safe)."""
    session_db = target_dir / "session.db"
    contact_db = target_dir / "contact.db"
    message_db = target_dir / "message_0.db"

    conn = sqlite3.connect(str(contact_db))
    try:
        conn.executescript(
            """
            CREATE TABLE contact(
              id INTEGER PRIMARY KEY, username TEXT, nick_name TEXT, remark TEXT, alias TEXT,
              description TEXT, local_type INTEGER
            );
            INSERT INTO contact VALUES
              (1, 'wxid_alice', 'Alice', '合作方 Alice', 'alice', '', 1),
              (2, 'wxid_me', 'Me', '我', '', '', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()

    conn = sqlite3.connect(str(session_db))
    try:
        conn.executescript(
            """
            CREATE TABLE SessionTable(
              username TEXT PRIMARY KEY, type INTEGER, unread_count INTEGER, summary TEXT,
              last_timestamp INTEGER, sort_timestamp INTEGER, last_msg_type INTEGER,
              last_msg_sub_type INTEGER, last_msg_sender TEXT, last_sender_display_name TEXT
            );
            INSERT INTO SessionTable VALUES
              ('wxid_alice', 0, 1, '测试消息', 200, 200, 1, 0, 'wxid_alice', 'Alice');
            """
        )
        conn.commit()
    finally:
        conn.close()

    table_name = "Msg_" + hashlib.md5(b"wxid_alice").hexdigest()
    conn = sqlite3.connect(str(message_db))
    try:
        conn.executescript(
            f"""
            CREATE TABLE Name2Id(rowid INTEGER PRIMARY KEY, user_name TEXT);
            INSERT INTO Name2Id VALUES(1, 'wxid_me'), (2, 'wxid_alice');
            CREATE TABLE "{table_name}"(
              local_id INTEGER PRIMARY KEY, server_id INTEGER, local_type INTEGER,
              create_time INTEGER, real_sender_id INTEGER, message_content TEXT,
              WCDB_CT_message_content INTEGER, compress_content TEXT,
              WCDB_CT_compress_content INTEGER, source TEXT
            );
            INSERT INTO "{table_name}" VALUES(1, 1001, 1, 200, 2, '测试消息', 0, NULL, 0, '');
            """
        )
        conn.commit()
    finally:
        conn.close()

    return session_db, contact_db, message_db


def _export_encrypted_db(driver, src_db: Path, dst_db: Path, pragma_key: str, *, compat4: bool = False) -> None:
    conn = driver.connect(str(dst_db))
    try:
        conn.execute(f"PRAGMA key=\"x'{pragma_key}'\"")
        if compat4:
            conn.execute("PRAGMA cipher_compatibility = 4")
        quoted = src_db.as_posix().replace("'", "''")
        conn.execute(f"ATTACH DATABASE '{quoted}' AS plaintext KEY ''")
        conn.execute("SELECT sqlcipher_export('main', 'plaintext')")
        conn.execute("DETACH DATABASE plaintext")
    finally:
        conn.close()


@unittest.skipUnless(platform.system() == "Windows", "native Windows only")
class NativeWindowsTests(unittest.TestCase):
    def test_private_json_acl_and_unicode_path(self):
        with reader.private_temporary_directory(prefix="reader-native-") as directory:
            path = Path(directory) / "中文 ' 文件.json"
            reader.secure_write_json(path, {"synthetic": True})
            self.assertTrue(reader.safe_mode(path))
            self.assertEqual(reader.load_json(path), {"synthetic": True})

    def test_utf16_material_decrypts_synthetic_database(self):
        driver, _ = reader.sqlcipher_driver()
        self.assertIsNotNone(driver, "CI must install SQLCipher, not skip encryption validation")
        with reader.private_temporary_directory(prefix="reader-native-") as directory:
            root = Path(directory)
            database = root / "消息.db"
            key = "ab" * 32
            conn = driver.connect(str(database))
            try:
                conn.execute("PRAGMA key = \"x'" + key + "'\"")
                conn.execute("CREATE TABLE synthetic(value TEXT)")
                conn.commit()
            finally:
                conn.close()
            material = root / "input.json"
            payload = {database.name: {"raw_key": "x'" + key + "'"}}
            reader.secure_write_json(material, payload)
            material.write_text(json.dumps(payload), encoding="utf-16")
            result = reader.import_access_bundle(material, root, root / "normalized.json",
                                                 force=False, verify=True, max_files=10)
            self.assertEqual(result["verification"]["matched_database_count"], 1)
            self.assertEqual(result["verification"]["unrecognized_readable_count"], 1)
            self.assertNotIn(key, json.dumps(result))

    def test_passphrase_bundle_derives_and_onboards_on_native_windows_acl(self):
        driver, _ = reader.sqlcipher_driver()
        self.assertIsNotNone(driver, "CI must install SQLCipher")
        with reader.private_temporary_directory(prefix="reader-win-pass-") as directory:
            root = Path(directory).resolve()
            plain_dir = root / "plain"
            plain_dir.mkdir()
            session_db, contact_db, message_db = _create_plaintext_fixture_dbs(plain_dir)
            db_dir = root / "account" / "db_storage"
            db_dir.mkdir(parents=True)
            passphrase_hex = "78" * 32
            salts = {session_db: "12" * 16, contact_db: "34" * 16, message_db: "56" * 16}
            for src_db, salt_hex in salts.items():
                enc_key = hashlib.pbkdf2_hmac("sha512", bytes.fromhex(passphrase_hex), bytes.fromhex(salt_hex), 256000, dklen=32).hex()
                _export_encrypted_db(driver, src_db, db_dir / src_db.name, f"{enc_key}{salt_hex}", compat4=True)
            pass_file = root / "wechat-passphrase.json"
            reader.secure_write_json(pass_file, {"passphrase": passphrase_hex})
            config_path = root / "cfg" / "config.json"
            args = SimpleNamespace(
                config=config_path, source=pass_file, database_root=db_dir,
                provider=None, sha256="", max_files=50, timeout=60,
                apply=True, confirm_reviewed_provider=False, confirm_side_effects=False,
            )
            result = access.onboard(args)
            self.assertEqual(result["state"], "ready")
            self.assertTrue(result["live_database_read_ok"])
            self.assertNotIn(passphrase_hex, json.dumps(result))
            self.assertTrue(reader.safe_mode(config_path))

    def test_reviewed_windows_provider_end_to_end_on_native_windows_acl(self):
        driver, _ = reader.sqlcipher_driver()
        self.assertIsNotNone(driver, "CI must install SQLCipher")
        with reader.private_temporary_directory(prefix="reader-win-prov-") as directory:
            root = Path(directory).resolve()
            plain_dir = root / "plain"
            plain_dir.mkdir()
            session_db, contact_db, message_db = _create_plaintext_fixture_dbs(plain_dir)
            db_dir = root / "account" / "db_storage"
            db_dir.mkdir(parents=True)
            key = "89" * 32
            for src in (session_db, contact_db, message_db):
                _export_encrypted_db(driver, src, db_dir / src.name, key, compat4=False)
            provider_script = root / "mock_wcdb_windows.py"
            provider_script.write_text(
                "import argparse, json, pathlib\n"
                "p = argparse.ArgumentParser()\n"
                "sub = p.add_subparsers(dest='cmd', required=True)\n"
                "e = sub.add_parser('extract')\n"
                "e.add_argument('--db-dir', required=True)\n"
                "e.add_argument('--output', required=True)\n"
                "e.add_argument('--timeout', type=int, default=180)\n"
                "e.add_argument('--no-auto-detect', action='store_true')\n"
                "e.add_argument('--quiet', action='store_true')\n"
                "a = p.parse_args()\n"
                "db_dir = pathlib.Path(a.db_dir)\n"
                "out = {f.name: {'enc_key': " + repr(key) + ", 'salt': f.read_bytes()[:16].hex()} for f in db_dir.glob('*.db')}\n"
                "out['_db_dir'] = str(db_dir)\n"
                "pathlib.Path(a.output).write_text(json.dumps(out), encoding='utf-8')\n"
                "print('RION_WINDOWS_PROVIDER_MARKER=windows_config_cipher_matched')\n",
                encoding="utf-8",
            )
            self.assertTrue(reader.windows_private_acl(provider_script, initialize=True))
            digest = hashlib.sha256(provider_script.read_bytes()).hexdigest()
            config_path = root / "cfg" / "config.json"
            args = SimpleNamespace(
                config=config_path, source=None, database_root=db_dir,
                provider=provider_script, sha256=digest,
                apply=True, confirm_reviewed_provider=True, confirm_side_effects=True,
                max_files=50, timeout=60,
            )
            with mock.patch.object(access.Path, "home", return_value=root):
                result = access.onboard(args)
            self.assertEqual(result["state"], "ready")
            self.assertTrue(result["live_database_read_ok"])
            self.assertTrue(result["windows_read_only_scan"])
            self.assertTrue(reader.safe_mode(config_path))


if __name__ == "__main__":
    unittest.main()
