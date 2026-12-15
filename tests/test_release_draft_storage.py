"""Release draft JSON persistence tests using real temporary files."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from release_notes_studio.release_draft import load_draft, save_draft


class ReleaseDraftStorageTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = Path(self.temporary_directory.name)
        self.path = self.directory / "草稿.json"
        self.document = {
            "schema_version": 1,
            "from_ref": "v1.0.0",
            "to_ref": "v1.1.0",
            "audience": "developer",
            "markdowns": {
                "user": " \r\n# 发布说明 🚀\r\n\r\n正文  \t\r\n\r\n ",
                "developer": "",
            },
            "generated_markdowns": {
                "user": "# 原始说明\n\n未编辑正文\n",
                "developer": "\t\r\n开发者基线\r\n  ",
            },
            "fields": {"title": " 发布标题 ", "summary": "", "未知字段": "保留\r\n"},
        }

    def test_round_trip_preserves_both_markdowns_baselines_and_fields(self):
        original = deepcopy(self.document)

        self.assertIsNone(save_draft(self.path, self.document))

        self.assertEqual(load_draft(str(self.path)), original)
        self.assertEqual(self.document, original)
        self.assertIn("发布说明 🚀", self.path.read_bytes().decode("utf-8"))

    def test_save_creates_missing_parent_directories(self):
        nested_path = self.directory / "new" / "nested" / "草稿.json"

        save_draft(nested_path, self.document)

        self.assertEqual(load_draft(nested_path), self.document)

    def test_fields_may_be_missing_or_empty_without_normalization(self):
        for fields in (None, {}):
            with self.subTest(fields=fields):
                document = deepcopy(self.document)
                if fields is None:
                    del document["fields"]
                else:
                    document["fields"] = fields

                save_draft(self.path, document)

                self.assertEqual(load_draft(self.path), document)

    def test_rejects_malformed_documents_on_save_and_load(self):
        invalid_documents = [None, [], "草稿"]
        for field_name in self.document:
            if field_name != "fields":
                document = deepcopy(self.document)
                del document[field_name]
                invalid_documents.append(document)
        invalid_values = {
            "schema_version": [True, "1", 1.0, 0, 2],
            "from_ref": [None, 1],
            "to_ref": [None, []],
            "audience": [None, "other", []],
            "markdowns": [None, {}, {"user": "", "developer": False}],
            "generated_markdowns": [[], {"developer": ""}, {"user": 1, "developer": ""}],
            "fields": [None, [], {"title": 1}],
        }
        for field_name, values in invalid_values.items():
            for value in values:
                document = deepcopy(self.document)
                document[field_name] = value
                invalid_documents.append(document)

        for document in invalid_documents:
            with self.subTest(document=document):
                with self.assertRaisesRegex(ValueError, r"[\u4e00-\u9fff]"):
                    save_draft(self.path, document)
                self.path.write_text(json.dumps(document), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, r"[\u4e00-\u9fff]"):
                    load_draft(self.path)

    def test_fields_require_string_keys(self):
        self.document["fields"] = {1: "标题"}

        with self.assertRaisesRegex(ValueError, "fields"):
            save_draft(self.path, self.document)

        self.assertFalse(self.path.exists())

    def test_rejects_invalid_json_and_invalid_utf8(self):
        for content in (b"", b"{", b"\xff", b'{"schema_version": 1,}'):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                with self.assertRaisesRegex(ValueError, "UTF-8 JSON"):
                    load_draft(self.path)

    def test_atomically_replaces_from_a_temporary_file_in_target_directory(self):
        self.path.write_text("原有内容", encoding="utf-8")

        with patch("release_notes_studio.release_draft.core.os.replace", wraps=os.replace) as replace:
            save_draft(self.path, self.document)

        replace.assert_called_once()
        source, target = replace.call_args.args
        self.assertEqual(Path(source).parent, self.directory)
        self.assertEqual(target, self.path)
        self.assertEqual(load_draft(self.path), self.document)
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_replace_failure_preserves_existing_file_and_removes_temporary_file(self):
        self.path.write_bytes(b"original\r\n")

        with patch("release_notes_studio.release_draft.core.os.replace", side_effect=OSError("无法替换")):
            with self.assertRaises(OSError):
                save_draft(self.path, self.document)

        self.assertEqual(self.path.read_bytes(), b"original\r\n")
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_flush_failure_preserves_existing_file_and_removes_temporary_file(self):
        self.path.write_bytes(b"original")

        with patch("release_notes_studio.release_draft.core.os.fsync", side_effect=OSError("无法写入")):
            with self.assertRaises(OSError):
                save_draft(self.path, self.document)

        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_invalid_save_preserves_existing_file_without_creating_temporary_files(self):
        self.path.write_bytes(b"original")
        self.document["generated_markdowns"] = {}

        with self.assertRaises(ValueError):
            save_draft(self.path, self.document)

        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_unencodable_document_has_chinese_error_and_creates_no_files(self):
        for invalid_value in (object(), "\ud800"):
            with self.subTest(invalid_value=invalid_value):
                self.document["extra"] = invalid_value
                with self.assertRaisesRegex(ValueError, "UTF-8 JSON"):
                    save_draft(self.path, self.document)
                self.assertEqual(list(self.directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
