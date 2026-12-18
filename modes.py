"""Short-lived, single-use private selection for Discord /ask."""

import discord
import assistant

PROMPT = (
    "**How should I answer?**\n"
    "**AI + archive** · Use Ollama and check relevant server posts.\n"
    "**Archive only** · Search locally without sending this question to AI."
)


class AnswerChoice(discord.ui.View):
    def __init__(self, origin, question, follow, limit):
        super().__init__(timeout=90)
        self.origin = origin
        self.owner = (origin.guild_id, origin.channel_id, origin.user.id)
        self.question = question
        self.follow = follow
        self.limit = limit
        self.used = False

    async def on_timeout(self):
        if self.used:
            return
        self.used = True
        self.question = None
        try:
            await self.origin.edit_original_response(
                content="Choice expired. Run /ask again.", view=None
            )
        except discord.HTTPException:
            pass

    async def choose(self, i, mode):
        if (
            self.used
            or not isinstance(i.user, discord.Member)
            or (i.guild_id, i.channel_id, i.user.id) != self.owner
        ):
            await i.response.send_message(
                "This request is no longer available to you.", ephemeral=True
            )
            return
        self.used = True
        self.stop()
        question, self.question = self.question, None
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            await self.origin.delete_original_response()
        except discord.HTTPException:
            pass
        await assistant.respond(i, question, self.follow, self.limit, mode)

    async def on_error(self, i, error, item):
        message = "I couldn't finish that request. Please try /ask again."
        if i.response.is_done():
            await i.followup.send(message, ephemeral=True)
        else:
            await i.response.send_message(message, ephemeral=True)

    @discord.ui.button(label="AI + archive", style=discord.ButtonStyle.primary)
    async def ai(self, i, button):
        await self.choose(i, "auto")

    @discord.ui.button(label="Archive only", style=discord.ButtonStyle.secondary)
    async def archive(self, i, button):
        await self.choose(i, "archive")
