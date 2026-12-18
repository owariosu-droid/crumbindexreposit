import asyncio
from collections import Counter
from safeguards import safe_record, blocked
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

import discord

from database import (
    fetch_message_candidates,
    fetch_attachment_candidates,
)


STOP_WORDS = {
    "a", "an", "and", "are", "as", "at",
    "be", "been", "but", "by", "can", "could",
    "did", "do", "does", "for", "from", "had",
    "has", "have", "how", "i", "if", "in",
    "into", "is", "it", "me", "of", "on",
    "or", "our", "say", "said", "so", "that",
    "the", "their", "there", "they", "this",
    "to", "was", "we", "were", "what", "when",
    "where", "which", "who", "why", "with",
    "would", "you", "your", "about", "anyone",
    "anything", "someone", "something", "last",
    "time", "talk", "talked", "mention",
    "mentioned", "please", "tell",
}


def normalize(text: str) -> str:
    return re.sub(
        r"\s+",
        " ",
        text.lower(),
    ).strip()


def tokenize(text: str):
    # Treat underscores, dashes, and dots in filenames like spaces.
    text = re.sub(r"[_\-.]+", " ", text)

    return re.findall(
        r"[a-zA-Z0-9']+",
        text.lower(),
    )


def extract_search_terms(question: str):
    raw = tokenize(question)

    terms = []

    for token in raw:
        if len(token) < 2:
            continue

        if token in STOP_WORDS:
            continue

        if token not in terms:
            terms.append(token)

    if not terms:
        terms = [
            token
            for token in raw
            if len(token) >= 2
        ][:8]

    return terms[:12]


def user_can_read(
    channel: discord.TextChannel,
    member: discord.Member,
) -> bool:
    perms = channel.permissions_for(member)

    return (
        perms.view_channel
        and perms.read_message_history
    )


def clean_snippet(
    text: str,
    terms,
    max_length: int = 500,
) -> str:
    clean = re.sub(r"\s+", " ", text).strip()

    if len(clean) <= max_length:
        return clean

    lower = clean.lower()

    positions = [
        lower.find(term)
        for term in terms
        if lower.find(term) != -1
    ]

    position = min(positions) if positions else 0

    start = max(0, position - 120)
    end = min(len(clean), start + max_length)

    snippet = clean[start:end]

    if start > 0:
        snippet = "…" + snippet

    if end < len(clean):
        snippet += "…"

    return snippet


def score_text(
    text: str,
    query: str,
    terms,
    natural_language=False,
):
    text_lower = normalize(text)
    query_lower = normalize(query)

    score = 0.0
    matched_terms = 0

    words = Counter(tokenize(text_lower))
    for term in terms:
        count = words[term] + words[term + "s"]

        if not count:
            continue

        matched_terms += 1
        score += 3.0
        score += min(count, 3) * 0.5

        if words[term]:
            score += 1.5

    if terms:
        coverage = matched_terms / len(terms)
        score += coverage * 10.0

    if len(terms) > 1 and matched_terms == len(terms):
        score += 8.0

    if query_lower and query_lower in text_lower:
        score += 12.0

    if natural_language:
        score += matched_terms * 1.5

    return score, matched_terms


def attachment_kind(filename: str, content_type: Optional[str]):
    content_type = (content_type or "").lower()
    suffix = Path(filename).suffix.lower()

    if content_type.startswith("audio/") or suffix in {
        ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"
    }:
        return "audio", "🎵"

    if content_type.startswith("image/") or suffix in {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"
    }:
        return "image", "🖼️"

    if content_type.startswith("video/") or suffix in {
        ".mp4", ".mov", ".mkv", ".webm"
    }:
        return "video", "🎬"

    if suffix == ".pdf":
        return "pdf", "📄"

    if suffix in {".zip", ".rar", ".7z", ".tar", ".gz"}:
        return "archive", "🗜️"

    return "file", "📎"


