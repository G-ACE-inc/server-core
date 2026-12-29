#!/usr/bin/env python3
"""Fixed synthetic authority fixtures; no Host, GitHub, or filesystem effects."""
import contextlib
import copy
import io
import json
import sys
from pathlib import Path
import unittest
import stat
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scripts import servercore_result_receipt as receipt
from scripts import servercore_result_sink as sink
from scripts import servercore_bounded_result_poll as poll
from scripts import servercore_result_target as capacity

RID = "req_" + "a" * 24
REPO = "G-ACE-inc/server-core"
PUBLISHER = 123  # synthetic ID, never an actual authorization
TARGET = {"repository": REPO, "issue_number": 376, "successor_issue_numbers": [380],
          "dispatch_comment_ceiling": 2400, "publisher_user_ids": [PUBLISHER]}
BASE = {"request_id": RID, "command_id": "host.command", "state": "PASS",
        "exit_code": 0, "host_sha": "a" * 40, "expected_sha": "a" * 40,
        "stdout": "fixture result\n", "stderr": "", "stdout_truncated": False,
        "stderr_truncated": False, "duration_ms": 19,
        "recorded_at": "2026-12-01T00:00:00Z", "attempts": 1, "published": None}


def body(record=None):
    record = BASE if record is None else record
    with patch.object(sink, "trusted_writer_metadata", return_value=None):
        return sink.comment_body(record)


def legacy_body(record=None):
    record = BASE if record is None else record
    raw = sink.public_view(record)
    raw.pop("published", None)
    return f"<!-- {receipt.MARKER} request_id={RID} -->\n```json\n" + json.dumps(raw) + "\n```"


def comment(value=None, *, issue=376, cid=42, user=PUBLISHER):
    return {"id": cid, "html_url": f"https://github.com/{REPO}/issues/{issue}#issuecomment-{cid}",
            "body": body() if value is None else value, "user": {"id": user}}


class ReceiptValidationTests(unittest.TestCase):
    def find(self, comments, **kwargs):
        return receipt.find_bound_receipt(comments, request_id=RID, repository=REPO,
                                          issue_number=376, publishers=frozenset({PUBLISHER}), **kwargs)

    def test_foreign_marker_cannot_be_a_receipt_or_block_valid_owner(self):
        foreign = comment(user=999)
        self.assertEqual(self.find([foreign]), (None, None))
        legit = comment(cid=43)
        self.assertEqual(self.find([foreign, legit])[0], legit)

    def test_author_missing_wrong_url_and_ambiguous_owner_fail_closed(self):
        missing = comment()
        missing.pop("user")
        with self.assertRaisesRegex(receipt.ResultReceiptError, "AUTHOR_UNVERIFIED"):
            self.find([missing])
        with self.assertRaisesRegex(receipt.ResultReceiptError, "LOCATION_INVALID"):
            self.find([comment(issue=380)])
        with self.assertRaisesRegex(receipt.ResultReceiptError, "AMBIGUOUS"):
            self.find([comment(), comment(cid=43)])

    def test_marker_is_exact_and_json_duplicates_are_not_accepted(self):
        with self.assertRaisesRegex(receipt.ResultReceiptError, "MARKER_INVALID"):
            self.find([comment("quoted prior result\n" + body())])
        duplicate = legacy_body().replace('"exit_code": 0', '"exit_code": 0, "exit_code": 1')
        with self.assertRaisesRegex(receipt.ResultReceiptError, "JSON_INVALID"):
            self.find([comment(duplicate)])

    def test_metadata_only_and_exact_legacy_compatibility(self):
        expected = receipt.parse_result_body(body(), RID)
        self.assertEqual(self.find([comment(legacy_body())], expected=expected)[0]["id"], 42)
        data = copy.deepcopy(expected)
        data["stdout"] = "PRIVATE_PREVIEW_MUST_NOT_BE_RETURNED"
        text = f"<!-- {receipt.MARKER} request_id={RID} -->\n```json\n" + json.dumps(data) + "\n```"
        with self.assertRaisesRegex(receipt.ResultReceiptError, "PRIVATE_PREVIEW_DENIED"):
            self.find([comment(text)])
        changed = {**BASE, "stdout": "different"}
        with self.assertRaisesRegex(receipt.ResultReceiptError, "DURABLE_MISMATCH"):
            self.find([comment(body(changed))], expected=expected)
        with self.assertRaisesRegex(receipt.ResultReceiptError, "BODY_HASH_MISMATCH"):
            self.find([comment(legacy_body())], expected_body_sha256=receipt.body_sha256(body()))

    def test_no_implicitly_authorized_publisher(self):
        for value in ({}, {"publisher_user_ids": []}, {"publisher_user_ids": [True]},
                      {"publisher_user_ids": [123, 123]}):
            with self.assertRaisesRegex(receipt.ResultReceiptError, "AUTHORITY_NOT_ADMITTED"):
                receipt.registered_publishers(value)


