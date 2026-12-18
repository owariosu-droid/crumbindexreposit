"""Optional, local-only Ollama vectors. Cache no plaintext; validate current rows on every lookup."""

import asyncio
from array import array
import hashlib
import math
import os
import sqlite3
import aiohttp
import aiosqlite
import ai_answer
import memory
from safeguards import unsafe, blocked, private, PRIVATE

MODEL = os.getenv("OLLAMA_EMBED_MODEL", "").strip()
DDL = """CREATE TABLE IF NOT EXISTS crumb_vectors(
guild INTEGER, mid INTEGER, model TEXT, digest TEXT, vector BLOB,
PRIMARY KEY(guild,mid,model))"""


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def normalize(v):
    if not isinstance(v, list) or not 1 <= len(v) <= 8192:
        raise ValueError
    length = math.hypot(*v)
    if not length or not math.isfinite(length):
        raise ValueError
    return array("f", (x / length for x in v))


async def embed(texts, query=False):
    if not MODEL or "cloud" in MODEL.lower():
        return []
    prefix = (
        ("search_query: " if query else "search_document: ")
        if MODEL.startswith("nomic")
        else ""
    )
    try:
        async with ai_answer.session(ai_answer.BASE, 12 if query else 60) as session:
            async with session.get(
                ai_answer.BASE + "tags", allow_redirects=False
            ) as resp:
                models = (await resp.json())["models"]
                if not any(
                    m["name"] in (MODEL, MODEL + ":latest")
                    and not m.get("remote_host")
                    and not m.get("remote_model")
                    for m in models
                ):
                    return []
            async with session.post(
                ai_answer.BASE + "embed",
                allow_redirects=False,
                json=dict(model=MODEL, input=[prefix + t[:1600] for t in texts]),
            ) as resp:
                if resp.status != 200:
                    return []
                result = (await resp.json())["embeddings"]
                if len(result) == len(texts):
                    return [normalize(v) for v in result]
    except (
        OSError,
        aiohttp.ClientError,
        asyncio.TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        pass
    return []


async def refresh(guild, channels=None, batches=None):
    """Keyset paging avoids holding a read transaction during inference."""
    total = 0
    cursor = 0
    async with aiosqlite.connect(memory.DATABASE_PATH, timeout=10) as db:
        await db.execute(DDL)
        while True:
            page = await db.execute_fetchall(
                """SELECT m.message_id,m.channel_id,m.content,v.digest,m.channel_name
              FROM messages m LEFT JOIN crumb_vectors v ON v.guild=m.guild_id AND v.mid=m.message_id AND v.model=?
              WHERE m.guild_id=? AND m.message_id>? ORDER BY m.message_id LIMIT 128""",
                (MODEL, guild, cursor),
            )
            if not page:
                break
            cursor = page[-1][0]
            todo = [
                (mid, text)
                for mid, cid, text, h, channel in page
                if (channels is None or cid in channels)
                and not blocked(cid, channel)
                and cid not in PRIVATE
                and digest(text) != h
                and not private(channel)
                and not private(text)
                and not unsafe(text)
            ]
            for start in range(0, len(todo), 16):
                batch = todo[start : start + 16]
                values = await embed([text for _, text in batch])
                if not values:
                    raise RuntimeError(
                        "Local embedding model unavailable. Check OLLAMA_EMBED_MODEL and the tunnel."
                    )
                await db.executemany(
                    "INSERT OR REPLACE INTO crumb_vectors VALUES (?,?,?,?,?)",
                    [
                        (guild, mid, MODEL, digest(text), v.tobytes())
                        for (mid, text), v in zip(batch, values)
                    ],
                )
                await db.commit()
                total += len(batch)
                if batches is not None:
                    batches -= 1
                    if batches <= 0:
                        return total
    return total


def nearest(guild, channels, q):
    # Run dot products outside the Discord event loop. No stale or inaccessible matches.
    with sqlite3.connect(memory.DATABASE_PATH, timeout=2) as db:
        candidates = []
        for mid, cid, text, h, blob in db.execute(
            """SELECT m.message_id,m.channel_id,m.content,v.digest,v.vector
          FROM crumb_vectors v JOIN messages m ON m.guild_id=v.guild AND m.message_id=v.mid
          WHERE v.guild=? AND v.model=?""",
            (guild, MODEL),
        ):
            if (
                cid not in channels
                or cid in PRIVATE
                or len(blob) != len(q) * 4
                or digest(text) != h
            ):
                continue
            score = sum(x * y for x, y in zip(q, array("f", blob)))
            if 0.60 <= score <= 1.001:
                candidates.append((score, mid))
        return {mid: s for s, mid in sorted(candidates, reverse=True)[:20]}


_tasks = set()
_next_refresh = {}
_busy = asyncio.Lock()


async def warm(guild, channels):
    try:
        await refresh(guild, channels, batches=1)
    except (sqlite3.Error, RuntimeError):
        pass


async def lookup(guild, channels, question):
    if (
        not MODEL
        or not channels
        or private(question)
        or unsafe(question)
        or _busy.locked()
        or ai_answer.slot.locked()
    ):
        return {}
    async with _busy:
        return await _lookup(guild, channels, question)


async def _lookup(guild, channels, question):
    values = await embed([question], query=True)
    if not values:
        return {}
    now = asyncio.get_running_loop().time()
    if not _tasks and now >= _next_refresh.get(guild, 0):
        _next_refresh[guild] = now + 300
        task = asyncio.create_task(warm(guild, channels))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    try:
        return await asyncio.to_thread(nearest, guild, channels, values[0])
    except sqlite3.OperationalError:
        return {}


async def build():
    if not MODEL:
        raise SystemExit("Set OLLAMA_EMBED_MODEL first.")
    gids = os.getenv("GUILD_IDS") or os.getenv("GUILD_ID", "")
    for g in gids.split(","):
        print("New or changed messages embedded:", await refresh(int(g)))


if __name__ == "__main__":
    asyncio.run(build())
