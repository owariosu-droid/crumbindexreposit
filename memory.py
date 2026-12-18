from safeguards import blocked, unsafe

"""Local topic memory and author-specific timeline retrieval."""

import re
import json
from datetime import datetime
import aiosqlite
import discord
from database import DATABASE_PATH
from routing import keywords
from search_engine import extract_search_terms, STOP_WORDS, user_can_read, tokenize

DDL = """CREATE TABLE IF NOT EXISTS crumb_context(
guild INTEGER, member INTEGER, state TEXT, PRIMARY KEY(guild,member))"""
SHIFT = re.compile(
    r"\b(?:[01]?\d|2[0-3])(?::[0-5]\d)?\s*(?:[ap]\.?m\.?)?\s*(?:-|–|—|to|until)\s*(?:[01]?\d|2[0-3])(?::[0-5]\d)?\s*(?:[ap]\.?m\.?)?\b",
    re.I,
)
DAY = re.compile(
    r"\b(?:mon|tue|wed|thu|fri|sat|sun|weekday|weekend|daily|m-f|mwf)", re.I
)
LABEL = re.compile(
    r"\b(?:schedules?|shifts?|availability|rota|work(?:ing)?|hours|available|free|off duty)\b",
    re.I,
)
SCHEDULE = re.compile(
    r"\b(?:schedules?|shifts?|availability|rota|work(?:ing)? hours)\b", re.I
)


async def context(key, state=None):
    async with aiosqlite.connect(DATABASE_PATH, timeout=15) as db:
        await db.execute(DDL)
        if state is None:
            rows = await db.execute_fetchall(
                "SELECT state FROM crumb_context WHERE guild=? AND member=?", key
            )
            return json.loads(rows[0][0]) if rows else {}
        if state:
            await db.execute(
                "INSERT OR REPLACE INTO crumb_context VALUES (?,?,?)",
                (*key, json.dumps(state)),
            )
        else:
            await db.execute(
                "DELETE FROM crumb_context WHERE guild=? AND member=?", key
            )
        await db.commit()


def schedule_post(text, channel):
    if "?" in text and len(text.splitlines()) == 1:
        return False
    if re.search(
        r"\b(?:your|his|her|their|team) (?:schedule|shift|hours)\b", text, re.I
    ):
        return False
    signal = LABEL.search(text) or SCHEDULE.search(channel)
    return bool(
        (
            SHIFT.search(text)
            and (signal or DAY.search(text) or SHIFT.fullmatch(text.strip()))
        )
        or (
            signal
            and (
                DAY.search(text)
                or re.search(
                    r"\b(?:mornings?|evenings?|nights?|noon|midnight|\d{1,2}\s*[ap]m)\b",
                    text,
                    re.I,
                )
            )
        )
    )


