"""Regression for long arbitrary host commands without arbitrary character rejection."""
import sys
import unittest
import json
import tempfile
import subprocess
import hashlib
from unittest.mock import patch
from contextlib import redirect_stdout
import io
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import servercore_bounded_host_gateway_send as sender
import servercore_bounded_host_receiver as receiver

SHA = "a" * 40
CONTRACT = {"allowed_command_ids": ["host.command"], "request_schema": "test.host/v1"}

class CommandPayloadTests(unittest.TestCase):
    def test_long_utf8_command_survives_sender_and_receiver(self):
        command = "printf '%s' '" + ("日本語Ω-" * 850) + "'"
        self.assertGreater(len(command), 1600)
        req = sender.validate_cli(
            "host.command", SHA, CONTRACT, repository="G-ACE-inc/server-core",
            repo_sha=SHA, host_command=command)
        out = receiver.validate_request(req, CONTRACT)
        self.assertEqual(out["command"], command)
        self.assertEqual(out["repo_sha"], SHA)

    def test_file_cli_preserves_trailing_newlines_and_large_utf8_without_dispatch(self):
        command = "printf '%s' '" + ("日本語Ω-" * 20000) + "'\n\n"
        self.assertGreater(len(command.encode("utf-8")), 131072)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "command.sh")
            selected = Path(directory, "selected.json")
            selected.write_text(json.dumps({"bounded_host_request": {"command": command}}, ensure_ascii=False), encoding="utf-8")
            # Exercise the same exact extraction used by the Actions dispatch.
            with path.open("wb") as output:
                subprocess.run(["jq", "-j", ".bounded_host_request.command", str(selected)],
                               stdout=output, check=True, timeout=5)
            self.assertEqual(path.read_bytes(), command.encode("utf-8"))
            argv = ["send", "--command-id", "host.command", "--expected-sha", SHA,
                    "--repository", "G-ACE-inc/server-core", "--repo-sha", SHA,
                    "--host-command-file", str(path)]
            with patch.object(sys, "argv", argv), patch.object(sender, "load_contract", return_value=CONTRACT), patch.object(sender, "send", return_value={}) as send, redirect_stdout(io.StringIO()):
                self.assertEqual(sender.main(), 0)
            req = send.call_args.args[0]
            self.assertEqual(req["command"], command)
            self.assertEqual(req["command_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(receiver.validate_request(req, CONTRACT)["command"], command)

    def test_nul_is_still_rejected(self):
        with self.assertRaises(sender.SendError):
            sender.validate_cli("host.command", SHA, CONTRACT,
                repository="G-ACE-inc/server-core", repo_sha=SHA,
                host_command="printf ok\x00")

if __name__ == "__main__":
    unittest.main()
