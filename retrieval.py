"""Archive retrieval with bounded expansion, local semantic matching and neighbours."""

from collections import Counter
from datetime import datetime, timedelta
import math
import aiosqlite
import discord
import memory
import vectors
from routing import keywords
from safeguards import safe_record, blocked, private_channel
from search_engine import clean_snippet, tokenize, user_can_read, search_messages

GROUPS = [
    "schedule schedules shifts shift availability rota coverage scheduling",
    "account accounts signup onboarding registration register creation create",
    "printer printing printers print jam",
    "troubleshoot troubleshooting problem problems issue issues error errors fix resolve",
    "procedure procedures guidelines instructions steps process",
    "network internet wifi wireless connectivity",
    "workstation workstations computer computers desktop desktops",
    "meeting meetings huddle",
]


def expand(terms):
    return list(
        dict.fromkeys(
            w
            for group in GROUPS
            if set(group.split()).intersection(terms)
            for w in group.split()
            if w not in terms
        )
    )[:12]


def visible(i):
    return {
        c.id
        for c in i.guild.text_channels
        if isinstance(c, discord.TextChannel)
        and not blocked(c.id, c.name)
        and i.guild.me
        and user_can_read(c, i.user)
        and user_can_read(c, i.guild.me)
    }


def message(r, terms):
    return dict(
        r,
        kind="message",
        created_at=datetime.fromisoformat(r["created_at"]),
        snippet=clean_snippet(r["content"], terms, max_length=430),
    )


def rank(rows, terms, extras, scores, limit):
    """Reward ordered phrases, rare terms, and independent semantic agreement."""
    docs = []
    counts = Counter()
    for r in rows:
        if not safe_record(r):
            continue
        body = r.get("filename") or r.get("snippet", "")
        tokens = tokenize(body)
        vocabulary = set(tokens)
        vocabulary.update(t[:-1] for t in tokens if t.endswith("s") and len(t) > 3)
        counts.update(vocabulary)
        docs.append((r, vocabulary, " " + " ".join(tokens) + " "))
    ranked = []
    for r, vocab, text in docs:
        exact = [
            t for t in terms if t in vocab or (t.endswith("s") and t[:-1] in vocab)
        ]
        indirect = set(extras).intersection(vocab)
        similarity = scores.get(r["message_id"], 0) if r["kind"] == "message" else 0
        phrase = sum(f" {a} {b} " in text for a, b in zip(terms, terms[1:]))
        if not exact and not indirect and similarity < 0.68:
            continue
        weight = sum(1 + math.log((len(docs) + 1) / (counts[t] + 1)) for t in exact)
        score = (
            weight
            + 2 * phrase
            + min(1.2, 0.55 * len(indirect))
            + max(0, similarity - 0.55) * 8
        )
        ranked.append((score, r))
    ranked.sort(key=lambda pair: (pair[0], pair[1]["created_at"]), reverse=True)
    result = []
    seen = set()
    for _, row in ranked:
        if row["message_id"] in seen:
            continue
        seen.add(row["message_id"])
        result.append(row)
        if len(result) >= limit:
            break
    return result


async def hybrid(i, question, terms, hints, rows, limit, *, local_only=False):
    channels = visible(i)
    if not channels:
        return []
    terms = keywords(" ".join(terms))
    extra = list(dict.fromkeys(expand(terms) + hints))[:18]
    model_channels = {
        cid
        for cid in channels
        if i.guild.get_channel(cid)
        and not private_channel(cid, i.guild.get_channel(cid).name)
    }
    scores = (
        {}
        if local_only
        or not model_channels
        or len(rows) >= limit
        and all(set(terms).issubset(tokenize(r["snippet"])) for r in rows[:limit])
        else await vectors.lookup(
            i.guild_id, model_channels, question + " " + " ".join(terms)
        )
    )
    rows = [r for r in rows if r["channel_id"] in channels]
    if extra and len([r for r in rows if safe_record(r)]) < limit:
        for start in range(0, len(extra), 10):
            rows += await search_messages(
                i.guild,
                i.user,
                " ".join(extra[start : start + 10]),
                limit=30,
                natural_language=True,
            )
    async with aiosqlite.connect(memory.DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        if scores:
            ids = ",".join("?" for _ in scores)
            found = await db.execute_fetchall(
                f"SELECT * FROM messages WHERE guild_id=? AND message_id IN ({ids})",
                (i.guild_id, *scores),
            )
            rows.extend(message(r, terms) for r in found if r["channel_id"] in channels)
        primary = rank(rows, terms, extra, scores, limit)
        if local_only or not primary or limit < 2:
            return primary
        seen = {r["message_id"] for r in primary}
        nearby = []
        for anchor in primary[:3]:
            date = anchor["created_at"]
            neighbours = await db.execute_fetchall(
                """SELECT * FROM messages
                WHERE guild_id=? AND channel_id=? AND message_id!=?
                AND created_at BETWEEN ? AND ?
                ORDER BY abs(julianday(created_at)-julianday(?)) LIMIT 2""",
                (
                    i.guild_id,
                    anchor["channel_id"],
                    anchor["message_id"],
                    (date - timedelta(minutes=4)).isoformat(),
                    (date + timedelta(minutes=4)).isoformat(),
                    date.isoformat(),
                ),
            )
            for n in neighbours:
                if n["message_id"] in seen:
                    continue
                row = message(n, terms)
                if not safe_record(row):
                    continue
                row["neighbour"] = True
                nearby.append(row)
                seen.add(n["message_id"])
        reserve = min(len(nearby), limit // 3)
        return (primary[: limit - reserve] + nearby)[:limit]
