from presentation import search_embed
from safeguards import unsafe, blocked, private_channel
from retrieval import visible
import os
from typing import Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from ai_answer import status
import assistant
from modes import AnswerChoice, PROMPT
from database import (
    init_database,
    counts,
    upsert_message,
    delete_indexed_message,
)
from indexer import bot_can_read, index_server_history, sync_missed_messages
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
    max_messages=150,
    allowed_mentions=discord.AllowedMentions.none(),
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

    if (message.author.bot or not isinstance(message.channel, discord.TextChannel)
            or not bot_can_read(message.channel)):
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

    if not isinstance(after.channel, discord.TextChannel) or not bot_can_read(after.channel):
        return
    await upsert_message(
        after,
        after.guild.id,
    )


@bot.event
async def on_raw_message_edit(payload):
    if payload.guild_id not in GUILD_IDS or payload.cached_message is not None:
        return
    if not {"content", "attachments"}.intersection(payload.data):
        return
    channel=bot.get_channel(payload.channel_id)
    if not isinstance(channel,discord.TextChannel) or not bot_can_read(channel):
        return
    # Do not retain an old version if Discord cannot provide the updated post.
    try:
        latest=await channel.fetch_message(payload.message_id)
    except discord.HTTPException:
        await delete_indexed_message(payload.message_id)
        return
    await upsert_message(latest,payload.guild_id)


@bot.event
async def on_raw_message_delete(payload):
    if payload.guild_id in GUILD_IDS:
        await delete_indexed_message(payload.message_id)


@bot.event
async def on_raw_bulk_message_delete(payload):
    if payload.guild_id in GUILD_IDS:
        await delete_indexed_message(*payload.message_ids)


@bot.tree.command(
    name="assistant_status",
    description="Show the assistant bot's index and AI status.",
)
async def assistant_status(
    interaction: discord.Interaction,
):
    if await reject_unconfigured_server(interaction):
        return

    await interaction.response.defer(ephemeral=True,thinking=True)
    messages,attachments=await counts(interaction.guild_id,visible(interaction))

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

    await interaction.followup.send(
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

    total_messages,total_attachments=await counts(interaction.guild_id,visible(interaction))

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
    results: app_commands.Range[int, 1, 10] = 3,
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

    if unsafe(query) or blocked(interaction.channel_id,getattr(interaction.channel,"name","")):
        await interaction.response.send_message("I can’t search for credentials. Ask an authorized administrator for access help.",ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True,thinking=True)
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
            title="No results",
            description="No visible matching posts. Try fewer words or a filename.",
            color=discord.Color.orange(),
        )

        await interaction.followup.send(
            embed=embed,
            ephemeral=True,
        )
        return

    try:
        current=await interaction.guild.fetch_member(interaction.user.id)
    except discord.HTTPException:
        current=None
    if not current or not assistant.access(interaction,matches,current):
        await interaction.followup.send("I couldn't reconfirm your permissions.",ephemeral=True)
        return
    if private_channel(interaction.channel_id,getattr(interaction.channel,"name","")):
        for match in matches:match["hide"]=True
    embed = search_embed(interaction.guild_id, query, matches)
    await interaction.followup.send(
        embed=embed,
        ephemeral=True,
    )


@bot.tree.command(name="forget", description="Clear your question context here.")
async def forget(interaction: discord.Interaction):
    if await reject_unconfigured_server(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    await assistant.forget(interaction)
    await interaction.followup.send("Your saved conversation and topics for this server were cleared. Indexed messages are unchanged.", ephemeral=True)


@bot.tree.command(
    name="ask",
    description="Chat, ask technical questions, or look up information from this server.",
)
@app_commands.describe(
    question="Ask normally, like: Where is the account creation audio?",
    sources="How many source items the assistant may use",
    mode="Leave blank for private buttons. Auto uses AI, archive skips all models.",
)
async def ask(
    interaction: discord.Interaction,
    question: str,
    sources: app_commands.Range[int, 2, 8] = 6,
    follow_up: bool = False,
    mode: Optional[Literal["auto", "archive", "general", "server"]] = None,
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

    if unsafe(question) or blocked(interaction.channel_id,getattr(interaction.channel,"name","")):
        await interaction.response.send_message("This channel or request is restricted. Please ask an administrator for access help.",ephemeral=True)
        return
    if mode is None:
        await interaction.response.send_message(
            PROMPT, ephemeral=True,
            view=AnswerChoice(interaction, question, follow_up, sources),
        )
        return

    await interaction.response.defer(
        ephemeral=True,
        thinking=True,
    )

    await assistant.respond(interaction, question, follow_up, sources, mode)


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
        print(f"Command failed ({type(error).__name__})")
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
