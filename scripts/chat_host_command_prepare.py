#!/usr/bin/env python3
"""Nonexecuting command checks and lossless assembly for the existing Host lane.

No dispatch, authority receipt generation, network call or command execution.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys

# Deliberately recognize standalone heredoc openers, not arbitrary shell code.
# Bodies of other recognized heredocs are skipped, including shell-looking text.
HEREDOC = re.compile(
    r'''^\s*(?P<argv>.+?)\s*<<(?P<tabs>-?)\s*(?:(?P<quote>['"])(?P<quoted>[A-Za-z_]\w*)(?P=quote)|(?P<plain>[A-Za-z_]\w*))\s*$''')
PYTHON = re.compile(r"(?:/usr/bin/)?python(?:3(?:\.\d+)?)?\Z")


def check_python(source):
    try:
        compile(source, "<host-command>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError) as exc:
        # Do not disclose the source line or arbitrary exception text.
        line = getattr(exc, "lineno", None)
        raise ValueError("HOST_COMMAND_PYTHON_SYNTAX_INVALID" +
                         (f":line={line}" if type(line) is int else "")) from None


def validate_command(command):
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        raise ValueError("HOST_COMMAND_TEXT_INVALID")
    environment = {k: v for k, v in os.environ.items()
                   if k not in {"BASH_ENV", "ENV", "SHELLOPTS", "BASHOPTS"}}
    environment["LC_ALL"] = "C"  # Stable nonexecuting parser diagnostics.
    try:
        result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-n"],
                                input=command, text=True, capture_output=True,
                                timeout=5, check=False, env=environment)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("HOST_COMMAND_SYNTAX_CHECK_UNAVAILABLE") from None
    # Bash can return 0 for an unterminated heredoc while swallowing subsequent
    # commands as data. Treat that known parser warning as invalid input.
    if result.returncode or ("here-document" in result.stderr and
                             "delimited by end-of-file" in result.stderr):
        raise ValueError("HOST_COMMAND_SHELL_SYNTAX_INVALID")
    lines, cursor, checked, unchecked = command.splitlines(keepends=True), 0, 0, 0
    while cursor < len(lines):
        opener = HEREDOC.fullmatch(lines[cursor].rstrip("\r\n"))
        cursor += 1
        if not opener:
            continue
        # Multiple redirects/compound commands require a full shell parser;
        # do not misinterpret their data or pretend complete Python coverage.
        if "<<" in opener["argv"]:
            break
        try:
            argv = shlex.split(opener["argv"])
        except ValueError:
            break
        delimiter = opener["quoted"] or opener["plain"]
        body = []
        while cursor < len(lines):
            line = lines[cursor]
            cursor += 1
            actual = line.lstrip("\t") if opener["tabs"] else line
            if actual.rstrip("\r\n") == delimiter:
                break
            body.append(actual)
        if argv and PYTHON.fullmatch(argv[0]) and "-" in argv[1:]:
            if opener["quote"]:
                check_python("".join(body))
                checked += 1
            else:
                unchecked += 1  # Shell expansion may change this Python body.
    return {"command_sha256": hashlib.sha256(command.encode()).hexdigest(),
            "shell_syntax_checked": True, "python_blocks_checked": checked,
            "python_blocks_unchecked": unchecked,
            "python_parser_version": sys.version.split()[0],
            "python_coverage": "RECOGNIZED_LITERAL_HEREDOCS_ONLY",
            "syntax_only": True, "dispatch_authorized": False}


def python_command(source, *, validate=True):
    if validate:
        check_python(source)
    delimiter = "GACE_PY_" + hashlib.sha256(source.encode()).hexdigest()[:16]
    while delimiter in source.splitlines():
        delimiter += "_"
    return "python3 - <<'" + delimiter + "'\n" + source + (
        "" if source.endswith("\n") else "\n") + delimiter + "\n"


def assemble_request(draft, command_file, output_directory, language):
    try:
        from scripts.chatgpt_isolated_request_select import prepare_data, MAX_REQUEST_FILE_BYTES
    except ModuleNotFoundError:
        from chatgpt_isolated_request_select import prepare_data, MAX_REQUEST_FILE_BYTES
    directory = Path(output_directory)
    if (not directory.is_dir() or directory.is_symlink()
            or directory.name != "chat-host-requests" or directory.parent.name != ".github"):
        raise ValueError("REQUEST_OUTPUT_DIRECTORY_INVALID")
    data = json.loads(Path(draft).read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or not isinstance(data.get("bounded_host_request"), dict)
            or data["bounded_host_request"].get("command_id") != "host.command"):
        raise ValueError("REQUEST_COMMAND_KIND_INVALID")
    raw_source = Path(command_file).read_bytes().decode("utf-8")
    # Retain the previous cross-platform text-file behavior, but normalize
    # before validation, not during or after serialization.
    source = raw_source.replace("\r\n", "\n")
    if language not in {"python", "bash"}:
        raise ValueError("COMMAND_LANGUAGE_INVALID")
    # Author-side validation applies to both Hosts; the free Gserver receiver
    # remains unchanged. Validate the actual authored bytes, not a rewritten copy.
    command = python_command(source, validate=False) if language == "python" else source
    data["bounded_host_request"]["command"] = command
    # Validate with the actual selector, but retain source_context as a planning
    # input. Only Actions may emit its trusted wrapped/preflight representation.
    selector_evidence = {}
    selected = prepare_data(copy.deepcopy(data), command_diagnostics=selector_evidence)
    selected_command = selected["bounded_host_request"]["command"]
    # Reuse the selector check only if it checked exactly the authored text.
    evidence = (selector_evidence.copy() if selected_command == command and
                selector_evidence.get("shell_syntax_checked") is True else validate_command(command))
    # Reuse the existing pure sender format checks; this is not dispatch or
    # Host authorization. Actions resolves its SHA placeholder at runtime.
    try:
        from scripts import servercore_bounded_host_gateway_send as sender
    except ModuleNotFoundError:
        import servercore_bounded_host_gateway_send as sender
    bounded = selected["bounded_host_request"]
    expected_sha = bounded.get("expected_sha")
    deferred_sha = expected_sha == "GITHUB_WORKFLOW_SHA"
    if not deferred_sha and not isinstance(expected_sha, str):
        raise ValueError("EXPECTED_SHA_INVALID")
    try:
        wire = sender.validate_cli("host.command", "0" * 40 if deferred_sha else expected_sha,
                                   sender.load_contract(sender.DEFAULT_CONTRACT),
                                   repository=bounded.get("repository"), repo_sha=bounded.get("repo_sha"),
                                   host_command=selected_command, host_target=bounded.get("host_target") or None,
                                   source_preflight=bounded.get("source_preflight") is True,
                                   parallel_resources=bounded.get("parallel_resources"))
    except sender.SendError as exc:
        raise ValueError(str(exc)) from None
    if wire["command"] != selected_command:
        raise ValueError("HOST_COMMAND_VALIDATED_TEXT_MISMATCH")
    authored_digest = hashlib.sha256(command.encode("utf-8")).hexdigest()
    if evidence["command_sha256"] != authored_digest:
        raise ValueError("HOST_COMMAND_VALIDATED_TEXT_MISMATCH")
    encoded = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_REQUEST_FILE_BYTES:
        raise ValueError("REQUEST_FILE_INVALID")
    if json.loads(encoded)["bounded_host_request"]["command"] != command:
        raise ValueError("HOST_COMMAND_SERIALIZATION_MISMATCH")
    path = directory / ("req_" + secrets.token_hex(12) + ".json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(encoded)
        restored = path.read_bytes()
        if restored != encoded or json.loads(restored)["bounded_host_request"]["command"] != command:
            raise ValueError("HOST_COMMAND_READBACK_MISMATCH")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {**evidence, "request_file": str(path), "request_bytes": len(encoded),
            "authored_command_sha256": authored_digest,
            "request_sha256": hashlib.sha256(encoded).hexdigest(),
            "selected_command_sha256": hashlib.sha256(selected_command.encode("utf-8")).hexdigest(),
            "request_roundtrip_verified": True,
            "source_crlf_normalized": raw_source != source,
            "wire_format_verified": True,
            "dispatcher_sha_deferred": deferred_sha,
            "selector_diagnostics": selector_evidence,
            "dispatch_authorized": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command-file", type=Path, required=True)
    parser.add_argument("--language", choices=("python", "bash"), default="bash")
    parser.add_argument("--request-draft", type=Path)
    parser.add_argument("--output-directory", type=Path)
    args = parser.parse_args()
    if bool(args.request_draft) != bool(args.output_directory):
        parser.error("request-draft and output-directory must be supplied together")
    try:
        if args.request_draft:
            result = assemble_request(args.request_draft, args.command_file,
                                      args.output_directory, args.language)
        else:
            raw_source = args.command_file.read_bytes().decode("utf-8")
            source = raw_source.replace("\r\n", "\n")
            result = validate_command(python_command(source, validate=False) if args.language == "python" else source)
            result["source_crlf_normalized"] = raw_source != source
        print(json.dumps(result, sort_keys=True))
    except (ValueError, TypeError, AttributeError, OSError) as exc:
        print("HOST_COMMAND_PREPARE=FAILED")
        # Only allow fixed diagnostic codes, never command text or source lines.
        code = str(exc)
        if re.fullmatch(r"[A-Z][A-Z_]{1,100}(?::line=\d+)?", code):
            print("HOST_COMMAND_PREPARE_ERROR=" + code)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
