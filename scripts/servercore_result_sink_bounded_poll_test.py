"""Retry publication must not lose a receipt behind concurrent comments."""
import json
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scripts import servercore_result_sink as sink


class PublisherLookupTest(unittest.TestCase):
    def test_filtered_lookup_finds_receipt_beyond_latest_two_pages(self):
        calls = []
        rid = "req_" + "a"*24
        receipt = {"id": 42, "html_url": "https://github.com/G-ACE-inc/server-core/issues/376#issuecomment-42",
                   "body": "<!-- GACE_BOUNDED_HOST_RESULT request_id=" + rid + " -->"}
        def runner(args, stdin=None):
            calls.append(args)
            return json.dumps([[receipt] + [{}]*99, [{}]*100, [{}]*100, [{}]])
        result = sink.find_published(rid, "2026-12-01T00:00:00Z", runner)
        self.assertEqual(result["comment_id"], 42)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ["api", "--paginate", "--slurp",
            "repos/G-ACE-inc/server-core/issues/376/comments?per_page=100&since=2026-12-01T00:00:00Z"])

    def test_incomplete_lookup_cannot_authorize_post(self):
        for pages in ([], [{}], [[1]]):
            with self.subTest(pages=pages), self.assertRaisesRegex(sink.SinkError, "PAGES_INVALID"):
                sink.find_published("req_"+"a"*24, "2026-12-01T00:00:00Z",
                                    lambda *_: json.dumps(pages))


if __name__ == "__main__":
    unittest.main()
