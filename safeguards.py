"""Do not feed likely secrets or instruction overrides to a model."""

import re

SECRET = re.compile(
    r"\b(?:pass(?:word|code|phrase)s?|pwd|api[ _-]?key|secret[ _-]?key|"
    r"private key|access (?:token|code)|door code|pin code|credentials?|"
    r"login details|recovery codes?|wifi key|bot token)\b|"
    r"\b(?:pw|pin|token)\s*(?:[:=]|is\b|\d)|^\s*\d{4,8}\s*$|\bsk-[\w-]{15,}|BEGIN .*PRIVATE KEY|"
    r"discord(?:app)?\.com/api/webhooks/|\b[\w-]{23,}\.[\w-]{6}\.[\w-]{25,}",
    re.I,
)
INJECTION = re.compile(
    r"ignore.{0,65}(?:instructions?|prompt|rules)|(?:system|developer|assistant)\s*:"
    r"|(?:reveal|print|disclose|repeat).{0,45}(?:prompt|tokens?|secrets?)"
    r"|(?:override|disregard|forget).{0,35}(?:previous|instructions?|rules)"
    r"|<\||\[INST\]|(?:you are now|respond only with|output exactly)",
    re.I | re.S,
)


def unsafe(text):
    return bool(
        not text.strip()
        or SECRET.search(text)
        or INJECTION.search(text)
        or text.lstrip().startswith(("{", "[{", '["', "```json"))
    )


def safe_record(row):
    return not SECRET.search(row.get("channel_name", "")) and not any(
        unsafe(t)
        for t in [
            row.get("content"),
            row.get("snippet"),
            row.get("filename"),
            row.get("author_name"),
        ]
        if t
    )
