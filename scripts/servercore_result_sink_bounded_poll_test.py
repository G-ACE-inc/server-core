"""Retry publication must not lose a receipt behind concurrent comments."""
import json
import unittest
import tempfile
from unittest.mock import patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scripts import servercore_result_sink as sink


class PublisherLookupTest(unittest.TestCase):
    @staticmethod
    def target():
        return {**sink.load_target(), "publisher_user_ids": [123]}

    @staticmethod
    def body(rid):
        record = {"request_id": rid, "command_id": "host.command", "state": "PASS",
                  "exit_code": 0, "host_sha": "a" * 40, "expected_sha": "a" * 40,
                  "stdout": "", "stderr": ""}
        return "<!-- GACE_BOUNDED_HOST_RESULT request_id=" + rid + " -->\n```json\n" + json.dumps(record) + "\n```"

    def test_filtered_lookup_finds_receipt_beyond_latest_two_pages(self):
        calls = []
        rid = "req_" + "a"*24
        receipt = {"id": 42, "html_url": "https://github.com/G-ACE-inc/server-core/issues/376#issuecomment-42",
                   "user": {"id": 123}, "body": self.body(rid)}
        def runner(args, stdin=None):
            calls.append(args)
            return json.dumps([[receipt] + [{}]*99, [{}]*100, [{}]*100, [{}]])
        result = sink.find_published(rid, "2026-12-01T00:00:00Z", runner,
                                     target=self.target(), expected_body=self.body(rid))
        self.assertEqual(result["comment_id"], 42)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ["api", "--paginate", "--slurp",
            "repos/G-ACE-inc/server-core/issues/376/comments?per_page=100&since=2026-12-01T00:00:00Z"])

    def test_incomplete_lookup_cannot_authorize_post(self):
        for pages in ([], [{}], [[1]]):
            with self.subTest(pages=pages), self.assertRaisesRegex(sink.SinkError, "PAGES_INVALID"):
                rid = "req_" + "a" * 24
                sink.find_published(rid, "2026-12-01T00:00:00Z",
                                    lambda *_: json.dumps(pages), target=self.target(),
                                    expected_body=self.body(rid))


class DurableLedgerTests(unittest.TestCase):
    def test_atomic_record_is_synced_before_and_after_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ("req_" + "a" * 24 + ".json")
            order = []
            original = sink.os.replace
            def rename(src, dst):
                order.append("replace")
                return original(src, dst)
            with patch.object(sink.os, "fsync", side_effect=lambda fd: order.append("fsync")), \
                 patch.object(sink.os, "replace", side_effect=rename):
                sink._write(path, {"publication_issue": 376})
            self.assertEqual(order, ["fsync", "replace", "fsync"])
            self.assertEqual(json.loads(path.read_text())["publication_issue"], 376)

    def test_failed_pre_rename_sync_does_not_publish_new_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ("req_" + "b" * 24 + ".json")
            sink._write(path, {"publication_issue": 376})
            with patch.object(sink.os, "fsync", side_effect=OSError("test-only disk failure")):
                with self.assertRaises(OSError):
                    sink._write(path, {"publication_issue": 380})
            self.assertEqual(json.loads(path.read_text())["publication_issue"], 376)

    def test_scan_skips_unchanged_settled_results_but_not_pending_or_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old, pending, retry, invalid = ["req_" + c * 24 for c in "abcd"]
            def put(rid, **values):
                sink._write(root / (rid + ".json"), {"request_id": rid, **values})
            put(old, state="PASS", published={"comment_id": 1})
            put(pending, state="PASS", published=None)
            put(retry, state="RETRYABLE")
            (root / (invalid + ".json")).write_text("[]")
            cache = {}
            self.assertEqual(sink.pending_ids(root, settled=cache), [pending])
            calls = []
            original = Path.read_text
            def read(path, *args, **kwargs):
                calls.append(path.stem)
                return original(path, *args, **kwargs)
            with patch.object(Path, "read_text", read):
                self.assertEqual(sink.pending_ids(root, settled=cache), [pending])
            self.assertNotIn(old, calls)
            self.assertIn(pending, calls)
            self.assertIn(retry, calls)
            put(old, state="PASS", published=None)
            self.assertEqual(sink.pending_ids(root, settled=cache), [old, pending])
            self.assertNotIn(str(root / (old + ".json")), cache)

    def test_symlink_is_never_read_as_a_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rid = "req_" + "e" * 24
            other = root / "other.json"
            other.write_text(json.dumps({"request_id": rid, "state": "PASS"}))
            (root / (rid + ".json")).symlink_to(other)
            self.assertEqual(sink.pending_ids(root, settled={}), [])


if __name__ == "__main__":
    unittest.main()
