import os
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from ai_answer import status, summarize
from memory import context, resolve
from database import (
    init_database,
    indexed_message_count,
    indexed_attachment_count,
    upsert_message,
    delete_indexed_message,
)
from indexer import index_server_history, sync_missed_messages
from search_engine import search_messages


load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")


def load_guild_ids() -> set[int]:
    raw = os.getenv("GUILD_IDS", "").strip()

    if not raw:
        raw = os.getenv("GUILD_ID", "").strip()

    guild_ids = set()

    for item in raw.split(","):
        item = item.strip()

        if not item:
            continue

        try:
            guild_ids.add(int(item))
        except ValueError:
            raise RuntimeError(
                f"Invalid guild ID in .env: {item!r}. "
                "Guild IDs must contain digits only."
            )

    return guild_ids


GUILD_IDS = load_guild_ids()

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing from .env")

if not GUILD_IDS:
    raise RuntimeError(
        "GUILD_IDS is missing or invalid in .env.\n"
        "Example:\n"
        "GUILD_IDS=123456789012345678,987654321098765432"
    )


intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True


class WorkAssistantBot(commands.Bot):
    async def setup_hook(self):
        await init_database()

        for guild_id in GUILD_IDS:
            guild_object = discord.Object(id=guild_id)
            self.tree.copy_global_to(guild=guild_object)

            try:
                await self.tree.sync(guild=guild_object)
                print(f"Slash commands synced to guild {guild_id}")
            except discord.Forbidden:
                print(
                    f"WARNING: Could not sync commands to guild {guild_id}. "
                    "Make sure the bot is installed in that server."
                )
            except discord.HTTPException as error:
                print(
                    f"WARNING: Could not sync commands to guild {guild_id}: "
                    f"{error}"
                )


bot = WorkAssistantBot(
    command_prefix="!",
    intents=intents,
)

_first_ready = True


def user_can_read(
    channel: discord.TextChannel,
    member: discord.Member,
) -> bool:
    perms = channel.permissions_for(member)

    return (
        perms.view_channel
        and perms.read_message_history
    )


async def reject_unconfigured_server(
    interaction: discord.Interaction,
) -> bool:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command only works inside a configured Discord server.",
            ephemeral=True,
        )
        return True

    if interaction.guild.id not in GUILD_IDS:
        await interaction.response.send_message(
            "This server is not enabled for this assistant.",
            ephemeral=True,
        )
        return True

    return False


@bot.event
async def on_ready():
    global _first_ready

    print("--------------------------------")
    print(f"Logged in as: {bot.user}")
    print("Configured servers:")

    for guild_id in sorted(GUILD_IDS):
        guild = bot.get_guild(guild_id)

        if guild:
            print(f"  - {guild.name} ({guild_id})")
        else:
            print(f"  - {guild_id} (bot not currently in this server)")

    print("Local archive mode")
    print("--------------------------------")

    if _first_ready:
        _first_ready = False

        for guild_id in GUILD_IDS:
            try:
                await sync_missed_messages(
                    bot,
                    guild_id,
                )
                print(
                    f"Incremental sync complete for guild {guild_id}."
                )
            except Exception as error:
                print(
                    f"Incremental sync failed for guild {guild_id}: "
                    f"{error}"
                )


@bot.event
async def on_message(message: discord.Message):
    if message.guild is None:
        return

    if message.guild.id not in GUILD_IDS:
        return

    await upsert_message(
        message,
        message.guild.id,
    )


@bot.event
async def on_message_edit(
    before: discord.Message,
    after: discord.Message,
):
    if after.guild is None:
        return

    if after.guild.id not in GUILD_IDS:
        return

    await upsert_message(
        after,
        after.guild.id,
    )


@bot.event
async def on_message_delete(
    message: discord.Message,
):
    if message.guild is None:
        return

    if message.guild.id not in GUILD_IDS:
        return

    await delete_indexed_message(
        message.id
    )


