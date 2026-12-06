"""Alfred: post "X joined / X left the VC" in a voice channel's own chat, per server opt-in."""

from __future__ import annotations

from cogs.setup.modules._header import *

NO_PINGS = discord.AllowedMentions.none()


class VcNotifyMixin(MixinMeta):
    @group(
        name="vcnotify",
        description="Say in a voice channel's chat when members join or leave it.",
        invoke_without_command=True,
    )
    async def vcnotify(self, ctx: Context) -> None:
        on = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.vcnotify_guilds WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.neutral(
            f"Voice join/leave messages are **{'on' if on else 'off'}**. "
            f"Use `{ctx.clean_prefix}vcnotify on` or `{ctx.clean_prefix}vcnotify off`."
        )

    @vcnotify.command(name="on", description="Turn on voice join/leave messages.")
    @FakePerms("manage_channels")
    async def vcnotify_on(self, ctx: Context) -> None:
        await ctx.bot.db.execute(
            "INSERT INTO public.vcnotify_guilds (guild_id) VALUES ($1) ON CONFLICT DO NOTHING",
            ctx.guild.id,
        )
        await ctx.approve("Voice channels will now say when members join or leave.")

    @vcnotify.command(name="off", description="Turn off voice join/leave messages.")
    @FakePerms("manage_channels")
    async def vcnotify_off(self, ctx: Context) -> None:
        await ctx.bot.db.execute(
            "DELETE FROM public.vcnotify_guilds WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve("Voice join/leave messages are off.")

    @Cog.listener("on_voice_state_update")
    async def vcnotify_on_voice(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        # Mute/deafen/stream changes keep the same channel; bots (music etc.) would spam.
        if before.channel == after.channel or member.bot:
            return
        on = await self.bot.db.fetchval(
            "SELECT 1 FROM public.vcnotify_guilds WHERE guild_id = $1", member.guild.id
        )
        if not on:
            return
        # A switch posts "left" in the old channel and "joined" in the new one.
        if before.channel:
            await _say(before.channel, f"{member.mention} left the VC.")
        if after.channel:
            await _say(after.channel, f"{member.mention} joined the VC.")


async def _say(channel, text: str) -> None:
    me = channel.guild.me
    if not channel.permissions_for(me).send_messages:
        return
    try:
        await channel.send(text, allowed_mentions=NO_PINGS)
    except discord.HTTPException:
        pass
