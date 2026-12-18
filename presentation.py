"""Small source previews for Discord."""

import discord
import re
from search_engine import tokenize
from safeguards import SECRET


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
    title = (
        "Search results"
        if SECRET.search(query)
        else discord.utils.escape_markdown(query[:80])
    )
    embed = discord.Embed(title=title, color=discord.Color.blurple())
    blocks = []
    for row in matches:
        channel = discord.utils.escape_markdown(row["channel_name"])[:34]
        url = f"https://discord.com/channels/{guild_id}/{row['channel_id']}/{row['message_id']}"
        text = (
            "File · " + row["filename"]
            if row["kind"] == "attachment"
            else row["snippet"]
        )
        line = discord.utils.escape_markdown(preview(text, set(tokenize(query))))[:155]
        author = discord.utils.escape_markdown(row["author_name"])[:22]
        blocks.append(
            f"{line}\n[Open]({url}) · {channel} · {author} · {row['created_at']:%b %d, %Y}"
        )
    embed.description = "\n\n".join(blocks)
    return embed