@bot.tree.command(
    name="assistant_status",
    description="Show the assistant bot's index and AI status.",
)
async def assistant_status(
    interaction: discord.Interaction,
):
    if await reject_unconfigured_server(interaction):
        return

    messages = await indexed_message_count()
    attachments = await indexed_attachment_count()

    embed = discord.Embed(
        title="🍞 Crumbindex",
        description="Assistant is online.",
        color=discord.Color.green(),
    )

    embed.add_field(
        name="Indexed messages",
        value=f"{messages:,}",
        inline=True,
    )

    embed.add_field(
        name="Indexed files",
        value=f"{attachments:,}",
        inline=True,
    )

    embed.add_field(
        name="AI answers",
        value=await status(),
        inline=True,
    )

    embed.set_footer(
        text=(
            "Files currently mean filename/type metadata only. "
            "File contents are not transcribed or OCR'd yet."
        )
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True,
    )


@bot.tree.command(
    name="index_server",
    description="Index previous messages and attachment filenames.",
)
@app_commands.describe(
    history_limit="Messages per channel. Use 0 for all available history."
)
@app_commands.checks.has_permissions(manage_guild=True)
async def index_server(
    interaction: discord.Interaction,
    history_limit: app_commands.Range[int, 0, 100000] = 5000,
):
    if await reject_unconfigured_server(interaction):
        return

    await interaction.response.defer(
        ephemeral=True,
        thinking=True,
    )

    limit = None if history_limit == 0 else history_limit

    (
        processed_messages,
        processed_attachments,
        scanned,
        skipped,
    ) = await index_server_history(
        interaction.guild,
        limit,
    )

    total_messages = await indexed_message_count()
    total_attachments = await indexed_attachment_count()

    embed = discord.Embed(
        title="📚 Index Complete",
        description=(
            f"Processed **{processed_messages:,}** text messages and "
            f"**{processed_attachments:,}** attachments from "
            f"**{interaction.guild.name}**."
        ),
        color=discord.Color.green(),
    )

    embed.add_field(
        name="Database messages",
        value=f"{total_messages:,}",
        inline=True,
    )

    embed.add_field(
        name="Database files",
        value=f"{total_attachments:,}",
        inline=True,
    )

    embed.add_field(
        name="Channels scanned",
        value=str(scanned),
        inline=True,
    )

    embed.add_field(
        name="Channels skipped",
        value=str(skipped),
        inline=True,
    )

    embed.set_footer(
        text=(
            "Historical attachment filenames are added during this scan. "
            "New attachments are indexed automatically."
        )
    )

    await interaction.followup.send(
        embed=embed,
        ephemeral=True,
    )


@bot.tree.command(
    name="search",
    description="Search messages and attachment filenames in this server.",
)
@app_commands.describe(
    query="Words, phrase, or filename to search for",
    results="Maximum number of results",
    channel="Optional channel filter",
    author="Optional author filter",
)
async def search(
    interaction: discord.Interaction,
    query: str,
    results: app_commands.Range[int, 1, 10] = 5,
    channel: Optional[discord.TextChannel] = None,
    author: Optional[discord.Member] = None,
):
    if await reject_unconfigured_server(interaction):
        return

    if not isinstance(
        interaction.user,
        discord.Member,
    ):
        await interaction.response.send_message(
            "I couldn't resolve your server permissions.",
            ephemeral=True,
        )
        return

    if channel is not None:
        if channel.guild.id != interaction.guild.id:
            await interaction.response.send_message(
                "That channel is not part of this server.",
                ephemeral=True,
            )
            return

        if not user_can_read(
            channel,
            interaction.user,
        ):
            await interaction.response.send_message(
                "You don't have permission to search that channel.",
                ephemeral=True,
            )
            return

    matches = await search_messages(
        guild=interaction.guild,
        member=interaction.user,
        query=query,
        limit=results,
        channel_id=channel.id if channel else None,
        author_id=author.id if author else None,
        natural_language=False,
    )

    if not matches:
        embed = discord.Embed(
            title="🔎 No Results",
            description=(
                f'I couldn\'t find anything visible to you for '
                f'**"{query}"** in **{interaction.guild.name}**.'
            ),
            color=discord.Color.orange(),
        )

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title=f'🔎 Search • "{query}"',
        description=(
            f"Showing **{len(matches)}** best match(es) from "
            f"**{interaction.guild.name}**."
        ),
        color=discord.Color.blurple(),
    )

    for i, match in enumerate(matches, start=1):
        if match["kind"] == "attachment":
            value = (
                f"{match['icon']} **{discord.utils.escape_markdown(match['filename'])}**\n"
                f"Uploaded by **{discord.utils.escape_markdown(match['author_name'])}** • "
                f"<t:{match['timestamp']}:f>\n"
                f"[Jump to message]({match['jump_url']})"
            )

            field_name = (
                f"{i}. {match['icon']} File • #{match['channel_name']}"
            )
        else:
            value = (
                f"{discord.utils.escape_markdown(match['snippet'])}\n"
                f"**When:** <t:{match['timestamp']}:f> • "
                f"[Jump to message]({match['jump_url']})"
            )

            field_name = (
                f"{i}. 💬 #{match['channel_name']} • {match['author_name']}"
            )

        embed.add_field(
            name=field_name[:256],
            value=value[:1024],
            inline=False,
        )

    embed.set_footer(
        text=(
            "File searches currently use filenames and file types, "
            "not the contents inside the files."
        )
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True,
    )


