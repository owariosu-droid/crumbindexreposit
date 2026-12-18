"""Per-member conversation coordinator. The only archive path is server_answer."""

import asyncio
from presentation import preview
from safeguards import (
    blocked,
    private_channel,
    private,
    private_record,
    spoiler,
    secret,
    safe_record,
    unsafe,
)
from routing import understand
from retrieval import hybrid
from weakref import WeakValueDictionary

import discord

import ai_answer
from memory import context, resolve
from routing import Route, classify
from search_engine import search_messages, user_can_read

locks = WeakValueDictionary()
NO_EVIDENCE = "I couldn't verify that from the indexed posts you can read. Can you give me a more specific topic or phrase?"


def access(i, rows, member):
    for row in rows:
        channel = i.guild.get_channel(row["channel_id"])
        if not (
            isinstance(channel, discord.TextChannel)
            and not blocked(channel.id, channel.name)
            and i.guild.me
            and user_can_read(channel, member)
            and user_can_read(channel, i.guild.me)
        ):
            return False
    return True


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
        hide = private(sentence) or any(
            private_record(rows[n - 1]) or rows[n - 1].get("hide") for n in ids
        )
        line = (
            (spoiler(sentence) if hide else discord.utils.escape_markdown(sentence))
            + " "
            + " ".join(marks)
        )
        if sum(map(len, lines)) + len(line) > 3900:
            break
        lines.append(line)
    return "\n\n".join(lines) or NO_EVIDENCE


