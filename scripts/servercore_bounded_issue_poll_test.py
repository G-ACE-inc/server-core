"""Filtered result lookup needs one ordinary call and no history scan."""
import json
import unittest
from unittest.mock import patch
from scripts import servercore_bounded_result_poll as poll


class BoundedIssuePollTests(unittest.TestCase):
    def test_filtered_lookup_keeps_all_pages_in_one_cli_call(self):
        from types import SimpleNamespace
        path = "repos/G-ACE-inc/server-core/issues/376/comments?per_page=100&since=2026-12-01T00:00:00Z"
        pages = [[{"body": str(i)} for i in range(100)], [{"body": "last"}]]
        with patch.object(poll.subprocess, "run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(pages))) as run:
            self.assertEqual(poll.gh_api(path), pages[0] + pages[1])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["gh", "api", "--paginate", "--slurp", path])

    def test_partial_or_malformed_lookup_is_not_absence(self):
        from types import SimpleNamespace
        for code, pages in ((1, [[]]), (0, []), (0, [{}]), (0, [[1]])):
            with self.subTest(code=code, pages=pages), patch.object(
                    poll.subprocess, "run", return_value=SimpleNamespace(
                        returncode=code, stdout=json.dumps(pages))):
                with self.assertRaises(RuntimeError):
                    poll.gh_api("path")


if __name__ == "__main__":
    unittest.main()