@bot.tree.command(name="forget", description="Clear your question context here.")
async def forget(interaction: discord.Interaction):
    await context((interaction.guild_id, interaction.user.id), {})
    await interaction.response.send_message("Your saved topics for this server were cleared. Indexed messages are unchanged.", ephemeral=True)


@bot.tree.command(
    name="ask",
    description="Ask a question using messages and file metadata from this server.",
)
@app_commands.describe(
    question="Ask normally, like: Where is the account creation audio?",
    sources="How many source items the assistant may use",
)
async def ask(
    interaction: discord.Interaction,
    question: str,
    sources: app_commands.Range[int, 2, 8] = 6,
    follow_up: bool = False,
):
    if await reject_unconfigured_server(interaction):
        return

    if not isinstance(
        interaction.user,
        discord.Member,
    ):
        await interaction.response.send_message(
            "I couldn't resolve your server permissions.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(
        ephemeral=True,
        thinking=True,
    )

    state, matches, title = await resolve(interaction, question, follow_up, sources, search_messages)
    if not matches:
        await interaction.followup.send(
            title if state is None or title.startswith("No further") else
            "No matching indexed posts found in channels you can read. Try fewer keywords.",
            ephemeral=True)
        return
    await context((interaction.guild_id, interaction.user.id), state)
    summary = await summarize(question, state, matches)
    # Permissions can change while a slow local model is running.
    member = interaction.guild.get_member(interaction.user.id) or interaction.user
    for match in matches:
        channel = interaction.guild.get_channel(match["channel_id"])
        if not channel or not user_can_read(channel, member) or not user_can_read(channel, interaction.guild.me):
            await interaction.followup.send("Access changed. Please ask again.", ephemeral=True)
            return
    embed = discord.Embed(title="🍞 " + title[:245], color=discord.Color.blurple())
    embed.description = ("**Local Ollama summary • check sources**\n" +
                         discord.utils.escape_markdown(summary)[:780] if summary else
                         "Local excerpts • no AI summary available")
    for n, m in enumerate(matches[:8], 1):
        text = ("Filename only • " + m["filename"] if m["kind"] == "attachment"
                else m["snippet"])
        embed.add_field(name=f"[{n}] {m['created_at']:%Y-%m-%d} • #{m['channel_name'][:42]}",
                        value=discord.utils.escape_markdown(text)[:420] +
                              f" [Jump]({m['jump_url']})", inline=False)
    embed.set_footer(text="Post dates • Verify with Jump. Try ‘before that’, ‘show all’ or ‘back to [topic]’. /forget clears saved topics.")
    await interaction.followup.send(
        embed=embed,
        ephemeral=True,
    )


@bot.tree.error
async def app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
):
    if isinstance(
        error,
        app_commands.MissingPermissions,
    ):
        message = (
            "You need the **Manage Server** permission "
            "to run that command."
        )
    else:
        print(f"Command error: {error}")
        message = (
            "Something went wrong while running that command."
        )

    if interaction.response.is_done():
        await interaction.followup.send(
            message,
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            message,
            ephemeral=True,
        )


if __name__ == "__main__":
    bot.run(TOKEN)
