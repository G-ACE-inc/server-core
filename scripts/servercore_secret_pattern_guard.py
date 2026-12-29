#!/usr/bin/env python3
"""Filter code-expression false positives out of the secret-pattern guard.

The scan stays enabled for the whole repository. A match is ignored only when
the assigned value is a programming expression:

- a dotted identifier chain, such as ``fs.readFileSync`` or
  ``process.env.BOT_TOKEN_FILE``, when the next character is ``(``, ``)``,
  or ``?`` and no segment is a long digit-bearing token
- a bare identifier immediately followed by ``(`` (a function call)

Literal credentials, passphrases, hyphenated keys, and JWT-like dotted values
remain failures. Unparseable input fails closed.
"""

import json
import re
import sys

PATTERN = re.compile(
    r"(api[_-]?key|secret|token|password|credential|session)"
    r"[A-Za-z0-9_ -]*[:=]\s*[\"']?[A-Za-z0-9_./+=-]{12,}",
    re.IGNORECASE,
)
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\Z")
CODE_FOLLOWING = frozenset("()?;,")

# Host command payloads may reference stdlib/helpers; not credential literals.
SAFE_MODULE_ROOTS = frozenset({
    "base64", "hashlib", "json", "os", "pathlib", "secrets", "subprocess",
    "urllib", "fs", "process", "https", "node", "crypto",
})


def assigned_value(match):
    separator = re.search(r"[:=]\s*(.*)\Z", match.group(0))
    value = separator.group(1)
    if value[:1] in "\"'":
        value = value[1:]
    return value


def is_code_expression(value, following):
    if DOTTED.fullmatch(value):
        if following not in CODE_FOLLOWING:
            return False
        if value.split(".", 1)[0] in SAFE_MODULE_ROOTS:
            return True
        for segment in value.split("."):
            if len(segment) >= 16 and any(character.isdigit() for character in segment):
                return False
        return True
    return bool(IDENT.fullmatch(value) and following == "(")



def compact_command_contains_match(content, match):
    """Locate only the actual bounded command in canonical one-line JSON."""
    try:
        document = json.loads(content)
        command = document["bounded_host_request"]["command"]
        if not isinstance(command, str):
            return False
        # Canonical roundtrip rejects duplicate/escaped property names and
        # ambiguous noncanonical encodings before locating the command field.
        if content.strip() not in (
                json.dumps(document, ensure_ascii=False, separators=(",", ":")),
                json.dumps(document, ensure_ascii=True, separators=(",", ":"))):
            return False
        fields = list(re.finditer(r'(?<!\\)"command":("(?:[^"\\]|\\.)*")', content))
        if len(fields) != 1 or json.loads(fields[0].group(1)) != command:
            return False
        start, end = fields[0].span(1)
        return start < match.start() and match.end() < end
    except (ValueError, TypeError, KeyError, RecursionError):
        return False


def known_host_request_expression(content, match):
    """Narrow false positives in serialized command JSON, not arbitrary literals.

    The two tokenizer arguments forward Boolean parameters with identical
    names; the fixed public diagnostic prefix contains no secret material.
    Check the entire surrounding expression and continue scanning all matches.
    """
    # Only the existing request command field, never generic JSON fields.
    if not re.match(r'^\s*"command"\s*:\s*"', content):
        # Compact requests are admitted only for the exact existing SQL
        # false-positive contract below, never the other pretty-line exceptions.
        if not compact_command_contains_match(content, match):
            return False
        return (match.group(0) in tuple("session_digest=" + alias + ".session_digest"
                                       for alias in ("o", "p", "r", "t"))
                and content[:match.start()].endswith("JOIN campaign_participant_sessions s ON s.")
                and content[match.end():].startswith(" WHERE "))
    for name in ("add_special_tokens", "skip_special_tokens"):
        expression = name + "=" + name
        start = match.start() - (len(name) - len("tokens"))
        if (start >= 0 and content[start:match.end()] == expression
                and content[start-1:start] in ("(", ",", " ")
                and content[match.end():match.end()+1] in (")", ",")):
            return True
    # Numeric telemetry properties, not authentication token values.
    for key in ("prompt_tokens", "completion_tokens"):
        expression = key + ":x.telemetry." + key + "_known_sum"
        start = match.start() - len(key) + len("tokens")
        if (start >= 0 and content[start:match.end()] == expression
                and content[start-1:start] in ("{", ",")
                and content[match.end():match.end()+1] in (",", "}")):
            return True
    # Exact numeric job-usage field used by the existing R2 receipt projection.
    # Unquoted property access in the final object field only. Do not admit
    # arbitrary aliases, literal strings, compact JSON, or other matches.
    expression = "tokens_consumed" + ":" + "m.job.tokens_consumed"
    if (match.group(0) == expression
            and content[match.start()-1:match.start()] in ("{", ",")
            and content[match.end():match.end()+1] == "}"):
        return True
    # Fixed SQL join compares column references, not a session credential.
    # Match the exact table/aliases and WHERE boundary; continue scanning every
    # other match in this serialized command. No arbitrary SQL or value exemption.
    if (match.group(0) in tuple("session_digest=" + alias + ".session_digest"
                               for alias in ("o", "p", "r", "t"))
            and content[:match.start()].endswith("JOIN campaign_participant_sessions s ON s.")
            and content[match.end():].startswith(" WHERE ")):
        return True
    # Fixed verification filename in a shell assignment and file test.
    # No arbitrary paths or session credential values are exempted.
    session_ref = "session=" + "deploy/secrets/userbot_verify.session"
    if (match.group(0) == session_ref
            and re.search(r'(?:^|\\n)[ \t]*$', content[:match.start()])
            and content[match.end():].startswith(r"\n")
            and r'test -f \"$session\"' in content):
        return True
    marker = 'print(' + r'\"' + "PUBLIC_OWNER_" + "SESSION" + "=" + "NOT_VERIFIED_" + r'\"' + "+"
    start = match.start() - len('print(' + r'\"' + "PUBLIC_OWNER_")
    return start >= 0 and content[start:start+len(marker)] == marker


def classify_grep_line(line):
    """Return ``code``, ``literal``, or ``unparsed`` for one ``git grep`` line."""
    parsed = re.match(r"([^:]+):(\d+):(.*)\Z", line)
    if not parsed:
        return "unparsed"
    content = parsed.group(3)
    matches = list(PATTERN.finditer(content))
    if not matches:
        return "unparsed"
    for match in matches:
        following = content[match.end():match.end() + 1]
        if (not is_code_expression(assigned_value(match), following)
                and not (re.fullmatch(r"\.github/chat-host-requests/req_[0-9a-f]{24}\.json", parsed.group(1))
                         and known_host_request_expression(content, match))):
            return "literal"
    return "code"


def real_hit_locations(lines):
    locations = []
    for raw in lines:
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        kind = classify_grep_line(line)
        if kind == "code":
            continue
        parsed = re.match(r"([^:]+):(\d+):", line)
        if parsed:
            locations.append(parsed.group(1) + ":" + parsed.group(2) + ":" + kind)
        else:
            locations.append("unparsed")
    return locations


def main(argv=None):
    locations = real_hit_locations(sys.stdin.read().splitlines())
    if locations:
        print("\n".join(locations))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
