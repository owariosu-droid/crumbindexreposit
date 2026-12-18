"""Do not feed likely secrets or instruction overrides to a model."""

import re
import os
from functools import lru_cache
import unicodedata
from dotenv import load_dotenv

load_dotenv()


def channel_ids(name):
    raw = os.getenv(name, "")
    return frozenset(int(part.strip()) for part in raw.split(",") if part.strip())


EXCLUDED = channel_ids("CRUMB_EXCLUDE_CHANNELS")
PRIVATE = channel_ids("CRUMB_PRIVATE_CHANNELS")


def normalized(text):
    return re.sub(
        r"[\u200b-\u200f\u2060\ufeff]", "", unicodedata.normalize("NFKC", text)
    ).replace("_", " ")


SECRET = re.compile(
    r"\b(?:passwd|pass[\s-]*words?|passphrases?|one[ -]?time (?:code|password)|"
    r"2fa code|mfa code|verification code|security code|ssn|social security number|"
    r"bearer\s+[\w.~-]{8,}|(?:gh[pousr]|github_pat)[ _][\w-]{10,}|AKIA[A-Z0-9]{16})\b|"
    r"\b\d{3}-\d{2}-\d{4}\b|://[^/\s:@]+:[^/\s@]+@|"
    r"\b(?:pw|pin|otp|token|secret|authorization|key)\s*[:=]|"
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


PRIVATE_TEXT = re.compile(
    r"\|\||\b(?:confidential|private|internal[ -]only|do not (?:share|distribute)|"
    r"employee (?:id|number)|student (?:id|number)|payroll|salary|medical|"
    r"home address|personal email|schedules?|shifts?|availability|roster)\b|"
    r"[\w.+-]{1,80}@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+?\d{1,3}[\s.-]?)?"
    r"(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]\d{4}\b|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    re.I,
)


def secret(text):
    if SECRET.search(text):
        return True
    clean = normalized(text)
    return bool(clean != text and SECRET.search(clean))


def private(text):
    return bool(PRIVATE_TEXT.search(normalized(text)))


@lru_cache(maxsize=256)
def sensitive_name(name):
    return secret(str(name))


def blocked(cid, name):
    return cid in EXCLUDED or sensitive_name(name)


def private_channel(cid, name):
    return cid in PRIVATE or private(str(name))


def private_record(row):
    return (
        row.get("hide", False)
        or row.get("channel_id") in PRIVATE
        or any(
            private(row.get(k) or "")
            for k in (
                "content",
                "snippet",
                "filename",
                "author_name",
                "channel_name",
                "parent_content",
                "original_channel",
            )
        )
    )


def spoiler(text):
    # Untrusted text cannot end a spoiler, start a code block or create a mention.
    import discord

    clean = " ".join(text.split()).translate(
        str.maketrans(
            {"|": "¦", chr(96): "'", "\\": "／", "@": "＠", "<": "‹", ">": "›"}
        )
    )
    clean = re.sub(r"(?i)https?://\S+", "[link omitted]", clean)
    return "||" + discord.utils.escape_markdown(clean) + "||"


def unsafe(text):
    return bool(
        not text.strip()
        or secret(text)
        or INJECTION.search(text)
        or text.lstrip().startswith(("{", "[{", '["', "```json"))
    )


def safe_record(row):
    return not blocked(row.get("channel_id"), row.get("channel_name", "")) and not any(
        unsafe(t)
        for t in [
            row.get("content"),
            row.get("parent_content"),
            row.get("snippet"),
            row.get("filename"),
            row.get("author_name"),
            row.get("original_channel"),
        ]
        if t
    )