async def search_messages(
    guild: discord.Guild,
    member: discord.Member,
    query: str,
    limit: int = 6,
    channel_id: Optional[int] = None,
    author_id: Optional[int] = None,
    natural_language: bool = False,
):
    terms = extract_search_terms(query)

    message_candidates = await fetch_message_candidates(
        guild_id=guild.id,
        search_terms=terms,
        channel_id=channel_id,
        author_id=author_id,
        limit=2000,
    )

    attachment_candidates = await fetch_attachment_candidates(
        guild_id=guild.id,
        search_terms=terms,
        channel_id=channel_id,
        author_id=author_id,
        limit=2000,
    )

    ranked = []

    # --------------------------------------------------
    # Normal message matches
    # --------------------------------------------------

    readable={}
    def can_read(channel):
        if channel.id not in readable:
            readable[channel.id] = bool(guild.me and user_can_read(channel, member) and user_can_read(channel,guild.me))
        return readable[channel.id]

    for idx,row in enumerate(message_candidates):
        if idx%64==0:await asyncio.sleep(0)
        channel = guild.get_channel(row["channel_id"])

        if not isinstance(channel, discord.TextChannel) or blocked(channel.id,channel.name):
            continue

        if not can_read(channel):
            continue

        score, matched_terms = score_text(
            row["content"],
            query,
            terms,
            natural_language=natural_language,
        )

        if natural_language:
            if matched_terms == 0:
                continue
        else:
            if terms and matched_terms < len(terms):
                continue

        created = datetime.fromisoformat(row["created_at"])

        ranked.append(
            {
                "kind": "message",
                "icon": "💬",
                "score": score,
                "message_id": row["message_id"],
                "channel_id": row["channel_id"],
                "channel_name": channel.name,
                "original_channel": row["channel_name"],
                "author_id": row["author_id"],
                "author_name": row["author_name"],
                "content": row["content"],
                "created_at": created,
                "timestamp": int(created.timestamp()),
                "jump_url": row["jump_url"],
                "snippet": clean_snippet(
                    row["content"],
                    terms,
                ),
                "filename": None,
                "content_type": None,
            }
        )

    # --------------------------------------------------
    # Attachment filename matches
    # --------------------------------------------------

    for idx,row in enumerate(attachment_candidates):
        if idx%64==0:await asyncio.sleep(0)
        channel = guild.get_channel(row["channel_id"])

        if not isinstance(channel, discord.TextChannel) or blocked(channel.id,channel.name):
            continue

        if not can_read(channel):
            continue

        file_kind, icon = attachment_kind(
            row["filename"],
            row["content_type"],
        )

        searchable_text = " ".join(
            [
                row["filename"],
                row["content_type"] or "",
                file_kind,
                "attachment",
                "file",
            ]
        )

        score, matched_terms = score_text(
            searchable_text,
            query,
            terms,
            natural_language=natural_language,
        )

        if natural_language:
            if matched_terms == 0:
                continue
        else:
            if terms and matched_terms < len(terms):
                continue

        # Filename matches are especially useful for this feature.
        score += 2.0

        created = datetime.fromisoformat(row["created_at"])

        ranked.append(
            {
                "kind": "attachment",
                "file_kind": file_kind,
                "icon": icon,
                "score": score,
                "message_id": row["message_id"],
                "attachment_id": row["attachment_id"],
                "parent_content":row["parent_content"],
                "channel_id": row["channel_id"],
                "channel_name": channel.name,
                "original_channel": row["channel_name"],
                "author_id": row["author_id"],
                "author_name": row["author_name"],
                "content": (
                    f"Attachment filename: {row['filename']}. "
                    f"File type: {row['content_type'] or file_kind}."
                ),
                "created_at": created,
                "timestamp": int(created.timestamp()),
                "jump_url": row["jump_url"],
                "snippet": (
                    f"{icon} **{row['filename']}** "
                    f"({row['content_type'] or file_kind})"
                ),
                "filename": row["filename"],
                "content_type": row["content_type"],
                "size": row["size"],
                "url": row["url"],
            }
        )

    ranked.sort(
        key=lambda item: (
            item["score"],
            item["created_at"],
        ),
        reverse=True,
    )

    results=[]
    for idx,item in enumerate(ranked):
        if idx%32==0:await asyncio.sleep(0)
        if safe_record(item):
            results.append(item)
            if len(results)>=limit:break
    return results
