"""Small source previews for Discord."""

import discord
import re
from search_engine import tokenize
from safeguards import private, private_record, spoiler, safe_record


def preview(text, terms, length=125):
    text = re.sub(r"https?://\S+", "[link]", text)
    text = re.sub(r"[*_`~#>|]+", " ", text)
    text = " ".join(text.split())
    if len(text) <= length:
        return text
    parts = re.split(r"(?<=[.?!])\s+", text)
    focused = max(parts, key=lambda p: len(set(tokenize(p)).intersection(terms)))
    if len(focused) <= length:
        return focused
    matches = [
        m.start() for m in re.finditer(r"\w+", focused) if m.group().lower() in terms
    ]
    start = max(0, (matches or [0])[0] - 30)
    return ("…" if start else "") + focused[start : start + length].rstrip() + "…"


def search_embed(guild_id, query, matches):
    title = "Search results"
    embed = discord.Embed(title=title, color=discord.Color.blurple())
    blocks = []
    terms = set(tokenize(query))
    hide_query = private(query)
    for row in matches:
        if not safe_record(row):
            continue
        channel = discord.utils.escape_markdown(row["channel_name"])[:34]
        url = f"https://discord.com/channels/{guild_id}/{row['channel_id']}/{row['message_id']}"
        text = (
            "File · " + row["filename"]
            if row["kind"] == "attachment"
            else row["snippet"]
        )
        author = discord.utils.escape_markdown(row["author_name"])[:22]
        if hide_query or private_record(row):
            line = spoiler(preview(text, terms, 115))
            blocks.append(f"{line}\n[Open source]({url})")
        else:
            line = discord.utils.escape_markdown(preview(text, terms))[:155]
            blocks.append(
                f"{line}\n[Open]({url}) · {channel} · {author} · {row['created_at']:%b %d, %Y}"
            )
    embed.description = "\n\n".join(blocks)
    return embed
