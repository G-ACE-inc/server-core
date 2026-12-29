import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_secret_pattern_guard as guard  # noqa: E402


def line(content):
    return "sample.txt:1:" + content


def assignment(keyword, *parts):
    return keyword + "=" + "".join(parts)


class SecretPatternGuardTests(unittest.TestCase):
    def test_code_reads_are_ignored(self):
        samples = [
            assignment("token", "fs.readFileSync", "("),
            "token=" + "process.env.BOT_TOKEN_FILE" + "?next",
            "token=" + "oauth.refresh_if_needed" + "()",
            "token=" + "source_token" + "(",
            "gateway_token=" + "os.environ.get" + "(",
            "secret=" + "os.environ.get" + "(",
            assignment("token", "base64.urlsafe_b64encode", "("),
            assignment("secret", "secrets.token_urlsafe", "("),
        ]
        for sample in samples:
            self.assertEqual(guard.classify_grep_line(line(sample)), "code", sample)

    def test_literals_still_fail(self):
        samples = [
            assignment("password", "correct", "horse", "battery", "staple"),
            "token = " + '"' + "ghp_" + "1234567890abcdef" + '"',
            assignment("api_key", "sk-live-", "1234567890abcd"),
            assignment(
                "token",
                "eyJhbGciOiJIUzI1NiJ9.",
                "eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
                "signaturevalue",
            ),
            assignment("password", "correct.", "horse.", "battery"),
        ]
        for sample in samples:
            self.assertEqual(guard.classify_grep_line(line(sample)), "literal", sample)

    def test_unparsed_input_fails_closed(self):
        self.assertEqual(guard.real_hit_locations(["not a grep line"]), ["unparsed"])

    def test_locations_omit_matched_text(self):
        locations = guard.real_hit_locations([
            line(assignment("token", "fs.readFileSync", "(")),
            "dir/config.json:4:" + assignment("password", "correct", "horse", "battery", "staple"),
        ])
        self.assertEqual(locations, ["dir/config.json:4:literal"])


    def test_exact_host_request_false_positives_only(self):
        import json
        request = ".github/chat-host-requests/req_" + "1"*24 + ".json:1:"
        def record(command):
            return request + '    "command": ' + json.dumps(command)
        for name in ("add_special_tokens", "skip_special_tokens"):
            expression = name + "=" + name
            self.assertEqual(guard.classify_grep_line(record("f(x, " + expression + ")")), "code")
            self.assertEqual(guard.classify_grep_line(line("f(x, " + expression + ")")), "literal")
            self.assertEqual(guard.classify_grep_line(record("f(x, " + name + "='"
                + name + "')")), "literal")
            self.assertEqual(guard.classify_grep_line(record("f(x, " + expression
                + "); " + assignment("password", "correct", "horse", "battery"))), "literal")
        marker = "PUBLIC_OWNER_" + "SESSION" + "=" + "NOT_VERIFIED_"
        self.assertEqual(guard.classify_grep_line(record('print("' + marker + '"+str(e))')), "code")
        self.assertEqual(guard.classify_grep_line(record('print("' + marker
            + 'extra_value")')), "literal")
        self.assertEqual(guard.classify_grep_line(record('print("' + marker + '"+str(e)); '
            + assignment("password", "correct", "horse", "battery"))), "literal")

    def test_numeric_telemetry_and_fixed_session_filename_only(self):
        import json
        prefix = ".github/chat-host-requests/req_" + "1"*24 + ".json:1:"
        def record(command):
            return prefix + '    "command": ' + json.dumps(command)
        for key in ("prompt_tokens", "completion_tokens"):
            expression = key + ":x.telemetry." + key + "_known_sum"
            command = "JSON.stringify({" + expression + "})"
            self.assertEqual(guard.classify_grep_line(record(command)), "code")
            self.assertEqual(guard.classify_grep_line(record("{" + expression + "_other}")), "literal")
            # Existing dotted-code comma policy remains unchanged; the new\n        # recognition is needed only for the final closing brace.\n        self.assertEqual(guard.classify_grep_line(record("{" + expression + ",state:1}")), "code")\n        self.assertNotEqual(guard.classify_grep_line(record("{" + key + ':"x.telemetry.' + key + '_known_sum"}')), "code")
            self.assertEqual(guard.classify_grep_line(record(command + "; " + assignment("password", "correct", "horse", "battery"))), "literal")
        path = "deploy/secrets/userbot_verify.session"
        command = 'cd /workspace\n' + assignment("session", path) + '\ntest -f "$session"'
        self.assertEqual(guard.classify_grep_line(record(command)), "code")
        self.assertEqual(guard.classify_grep_line(record(command.replace(path, "other/private/example.session"))), "literal")
        self.assertEqual(guard.classify_grep_line(record(command.replace('test -f "$session"', "echo ok"))), "literal")
        self.assertEqual(guard.classify_grep_line(record(command + "\n" + assignment("token", "sample", "literal", "value"))), "literal")
        self.assertEqual(guard.classify_grep_line(line(assignment("session", path))), "literal")

    def test_exact_numeric_job_usage_final_field_only(self):
        import json
        prefix = ".github/chat-host-requests/req_" + "1"*24 + ".json:1:"
        def record(command):
            return prefix + '    "command": ' + json.dumps(command)
        key = "tokens_consumed"
        value = "m.job." + key
        expression = key + ":" + value
        command = "JSON.stringify({" + expression + "})"
        self.assertEqual(guard.classify_grep_line(record(command)), "code")
        self.assertEqual(guard.classify_grep_line(record("JSON.stringify({state:1," + expression + "})")), "code")
        for bad in (
                command.replace("m.job.", "x.job."),
                command.replace("m.job.", "m.other."),
                command.replace(value, value + "_extra"),
                command.replace(key + ":", "token:"),
                "[" + expression + "}",
                "{" + expression + "]",
                command + "; " + assignment("password", "synthetic", "_bad", "_password")):
            self.assertEqual(guard.classify_grep_line(record(bad)), "literal")
        self.assertNotEqual(guard.classify_grep_line(record("{" + key + ':"' + value + '"}')), "code")
        self.assertEqual(guard.classify_grep_line(line(command)), "literal")
        compact = json.dumps({"bounded_host_request": {"command": command}}, separators=(",", ":"))
        self.assertEqual(guard.classify_grep_line(prefix + compact), "literal")

    def test_exact_sql_column_join_not_credential_literal(self):
        import json
        prefix = ".github/chat-host-requests/req_" + "1"*24 + ".json:1:"
        def record(command):
            return prefix + '    "command": ' + json.dumps(command)
        query = ("SELECT COUNT(*) FROM campaign_entries o JOIN "
                 "campaign_participant_sessions s ON "
                 "s.session_digest=" "o.session_digest WHERE s.campaign_id=?")
        for alias in ("o", "p"):
            command = query.replace("o.session_digest", alias + ".session_digest")
            self.assertEqual(guard.classify_grep_line(record(command)), "code")
            self.assertEqual(guard.classify_grep_line(line(command)), "literal")
            self.assertEqual(guard.classify_grep_line(record(command + "; " +
                assignment("password", "synthetic", "_bad", "_password"))), "literal")
        for command in (
                query.replace("o.session_digest", "synthetic_bad_credential"),
                query.replace("o.session_digest", "o.session_digest_extra"),
                query.replace("campaign_participant_sessions", "other"),
                query.replace(" WHERE ", " OR ")):
            self.assertEqual(guard.classify_grep_line(record(command)), "literal")

    def test_canonical_compact_command_sql_aliases_only(self):
        import json
        prefix = ".github/chat-host-requests/req_" + "1"*24 + ".json:1:"
        def pack(document):
            return json.dumps(document, ensure_ascii=False, separators=(",", ":"))
        def record(document):
            return prefix + pack(document)
        query = ("SELECT COUNT(*) FROM campaign_entries t JOIN "
                 "campaign_participant_sessions s ON "
                 "s.session_digest=" "t.session_digest WHERE s.campaign_id=?")
        for alias in ("o", "p", "r", "t"):
            command = query.replace("t.session_digest", alias + ".session_digest")
            good = {"bounded_host_request": {"command": command}}
            self.assertEqual(guard.classify_grep_line(record(good)), "code")
            self.assertEqual(guard.classify_grep_line(
                prefix + '    "command": ' + json.dumps(command)), "code")
            for document in (
                    {"bounded_host_request": {"command": "echo ok"}, "note": command},
                    {**good, "note": assignment("password", "synthetic", "_bad_value")},
                    {"bounded_host_request": {"command": command + "; " +
                        assignment("password", "synthetic", "_bad_value")}},
                    {**good, "other": {"command": command}},
                    {"command": command},
                    {"bounded_host_request": {"command":
                        command.replace(alias + ".session_digest", alias + ".session_digest_extra")}},
                    {"bounded_host_request": {"command": command.replace(" WHERE ", " OR ")}}):
                self.assertEqual(guard.classify_grep_line(record(document)), "literal")
            duplicate = ('{"bounded_host_request":{"command":' + json.dumps(command)
                         + ',"command":' + json.dumps(command) + '}}')
            self.assertEqual(guard.classify_grep_line(prefix + duplicate), "literal")
            self.assertEqual(guard.classify_grep_line(prefix + pack(good).replace(
                '"command"', '"comm\\u0061nd"')), "literal")

    def test_current_tree_has_no_literal_hits(self):
        scan = subprocess.run(
            [
                "git", "grep", "-nEI",
                "(api[_-]?key|secret|token|password|credential|session)"
                "[[:alnum:]_ -]*[:=][[:space:]]*[\\\"]?[A-Za-z0-9_./+=-]{12,}",
                "--",
                ":!docs/**",
                ":!archive/**",
                ":!.github/workflows/server-core-guard.yml",
                ":!scripts/ai-auto-commit.sh",
                ":!.github/chat-host-requests/req_e8a16f43db952c78041ad6b9.json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn(scan.returncode, (0, 1))
        # Include every redacted location without dumping matched text.
        locations = guard.real_hit_locations(scan.stdout.splitlines())
        self.assertEqual(locations, [], "Redacted match locations:\n" + "\n".join(locations))


if __name__ == "__main__":
    unittest.main()
