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


class DevlogPublicationTests(unittest.TestCase):
    def test_existing_producer_receipt_export_preserves_identity_and_pending(self):
        from types import SimpleNamespace
        event_id="a"*64
        receipt={"event_id":event_id,"gateway_event_id":"01234567-89ab-4cde-8fab-0123456789ab",
                 "source_id":"server-core","deliveries":1,"duplicate":False}
        database=object()  # adapter must not access the provider's private SQL
        calls=[]
        def attach(db,identity,path):
            self.assertIs(db,database)
            self.assertEqual(identity,"identity")
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertEqual(json.loads(path.read_text()),{"event_id":event_id})
            calls.append(path)
            path.write_text(json.dumps({"event_id":event_id,"gateway_receipt":receipt}))
        producer=SimpleNamespace(attach_receipt_meta=attach)
        self.assertEqual(sink.read_existing_devlog_receipt(producer,database,"identity",event_id),receipt)
        self.assertFalse(calls[0].exists())
        def pending(*args):
            raise RuntimeError("GATEWAY_RECEIPT_UNAVAILABLE")
        producer.attach_receipt_meta=pending
        self.assertIsNone(sink.read_existing_devlog_receipt(producer,database,"identity",event_id))
        def mismatch(*args):
            raise RuntimeError("GATEWAY_RECEIPT_EVENT_MISMATCH")
        producer.attach_receipt_meta=mismatch
        with self.assertRaisesRegex(sink.SinkError,"DEVLOG_GATEWAY_RECEIPT_UNVERIFIED"):
            sink.read_existing_devlog_receipt(producer,database,"identity",event_id)

    def test_existing_producer_receipt_export_rejects_wrong_event(self):
        from types import SimpleNamespace
        def attach(db,identity,path):
            path.write_text(json.dumps({"event_id":"b"*64,"gateway_receipt":{}}))
        with self.assertRaisesRegex(sink.SinkError,"DEVLOG_GATEWAY_RECEIPT_UNVERIFIED"):
            sink.read_existing_devlog_receipt(SimpleNamespace(attach_receipt_meta=attach),object(),"identity","a"*64)

    def test_only_enrolled_new_receipt_retries_existing_comment(self):
        rid="req_"+"f"*24
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            body="metadata-only receipt"
            import hashlib
            found={"comment_id":42,"url":"https://github.com/G-ACE-inc/server-core/issues/376#issuecomment-42"}
            record={"request_id":rid,"state":"PASS","published":None,"recorded_at":"2026-12-15T05:00:00Z"}
            sink._write(root/(rid+".json"),record)
            calls=[]
            delivered=[]
            def producer(value,url):
                delivered.append((value,url))
                return {"accepted":len(delivered)>2,"event_id":"a"*64,
                        **({"gateway_event_id":"01234567-89ab-4cde-8fab-0123456789ab"} if len(delivered)>3 else {})}
            def runner(args,stdin=None):
                calls.append(args)
                if "-X" in args:
                    self.assertEqual(json.loads(stdin)["body"],body)
                    return json.dumps({"id":42,"html_url":found["url"]})
                return json.dumps({"id":42,"html_url":found["url"],"body":body})
            target={"repository":"G-ACE-inc/server-core","issue_number":376}
            with patch.object(sink,"current_publish_target",return_value=target), \
                 patch.object(sink,"candidate_targets",return_value=[target]), \
                 patch.object(sink,"find_published",return_value=None), \
                 patch.object(sink,"comment_body",return_value=body):
                with self.assertRaisesRegex(sink.SinkError,"DEVLOG_PRODUCER_PENDING"):
                    sink.publish_record(rid,result_dir=root,runner=runner,producer=producer)
                saved=sink.read_record(rid,root)
                self.assertEqual(saved["published"]["comment_id"],42)
                self.assertEqual(saved["devlog_pending"]["body_sha256"],hashlib.sha256(body.encode()).hexdigest())
                self.assertEqual(sink.pending_ids(root,include_devlog=True),[rid])
                for _ in range(2):
                    with self.assertRaisesRegex(sink.SinkError,"DEVLOG_PRODUCER_PENDING"):
                        sink.publish_record(rid,result_dir=root,runner=runner,producer=producer)
                sink.publish_record(rid,result_dir=root,runner=runner,producer=producer)
                self.assertEqual(len([c for c in calls if "-X" in c]),1)
                self.assertEqual(delivered,[(body,found["url"])]*4)
                self.assertNotIn("devlog_pending",sink.read_record(rid,root))
                sink.publish_record(rid,result_dir=root,runner=runner,producer=producer)
                self.assertEqual(len(delivered),4)
            old="req_"+"a"*24
            sink._write(root/(old+".json"),{**record,"request_id":old,"published":found})
            sink.publish_record(old,result_dir=root,runner=runner,producer=producer)
            self.assertEqual(len(delivered),4)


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