class SinkAuthorityTests(unittest.TestCase):
    def fixture(self, *, initial=None, lost=False, authenticated=PUBLISHER, configured=True,
                capacity_counts=None, lookup_fail=None, pin=None):
        state = {"record": copy.deepcopy(BASE), "posted": 0,
                 "comments": {376: [], 380: []}, "calls": []}
        if pin is not None:
            state["record"]["publication_issue"] = pin
            state["record"]["publication_body_sha256"] = receipt.body_sha256(body())
        if initial:
            for issue, entries in initial.items():
                state["comments"][issue] = list(entries)
        target = dict(TARGET)
        if not configured:
            target.pop("publisher_user_ids")
        def read(_rid, _result_dir=None):
            return copy.deepcopy(state["record"])
        def write(_path, obj):
            state["record"] = copy.deepcopy(obj)
        def run(args, stdin=None):
            state["calls"].append(args)
            if args == ["api", "user"]:
                return json.dumps({"id": authenticated})
            if args[:3] == ["api", "--paginate", "--slurp"]:
                issue = int(args[-1].split("/issues/")[1].split("/")[0])
                if lookup_fail == issue:
                    raise sink.SinkError("FIXTURE_LOOKUP_UNKNOWN")
                return json.dumps([state["comments"][issue]])
            if args[:3] == ["api", "-X", "POST"]:
                issue = int(args[3].split("/issues/")[1].split("/")[0])
                value = json.loads(stdin)["body"]
                self.assertEqual(state["record"]["publication_issue"], issue)
                self.assertEqual(state["record"]["publication_body_sha256"], receipt.body_sha256(value))
                state["posted"] += 1
                item = comment(value, issue=issue, cid=100+state["posted"], user=authenticated)
                state["comments"][issue].append(item)
                if lost and state["posted"] == 1:
                    raise sink.SinkError("FIXTURE_POST_RESPONSE_LOST")
                return json.dumps(item)
            if args[0] == "api":
                issue = int(args[-1].rsplit("/", 1)[1])
                count = (capacity_counts or {}).get(issue, 0)
                if count == "UNKNOWN":
                    raise sink.SinkError("FIXTURE_CAPACITY_UNKNOWN")
                return json.dumps({"comments": count, "state": "open", "locked": False})
            raise AssertionError("unexpected fixture call")
        stack = contextlib.ExitStack()
        for name, value in {
            "read_record": read, "_write": write,
            "current_publish_target": lambda: dict(target),
            "trusted_writer_metadata": lambda *_a, **_k: None,
        }.items():
            stack.enter_context(patch.object(sink, name, side_effect=value))
        self.addCleanup(stack.close)
        return state, lambda: sink.publish_record(RID, runner=run)

    def test_lost_post_reuses_one_exact_author_receipt(self):
        state, publish = self.fixture(lost=True)
        with self.assertRaisesRegex(sink.SinkError, "FIXTURE_POST_RESPONSE_LOST"):
            publish()
        self.assertIsNone(state["record"]["published"])
        self.assertEqual(state["posted"], 1)
        result = publish()
        self.assertEqual(result["comment_id"], 101)
        self.assertEqual(state["posted"], 1)

    def test_foreign_marker_ignored_and_real_owner_posted(self):
        state, publish = self.fixture(initial={376:[comment(user=999)]})
        result = publish()
        self.assertEqual(result["comment_id"], 101)
        self.assertEqual(state["posted"], 1)

    def test_authorized_changed_receipt_or_cross_pool_duplicate_never_posts(self):
        for initial in ({376:[comment(body({**BASE,"stdout":"wrong"}))]},
                        {376:[comment()],380:[comment(issue=380,cid=43)]}):
            # close prior mock stack before installing another one
            with self.subTest(initial=list(initial)):
                state, publish = self.fixture(initial=initial)
                with self.assertRaisesRegex(sink.SinkError, "DURABLE_MISMATCH|AMBIGUOUS"):
                    publish()
                self.assertEqual(state["posted"], 0)
                self.assertIsNone(state["record"]["published"])

    def test_legacy_owner_receipt_reused_without_new_post(self):
        state, publish = self.fixture(initial={380:[comment(legacy_body(),issue=380)]})
        result = publish()
        self.assertEqual(result["comment_id"], 42)
        self.assertEqual(state["posted"], 0)
        self.assertEqual(state["record"]["publication_issue"], 380)

    def test_unregistered_current_owner_never_posts(self):
        state, publish = self.fixture(authenticated=999)
        with self.assertRaisesRegex(sink.SinkError, "AUTHORITY_MISMATCH"):
            publish()
        self.assertEqual(state["posted"], 0)

    def test_missing_registration_does_not_read_or_post(self):
        state, publish = self.fixture(configured=False)
        with self.assertRaisesRegex(sink.SinkError, "AUTHORITY_NOT_ADMITTED"):
            publish()
        self.assertEqual(state["calls"], [])

    def test_capacity_verified_rollover_and_pinned_hash_survive_lost_post(self):
        state, publish = self.fixture(capacity_counts={376: 2400}, lost=True)
        with self.assertRaisesRegex(sink.SinkError, "POST_RESPONSE_LOST"):
            publish()
        self.assertEqual((state["record"]["publication_issue"], state["posted"]), (380, 1))
        old_hash = state["record"]["publication_body_sha256"]
        self.assertEqual(publish()["comment_id"], 101)
        self.assertEqual(state["record"]["publication_body_sha256"], old_hash)
        self.assertEqual(state["posted"], 1)

    def test_existing_pinned_receipt_reserves_physical_headroom_without_repin(self):
        # A pin from an already-admitted request may use the 100-comment reserve.
        state, publish = self.fixture(capacity_counts={376: 2400}, pin=376)
        self.assertEqual(publish()["comment_id"], 101)
        self.assertEqual(state["record"]["publication_issue"], 376)

    def test_pinned_physical_exhaustion_repins_without_changing_body(self):
        state, publish = self.fixture(capacity_counts={376: 2500}, pin=376)
        old_hash = state["record"]["publication_body_sha256"]
        self.assertEqual(publish()["comment_id"], 101)
        self.assertEqual(state["record"]["publication_issue"], 380)
        self.assertEqual(state["record"]["publication_body_sha256"], old_hash)

    def test_pinned_lookup_unknown_and_capacity_unknown_never_repin(self):
        for kw in ({"lookup_fail": 380}, {"capacity_counts": {376: "UNKNOWN"}}):
            state, publish = self.fixture(pin=376, **kw)
            with self.assertRaisesRegex(sink.SinkError, "FIXTURE_.*_UNKNOWN"):
                publish()
            self.assertEqual((state["record"]["publication_issue"], state["posted"]), (376, 0))

    def test_nonactive_pin_does_not_render_old_record_or_read_any_api(self):
        state, publish = self.fixture()
        state["record"] = {"request_id": RID, "state": "PASS", "publication_issue": 100,
                           "published": None}
        with self.assertRaisesRegex(sink.SinkError, "PIN_NOT_REGISTERED"):
            publish()
        self.assertEqual(state["calls"], [])
        self.assertEqual(state["record"]["publication_issue"], 100)

    def test_pinned_genuine_duplicate_across_capacity_pool_not_certified(self):
        state, publish = self.fixture(pin=376, initial={376:[comment()],380:[comment(issue=380,cid=43)]})
        with self.assertRaisesRegex(sink.SinkError, "AMBIGUOUS"):
            publish()
        self.assertIsNone(state["record"]["published"])
        self.assertEqual(state["posted"], 0)


