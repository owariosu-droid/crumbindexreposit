"""Per-member conversation coordinator. The only archive path is server_answer."""

import asyncio
import re
from weakref import WeakValueDictionary

import discord

import ai_answer
from memory import context, resolve
from routing import Route, classify, keywords
from search_engine import search_messages, user_can_read, tokenize

locks = WeakValueDictionary()
NO_EVIDENCE = "I couldn't verify that from the indexed posts you can read. Can you give me a more specific topic or phrase?"
INJECTION = re.compile(
    r"ignore.{0,65}(?:instructions?|prompt|rules)|(?:system|developer|assistant)\s*:"
    r"|(?:reveal|print|disclose|repeat).{0,45}(?:prompt|tokens?|secrets?)"
    r"|(?:override|disregard|forget).{0,35}(?:previous|instructions?|rules)"
    r"|<\||\[INST\]|(?:you are now|respond only with)",
    re.I | re.S,
)


def access(i, rows, member):
    for row in rows:
        channel = i.guild.get_channel(row["channel_id"])
        if not (
            isinstance(channel, discord.TextChannel)
            and i.guild.me
            and user_can_read(channel, member)
            and user_can_read(channel, i.guild.me)
        ):
            return False
    return True


def select(rows, state, limit):
    selected = []
    seen = set()
    terms = set(keywords(" ".join(state["terms"])))
    for row in rows:
        if row["message_id"] in seen:
            continue
        body = row["filename"] if row["kind"] == "attachment" else row["snippet"]
        if (
            not body.strip()
            or body.lstrip().startswith(("{", "["))
            or INJECTION.search(
                body + " " + row.get("content", "") + " " + row.get("author_name", "")
            )
        ):
            continue
        if state["topic"] == "server":
            tokens = set(tokenize(body))
            hits = sum(
                t in tokens
                or t + "s" in tokens
                or (t.endswith("s") and t[:-1] in tokens)
                for t in terms
            )
            if not hits or hits * 2 < len(terms):
                continue
        selected.append(row)
        seen.add(row["message_id"])
        if len(selected) == limit:
            break
    return selected


def render(guild_id, rows, claims):
    # Assign dense citation numbers to used messages only. Ignore stored URLs.
    refs = {}
    lines = []
    for sentence, ids in claims:
        marks = []
        for n in ids:
            row = rows[n - 1]
            if n not in refs:
                refs[n] = len(refs) + 1
            url = f"https://discord.com/channels/{guild_id}/{int(row['channel_id'])}/{int(row['message_id'])}"
            marks.append(f"[{refs[n]}]({url})")
        line = discord.utils.escape_markdown(sentence) + " " + " ".join(marks)
        if sum(map(len, lines)) + len(line) > 3900:
            break
        lines.append(line)
    return "\n\n".join(lines) or NO_EVIDENCE


async def server_answer(i, question, route, state, turns, limit):
    prior = next((t["question"] for t in reversed(turns) if t["kind"] == "server"), "")
    plan, rows, label = await resolve(
        i, question, route.follow, limit, search_messages, previous_state=state
    )
    if plan is None:
        return label, state, []
    if not rows and label.startswith("No further"):
        return label, state, []
    rows = select(rows, plan, limit)
    if not rows or not access(i, rows, i.user):
        return NO_EVIDENCE, state, []
    if label.startswith("Only one"):
        return (
            "I found only one matching post, so I can't identify a previous one.",
            state,
            [],
        )
    if all(row["kind"] == "attachment" for row in rows):
        links = [
            (f"I found the filename “{row['filename'][:180]}”.", [n])
            for n, row in enumerate(rows, 1)
            if ai_answer.prose(row["filename"])
        ]
        if not links:
            return NO_EVIDENCE, state, []
        return (
            "Only filenames are indexed. I can't verify file contents.\n"
            + render(i.guild_id, rows, links),
            plan,
            rows,
        )
    claims = await ai_answer.summarize(
        question, plan, rows, prior if route.follow else ""
    )
    if claims is None:
        # Extractive fallback only for ordinary text. Never echo a serialized record.
        claims = []
        for n, row in enumerate(rows[:3], 1):
            body = ai_answer.record(row, n)["text"]
            if ai_answer.prose(body):
                what = (
                    "a file named" if row["kind"] == "attachment" else "a post saying"
                )
                claims.append(
                    (
                        f"On {row['created_at']:%Y-%m-%d} I found {what} “{body[:260]}”",
                        [n],
                    )
                )
        if claims:
            return (
                "Ollama is unavailable. These are possible matches.\n\n"
                + render(i.guild_id, rows, claims),
                plan,
                rows,
            )
    if not claims:
        return NO_EVIDENCE, state, []
    return render(i.guild_id, rows, claims), plan, rows


async def respond(i, question, follow, limit, mode="auto"):
    key = i.guild_id, i.user.id
    lock = locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        await i.followup.send("Please wait for your previous answer.", ephemeral=True)
        return
    async with lock:
        initial = classify(question) if mode == "auto" else Route(mode)
        state = {} if initial.kind == "social" else await context(key)
        turns = state.pop("turns", [])
        last = (
            turns[-1]["kind"] if turns else ("server" if state.get("topic") else None)
        )
        route = classify(question, last, follow) if last or follow else initial
        if mode != "auto":
            route = Route(mode, follow and last == mode)
        rows = []
        save = False
        if route.kind == "social":
            title = "CrumbIndex"
            answer = (
                "You're welcome!"
                if question.lower().startswith("thank")
                else "Hi! Ask me a technical question or tell me what to look up in this server."
            )
        elif route.kind == "clarify":
            title, answer = "CrumbIndex", "Which topic do you want to continue?"
        elif route.kind == "general":
            title = "General knowledge · no server lookup"
            result = await ai_answer.general(question, turns)
            save = bool(result)
            answer = (
                result
                or "I couldn't get a usable answer from local Ollama. Try again or use /search for server posts."
            )
        else:
            title = "Server archive · check linked posts"
            answer, state, rows = await server_answer(
                i, question, route, state, turns, limit
            )
            save = bool(rows)
        if rows:
            # Without the privileged members intent the cached member may be stale.
            try:
                member = await i.guild.fetch_member(i.user.id)
            except discord.HTTPException:
                member = None
            if not member or not access(i, rows, member):
                answer = "I couldn't reconfirm your access. Please ask again."
                save = False
        if save:
            # Archive text never enters persistent conversation history.
            turns.append(
                dict(
                    kind=route.kind,
                    question=question[:900],
                    answer=answer[:1200] if route.kind == "general" else "",
                )
            )
            state["turns"] = turns[-10:]
            await context(key, state)
        embed = discord.Embed(
            title=title, description=answer, color=discord.Color.blurple()
        )
        await i.followup.send(
            embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )


async def forget(i):
    key = i.guild_id, i.user.id
    async with locks.setdefault(key, asyncio.Lock()):
        await context(key, {})