async def timeline(i, topic, terms, offset, count):
    visible = {
        c.id: c
        for c in i.guild.text_channels
        if i.guild.me
        and not blocked(c.id, c.name)
        and user_can_read(c, i.user)
        and user_can_read(c, i.guild.me)
    }
    results = []
    last = None
    async with aiosqlite.connect(DATABASE_PATH, timeout=15) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT channel_id,content,created_at,message_id FROM messages
          WHERE guild_id=? AND author_id=? ORDER BY created_at DESC,message_id DESC""",
            (i.guild_id, i.user.id),
        ) as rows:
            async for row in rows:
                channel = visible.get(row["channel_id"])
                if not channel:
                    continue
                text = row["content"]
                if unsafe(text):
                    continue
                if topic == "schedule":
                    if not schedule_post(text, channel.name):
                        continue
                elif not set(terms).issubset(tokenize(text)):
                    continue
                norm = " ".join(text.lower().split())
                if norm == last:
                    continue
                last = norm
                if offset:
                    offset -= 1
                    continue
                results.append(
                    dict(
                        kind="message",
                        message_id=row["message_id"],
                        channel_id=channel.id,
                        snippet=text,
                        channel_name=channel.name,
                        created_at=datetime.fromisoformat(row["created_at"]),
                        jump_url=f"https://discord.com/channels/{i.guild_id}/{channel.id}/{row['message_id']}",
                    )
                )
                if len(results) >= count:
                    break
    return results


async def resolve(i, question, follow, limit, search, *, previous_state=None):
    key = i.guild_id, i.user.id
    old = dict(await context(key) if previous_state is None else previous_state)
    old.pop("turns", None)
    q = question.lower()
    previous = re.search(r"\b(previous|prior|old|before|earlier|older)\b", q)
    history = re.search(r"\b(all|history|every|list|timeline)\b", q)
    more = re.fullmatch(r"(?:show (?:me )?)?(?:more|older|next page)[?.! ]*", q.strip())
    terms = [
        t[:64]
        for t in extract_search_terms(q)
        if t not in STOP_WORDS
        and t
        not in "my mine change changed changing want need earlier before previous prior old older latest current most recent one ones again all history list every show more then back next page wrote post posted".split()
    ]
    auto = (
        more
        or not terms
        or re.search(r"\b(it|that one|those|them|these|same topic)\b", q)
    )
    recent = old.pop("recent", [])
    if old.get("topic"):
        recent = [old] + recent

    def saved(**state):
        state["recent"] = [
            r
            for r in recent
            if (r["topic"], r["terms"]) != (state["topic"], state["terms"])
        ][:9]
        return state

    if re.search(r"\bback to\b", q):
        hit = next((r for r in recent if set(terms).intersection(r["terms"])), None)
        if not hit:
            return None, [], "No saved topic matched. Ask a full question."
        topic, terms = hit["topic"], hit["terms"]
    elif SCHEDULE.search(q) and (
        re.search(r"\b(my|mine|i|me)\b", q)
        or previous
        or (old.get("topic") == "schedule" and history)
    ):
        topic, terms = "schedule", ["schedule"]
    elif (
        follow
        or (auto and not terms)
        or (auto and old.get("topic") and previous_state is None)
    ):
        if not old.get("topic"):
            return None, [], "Ask a full question first so I know which topic to use."
        topic, terms = old["topic"], old["terms"]
        if topic == "server" and follow and not auto:
            terms = list(
                dict.fromkeys(
                    terms
                    + keywords(
                        " ".join(
                            [t for t in extract_search_terms(q) if t not in STOP_WORDS]
                        )
                    )
                )
            )[:12]
    else:
        topic = (
            "personal"
            if re.search(r"\b(my|mine|i wrote|i posted|did i|i said)\b", q)
            else "server"
        )
    if topic == "server":
        terms = keywords(" ".join(terms))
        if not terms:
            return None, [], "Which topic should I look up?"

        rows = await search(
            guild=i.guild,
            member=i.user,
            query=" ".join(terms),
            limit=limit * 5,
            natural_language=True,
        )
        return saved(topic=topic, terms=terms), rows, "Local server matches"
    label = (
        "schedule posts"
        if topic == "schedule"
        else "posts about " + " ".join(terms)[:90]
    )
    offset = 0
    if more:
        offset = old.get("next", 0)
    elif previous and not history:
        offset = (
            old.get("offset", 0) + 1
            if (auto or follow) and old.get("topic") == topic
            else 1
        )
    elif follow and not history:
        offset = old.get("offset", 0)
    size = limit if history or more else 1
    if follow and not (history or previous or more):
        size = min(limit, max(1, old.get("next", 0) - offset))
    rows = await timeline(i, topic, terms, offset, size)
    title = f"Your {label} • newest first"
    if size == 1:
        title = f"Your {label} • " + (
            "latest match" if not offset else f"match #{offset+1} from newest"
        )
    if not rows and offset == 1 and previous and not more and not auto:
        rows = await timeline(i, topic, terms, 0, 1)
        offset = 0
        title = "Only one match • no earlier post confirmed"
    if not rows and offset:
        title = f"No further matching {label} found. Try “show all my {label}”."
    return (
        saved(topic=topic, terms=terms, offset=offset, next=offset + len(rows)),
        rows,
        title,
    )