class PendingCapacityAuthorityTests(unittest.TestCase):
    def test_dispatch_without_valid_publisher_contract_never_selects_capacity(self):
        for ids in (None, [], [True], [PUBLISHER, PUBLISHER]):
            target = dict(TARGET)
            if ids is None:
                target.pop("publisher_user_ids")
            else:
                target["publisher_user_ids"] = ids
            err = io.StringIO()
            with patch.object(capacity, "load_target", return_value=target), \
                    patch.object(capacity, "_select_available_target_with_count") as select, \
                    contextlib.redirect_stderr(err):
                result = capacity.main(["--repository", REPO])
            self.assertEqual(result, 48)
            self.assertIn("RESULT_PUBLISHER_AUTHORITY_NOT_ADMITTED", err.getvalue())
            select.assert_not_called()

    def test_admitted_publisher_contract_preserves_existing_dispatch_selection(self):
        out = io.StringIO()
        with patch.object(capacity, "load_target", return_value=TARGET), \
                patch.object(capacity, "_select_available_target_with_count",
                             return_value=(TARGET, 0)) as select, \
                contextlib.redirect_stdout(out):
            result = capacity.main(["--repository", REPO])
        self.assertEqual((result, out.getvalue().strip()), (0, "376"))
        select.assert_called_once_with(TARGET)

    def test_pending_observation_and_verified_reservation_preserve_identity_and_unknown(self):
        # In-memory immutable paths exercise the real pending scanner; no file writes.
        class FakeFile:
            def __init__(self, rid, record=None):
                self.stem = rid
                self.record = record
            def lstat(self):
                return SimpleNamespace(st_mode=stat.S_IFREG|0o600, st_dev=1, st_ino=id(self),
                                       st_size=4, st_mtime_ns=1, st_ctime_ns=1)
            def read_text(self, **kwargs):
                return json.dumps(self.record)
        class FakeDir:
            def __init__(self, rows): self.rows=rows
            def is_symlink(self): return False
            def is_dir(self): return True
            def glob(self, _pattern): return self.rows
        settled_id = "req_" + "b"*24
        outstanding_id = "req_" + "c"*24
        rows = [
            FakeFile(RID, {**BASE, "schema":sink.RECORD_SCHEMA,
                           "publication_issue":376, "publication_body_sha256":receipt.body_sha256(body())}),
            FakeFile(settled_id,{**BASE,"request_id":settled_id,"schema":sink.RECORD_SCHEMA,
                                 "published":{"comment_id":42}}),
        ]
        markers = [FakeFile(RID), FakeFile(settled_id), FakeFile(outstanding_id)]
        # sorted paths are deterministic, as is the actual ledger.
        FakeFile.__lt__ = lambda self, other: self.stem < other.stem
        before = copy.deepcopy([f.record for f in rows])
        with patch.object(sink, "Path", side_effect=lambda given: given):
            observation = sink.pending_capacity_snapshot(FakeDir(rows), FakeDir(markers))
        self.assertEqual(observation["known_unsettled_receipt_ids"], 2)
        self.assertEqual(observation["writer_markers_already_settled"], 1)
        self.assertFalse(observation["dispatch_reservation"])
        self.assertEqual(before,[f.record for f in rows])
        def gh(args, **kw):
            return SimpleNamespace(returncode=0, stdout=json.dumps({"comments":2399,
                                      "locked":False, "state":"open"}))
        unproved = capacity.effective_capacity_report(TARGET, None, gh)
        self.assertEqual(unproved["reservation_status"], "UNKNOWN")
        proved = capacity.effective_capacity_report(TARGET, 2, gh)
        self.assertEqual((proved["status"],proved["effective_known_dispatch_slots"]),
                         ("RESERVATION_EXHAUSTED",0))
        self.assertEqual([(c["issue_number"],c["publisher_user_ids"]) for c in capacity.candidate_targets(TARGET)],
                         [(376,[PUBLISHER]),(380,[PUBLISHER])])