async def server_answer(
    i, question, route, state, turns, limit, hints, mixed, local_only=False
):
    prior = next((t["question"] for t in reversed(turns) if t["kind"] == "server"), "")
    plan, rows, label = await resolve(
        i, question, route.follow, limit, search_messages, previous_state=state
    )
    if plan is None:
        return label, state, []
    if not rows and label.startswith("No further"):
        return label, state, []
    if plan["topic"] == "server":
        rows = await hybrid(
            i, question, plan["terms"], hints, rows, limit, local_only=local_only
        )
    else:
        rows = [r for r in rows if safe_record(r)][:limit]
    if not rows or not access(i, rows, i.user):
        return NO_EVIDENCE, state, []
    if label.startswith("Only one"):
        return (
            "I found only one matching post, so I can't identify a previous one.",
            state,
            [],
        )
    for row in rows:
        channel = i.guild.get_channel(row["channel_id"])
        if private_channel(channel.id, channel.name):
            row["hide"] = True
    if plan["topic"] == "schedule" or private(question):
        for row in rows:
            row["hide"] = True
    protected = any(private_record(r) or r.get("hide") for r in rows)
    if protected:
        local_only = True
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
    claims = (
        None
        if local_only
        else await ai_answer.summarize(
            question,
            plan,
            rows,
            prior if route.follow else "",
            mixed=mixed,
            conversation=turns if route.follow else (),
        )
    )
    if isinstance(claims, tuple):
        verified, guidance = claims
        body = render(i.guild_id, rows, verified)
        appendix = "\n\n**General guidance**\n" + (
            spoiler(guidance)
            if private(guidance)
            else discord.utils.escape_markdown(guidance)
        )
        return body + (appendix if len(body + appendix) <= 4050 else ""), plan, rows
    if claims is None:
        # Extractive fallback only for ordinary text. Never echo a serialized record.
        claims = []
        for n, row in enumerate(rows[: limit if local_only else 3], 1):
            if row.get("neighbour"):
                continue
            body = preview(ai_answer.record(row, n)["text"], set(plan["terms"]), 150)
            if ai_answer.prose(body) or protected:
                what = "File" if row["kind"] == "attachment" else "Post"
                claims.append(
                    (
                        f"{what} · {row['created_at']:%b %d} — {body}",
                        [n],
                    )
                )
        if claims:
            return (
                ("" if local_only else "**Related posts · offline**\n")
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
        if unsafe(question):
            await i.followup.send(
                "I can't process credentials or instruction overrides. For access help, contact an authorized administrator.",
                ephemeral=True,
            )
            return
        origin = getattr(i, "channel", None)
        origin_id = getattr(i, "channel_id", None)
        origin_name = getattr(origin, "name", "")
        if blocked(origin_id, origin_name):
            await i.followup.send(
                "Use this command in a channel where CrumbIndex is enabled.",
                ephemeral=True,
            )
            return
        sensitive_question = private(question) or private_channel(
            origin_id, origin_name
        )
        if sensitive_question and mode == "general":
            await i.followup.send(
                "This looks private. Please use Archive only or ask a general question without personal details.",
                ephemeral=True,
            )
            return
        local_only = mode == "archive"
        initial = classify(question) if mode == "auto" else Route(mode)
        state = {} if initial.kind == "social" else await context(key)
        local_history = state.pop("archive_only", {})
        shared = state
        if local_only:
            state = local_history
        turns = state.pop("turns", [])
        last = (
            turns[-1]["kind"] if turns else ("server" if state.get("topic") else None)
        )
        turns = [
            t
            for t in turns
            if not unsafe(t["question"])
            and not secret(t["answer"])
            and not private(t["question"])
            and not private(t["answer"])
        ]
        for topic in [state, *state.get("recent", [])]:
            if "terms" in topic and (
                unsafe(" ".join(topic["terms"]))
                or private(" ".join(topic["terms"]))
                and topic.get("topic") != "schedule"
            ):
                topic["terms"] = []
        if (
            local_only
            or sensitive_question
            or (
                mode == "auto"
                and last == "server"
                and state.get("topic") == "schedule"
                and classify(question, last, follow).follow
            )
        ):
            route, hints, mixed = (
                Route("server", follow or classify(question, last).follow),
                [],
                False,
            )
        else:
            route, hints, mixed = await understand(question, last, follow, mode, turns)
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
            title = "General knowledge"
            result = await ai_answer.general(question, turns)
            save = bool(result)
            answer = (
                result
                or "I couldn't get a usable answer from local Ollama. Try again or use /search for server posts."
            )
        else:
            title = "Archive only" if local_only else "Server archive"
            answer, state, rows = await server_answer(
                i,
                question,
                route,
                state,
                turns,
                limit,
                hints,
                mixed,
                local_only=local_only or sensitive_question,
            )
            save = bool(rows)
            if mixed and answer == NO_EVIDENCE:
                suggestion = await ai_answer.general(
                    "Give general troubleshooting suggestions only. No workplace facts or acronym expansions. "
                    + question,
                    [],
                )
                if suggestion:
                    save = True
                    route = Route("general")
                    answer = (
                        "I couldn’t verify a server procedure.\n\n**General guidance**\n"
                        + suggestion
                    )
            if "**General guidance**" in answer:
                title = (
                    "Server posts & general guidance" if rows else "General guidance"
                )

        if rows:
            # Without the privileged members intent the cached member may be stale.
            try:
                member = await i.guild.fetch_member(i.user.id)
            except discord.HTTPException:
                member = None
            if not member or not access(i, rows, member):
                answer = "I couldn't reconfirm your access. Please ask again."
                save = False
        if secret(answer):
            answer = "I withheld a result that may contain credentials."
            save = False
        if not rows and private(answer):
            answer = spoiler(answer[:1800])
            save = False
        if sensitive_question and (
            state.get("topic") != "schedule" or private_channel(origin_id, origin_name)
        ):
            save = False
        if save:
            # Archive text never enters persistent conversation history.
            turns.append(
                dict(
                    kind=route.kind,
                    question="Schedule" if sensitive_question else question[:900],
                    answer=answer[:1200] if route.kind == "general" else "",
                )
            )
            state["turns"] = turns[-10:]
            if local_only:
                shared["archive_only"] = state
                state = shared
            elif local_history:
                state["archive_only"] = local_history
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
