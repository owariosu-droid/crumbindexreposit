from safeguards import blocked
import discord

from database import (
    latest_indexed_time,
    message_row,
    attachment_rows,
    upsert_batches,
)


def bot_can_read(channel: discord.TextChannel) -> bool:
    me = channel.guild.me

    if me is None or blocked(channel.id,channel.name):
        return False

    perms = channel.permissions_for(me)

    return (
        perms.view_channel
        and perms.read_message_history
    )


async def index_channel(
    channel: discord.TextChannel,
    history_limit,
):
    if not bot_can_read(channel):
        return 0, 0

    message_count = 0
    attachment_count = 0

    message_batch = []
    attachment_batch = []

    async for message in channel.history(
        limit=history_limit,
        oldest_first=True,
    ):
        row = message_row(message)

        if row is not None:
            message_batch.append(row)
            message_count += 1

        rows = attachment_rows(message)

        if rows:
            attachment_batch.extend(rows)
            attachment_count += len(rows)

        if len(message_batch) + len(attachment_batch) >= 250:
            await upsert_batches(
                message_batch,
                attachment_batch,
            )
            message_batch.clear()
            attachment_batch.clear()

    if message_batch or attachment_batch:
        await upsert_batches(
            message_batch,
            attachment_batch,
        )

    return message_count, attachment_count


async def index_server_history(
    guild: discord.Guild,
    history_limit,
):
    processed_messages = 0
    processed_attachments = 0
    scanned = 0
    skipped = 0

    for channel in guild.text_channels:
        if not bot_can_read(channel):
            skipped += 1
            continue

        try:
            message_count, attachment_count = await index_channel(
                channel,
                history_limit,
            )

            processed_messages += message_count
            processed_attachments += attachment_count
            scanned += 1

        except (
            discord.Forbidden,
            discord.HTTPException,
        ) as error:
            skipped += 1
            print(
                f"Could not index #{channel.name}: "
                f"{error}"
            )

    return (
        processed_messages,
        processed_attachments,
        scanned,
        skipped,
    )


async def sync_missed_messages(
    bot,
    guild_id: int,
):
    guild = bot.get_guild(guild_id)

    if guild is None:
        return

    for channel in guild.text_channels:
        if not bot_can_read(channel):
            continue

        latest = await latest_indexed_time(channel.id)

        if latest is None:
            continue

        message_batch = []
        attachment_batch = []

        try:
            async for message in channel.history(
                after=latest,
                oldest_first=True,
                limit=None,
            ):
                row = message_row(message)

                if row is not None:
                    message_batch.append(row)

                rows = attachment_rows(message)

                if rows:
                    attachment_batch.extend(rows)

                if len(message_batch) + len(attachment_batch) >= 250:
                    await upsert_batches(
                        message_batch,
                        attachment_batch,
                    )
                    message_batch.clear()
                    attachment_batch.clear()

            if message_batch or attachment_batch:
                await upsert_batches(
                    message_batch,
                    attachment_batch,
                )

        except (
            discord.Forbidden,
            discord.HTTPException,
        ) as error:
            print(
                f"Could not sync #{channel.name}: "
                f"{error}"
            )