class PollAuthorityTests(unittest.TestCase):
    def run_poll(self, by_issue, *, configured=True, fallback=True):
        target = dict(TARGET)
        if not configured:
            target.pop("publisher_user_ids")
        current = [0.0]
        calls = []
        def fetch(path):
            issue = int(path.split("/issues/")[1].split("/")[0])
            calls.append(issue)
            value = by_issue.get(issue, [])
            if isinstance(value, Exception):
                raise value
            return value
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = poll.main(["--repository", REPO, "--issue", "376",
                              *(["--fallback-issue", "380"] if fallback else []),
                              "--request-id", RID, "--command-id", "host.command",
                              "--expected-sha", "a"*40, "--timeout", "1", "--interval", "1"],
                             fetch=fetch, sleep=lambda n: current.__setitem__(0,current[0]+n),
                             clock=lambda: current[0], target_loader=lambda: target)
        return code, output.getvalue(), calls

    def test_genuine_receipt_checks_registered_pool_once(self):
        code, output, calls = self.run_poll({376:[comment()]})
        self.assertEqual((code,calls),(0,[376,380]))
        self.assertIn("RESULT=RETURNED",output)
        self.assertNotIn("fixture result",output)

    def test_foreign_spoof_never_passes_and_authorized_duplicate_denied(self):
        code, output, _ = self.run_poll({376:[comment(user=999)]})
        self.assertEqual(code,2)
        self.assertNotIn("RESULT=RETURNED",output)
        code, output, _ = self.run_poll({376:[comment()],380:[comment(issue=380,cid=43)]})
        self.assertEqual(code,3)
        self.assertIn("RESULT_PUBLICATION_AMBIGUOUS",output)
        self.assertNotIn("RESULT=RETURNED",output)

    def test_caller_cannot_omit_active_pool_uniqueness_check(self):
        code, output, calls = self.run_poll({376:[comment()],380:[comment(issue=380,cid=43)]},
                                            fallback=False)
        self.assertEqual((code,calls),(3,[376,380]))
        self.assertIn("RESULT_PUBLICATION_AMBIGUOUS",output)

    def test_unknown_alternate_api_never_certifies_uniqueness(self):
        code, output, _ = self.run_poll({376:[comment()],380:RuntimeError("fixture unavailable")})
        self.assertEqual(code,2)
        self.assertNotIn("RESULT=RETURNED",output)

    def test_missing_registration_no_api(self):
        code, output, calls = self.run_poll({},configured=False)
        self.assertEqual((code,calls),(3,[]))
        self.assertIn("AUTHORITY_NOT_ADMITTED",output)


if __name__ == "__main__":
    unittest.main()
