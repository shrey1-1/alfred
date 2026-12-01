# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from typing import Optional

import discord
from discord import app_commands
from discord.ext.commands import command, Cog

from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import CompositeMetaClass, MixinMeta
from bot.slug.compat import COLORS, EMOJIS
import aiohttp


ACTIONS: dict[str, tuple[str, str]] = {
    "angry": (
        "{a} is SO angry right now!",
        "{a} is REALLY angry at {t}!",
    ),
    "baka": (
        "{a} is being a baka!",
        "{a} called {t} a baka!",
    ),
    "bite": (
        "{a} bites the air...",
        "{a} bit {t}!",
    ),
    "bleh": (
        "{a} goes bleh!",
        "{a} goes bleh at {t}!",
    ),
    "blowkiss": (
        "{a} blows a kiss to no one!",
        "{a} blew a kiss to {t}!",
    ),
    "blush": (
        "{a} is blushing!",
        "{a} is blushing because of {t}!",
    ),
    "bonk": (
        "{a} bonks no one!",
        "{a} bonked {t}!",
    ),
    "bored": (
        "{a} is bored...",
        "{a} is bored of {t}!",
    ),
    "carry": (
        "{a} carries... the air?",
        "{a} carried {t}!",
    ),
    "clap": (
        "{a} claps!",
        "{a} claps for {t}!",
    ),
    "confused": (
        "{a} is confused...",
        "{a} is confused by {t}!",
    ),
    "cry": (
        "{a} is crying!",
        "{a} is crying over {t}!",
    ),
    "cuddle": (
        "{a} cuddles thin air!",
        "{a} cuddled {t}!",
    ),
    "dance": (
        "{a} is dancing!",
        "{a} dances with {t}!",
    ),
    "facepalm": (
        "{a} facepalms...",
        "{a} facepalms because of {t}!",
    ),
    "feed": (
        "{a} feeds... no one?",
        "{a} fed {t}!",
    ),
    "handhold": (
        "{a} holds their own hand...",
        "{a} held {t}'s hand!",
    ),
    "handshake": (
        "{a} shakes... the air?",
        "{a} shook {t}'s hand!",
    ),
    "happy": (
        "{a} is so happy!",
        "{a} is happy for {t}!",
    ),
    "highfive": (
        "{a} highfives the air!",
        "{a} highfived {t}!",
    ),
    "hug": (
        "{a} hugs thin air!",
        "{a} hugged {t}!",
    ),
    "kabedon": (
        "{a} kabedon's a wall...",
        "{a} kabedon'd {t}!",
    ),
    "kick": (
        "{a} kicks the air!",
        "{a} kicked {t}!",
    ),
    "kiss": (
        "{a} kisses thin air!",
        "{a} kissed {t}!",
    ),
    "lappillow": (
        "{a} uses their own lap as a pillow...",
        "{a} offered their lap to {t}!",
    ),
    "laugh": (
        "{a} is laughing!",
        "{a} is laughing at {t}!",
    ),
    "lurk": (
        "{a} is lurking...",
        "{a} is lurking behind {t}!",
    ),
    "nod": (
        "{a} nods.",
        "{a} nods at {t}.",
    ),
    "nom": (
        "{a} noms on nothing!",
        "{a} noms on {t}!",
    ),
    "nope": (
        "{a} says NOPE!",
        "{a} says nope to {t}!",
    ),
    "nya": (
        "{a} goes nya~!",
        "{a} goes nya~ at {t}!",
    ),
    "pat": (
        "{a} pats thin air!",
        "{a} patted {t}!",
    ),
    "peck": (
        "{a} gives a lil peck to no one!",
        "{a} gave {t} a lil peck!",
    ),
    "poke": (
        "{a} pokes the air!",
        "{a} poked {t}!",
    ),
    "pout": (
        "{a} is pouting...",
        "{a} pouts at {t}!",
    ),
    "punch": (
        "{a} throws punches at thin air!",
        "{a} punched {t}!",
    ),
    "run": (
        "{a} is running away!",
        "{a} runs away from {t}!",
    ),
    "salute": (
        "{a} salutes!",
        "{a} salutes {t}!",
    ),
    "shake": (
        "{a} is shaking!",
        "{a} shakes {t}!",
    ),
    "shocked": (
        "{a} is shocked!",
        "{a} is shocked by {t}!",
    ),
    "shoot": (
        "{a} shoots at nothing!",
        "{a} shot {t}!",
    ),
    "shrug": (
        "{a} shrugs.",
        "{a} shrugs at {t}.",
    ),
    "sip": (
        "{a} takes a sip.",
        "{a} sips while staring at {t}.",
    ),
    "slap": (
        "{a} slaps the air!",
        "{a} slapped {t}!",
    ),
    "sleep": (
        "{a} fell asleep...",
        "{a} fell asleep with {t}!",
    ),
    "smile": (
        "{a} smiles!",
        "{a} smiles at {t}!",
    ),
    "smug": (
        "{a} makes a smug face!",
        "{a} makes a smug face at {t}!",
    ),
    "spin": (
        "{a} is spinning!",
        "{a} spins {t}!",
    ),
    "stare": (
        "{a} stares into the void...",
        "{a} stares at {t}...",
    ),
    "tableflip": (
        "{a} flips the table!",
        "{a} flips the table because of {t}!",
    ),
    "teehee": (
        "{a} goes teehee~",
        "{a} goes teehee at {t}~",
    ),
    "think": (
        "{a} is thinking...",
        "{a} is thinking about {t}...",
    ),
    "thumbsup": (
        "{a} gives a thumbs up!",
        "{a} gives {t} a thumbs up!",
    ),
    "tickle": (
        "{a} tickles thin air!",
        "{a} tickled {t}!",
    ),
    "wag": (
        "{a} wags their tail!",
        "{a} wags their tail at {t}!",
    ),
    "wave": (
        "{a} waves!",
        "{a} waves at {t}!",
    ),
    "wink": (
        "{a} winks~",
        "{a} winks at {t}~",
    ),
    "yawn": (
        "{a} yawns...",
        "{a} yawns at {t}...",
    ),
    "yeet": (
        "{a} yeeted themselves!",
        "{a} yeeted {t}!",
    ),
}
"""Roleplay action -> (solo text, paired text). Both use {a} for the author and {t} for the target."""


class Roleplay(
    MixinMeta,
    Cog,
    metaclass=CompositeMetaClass,
):
    """Anime roleplay reaction commands."""

    def __init__(self, bot: Slug):
        self.bot = bot

    async def fetch_gif(self, name: str) -> tuple[str, str] | None:
        """(GIF url, anime it's from) from nekos.best: free, no key, same 59 actions.
        slug served these from its own CDN. nekos.best asks that credits stay visible,
        so the anime name goes in the embed footer."""
        try:
            async with self.bot.session.get(
                f"https://nekos.best/api/v2/{name}",
                headers={"User-Agent": "Alfred Discord bot"},  # they ask for an app name
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status == 200:
                    result = (await resp.json())["results"][0]
                    return result["url"], result.get("anime_name") or ""
        except Exception:  # noqa: BLE001 - no GIF means the command says "unavailable"
            pass
        return None

    async def _do_action(
        self,
        ctx: Context,
        member: Optional[discord.Member],
        gif_name: str,
    ) -> None:
        solo, paired = ACTIONS[gif_name]

        gif = await self.fetch_gif(gif_name)
        if not gif:
            return await ctx.warn(await ctx.tr("cogs.rp.action.cdn_unavailable"))
        gif_url, anime = gif

        a = ctx.author.display_name
        text = paired.format(a=a, t=member.display_name) if member else solo.format(a=a)

        if ctx.guild and member and member.id != ctx.author.id:
            try:
                count = await self.bot.db.fetchval(
                    """INSERT INTO public.roleplay_counts (guild_id, action, author_id, target_id, count)
                    VALUES ($1, $2, $3, $4, 1)
                    ON CONFLICT (guild_id, action, author_id, target_id)
                    DO UPDATE SET count = public.roleplay_counts.count + 1
                    RETURNING count""",
                    ctx.guild.id,
                    gif_name,
                    ctx.author.id,
                    member.id,
                )
            except Exception:
                count = None
            if count:
                n = int(count)
                if 10 <= n % 100 <= 20:
                    suffix = "th"
                else:
                    suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
                text = f"{text} for the {n}{suffix} time"

        embed = discord.Embed(color=ctx.color)
        embed.set_author(
            name=text,
            icon_url=ctx.author.display_avatar.url,
            url=gif_url,
        )
        embed.set_image(url=gif_url)
        embed.set_footer(text=f"{anime} · via nekos.best" if anime else "via nekos.best")
        await ctx.send(embed=embed)

    async def _action_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current_l = (current or "").lower()
        choices: list[app_commands.Choice[str]] = []
        for name in ACTIONS:
            if current_l and current_l not in name:
                continue
            choices.append(app_commands.Choice(name=name, value=name))
            if len(choices) >= 25:
                break
        return choices

    @app_commands.command(
        name="interact",
        description="Use any roleplay action on someone.",
    )
    @app_commands.describe(
        action="Roleplay action to use",
        target="User to interact with",
    )
    @app_commands.autocomplete(action=_action_autocomplete)
    async def interact(
        self,
        interaction: discord.Interaction,
        action: str,
        target: Optional[discord.Member] = None,
    ) -> None:
        action = action.strip().lower()
        await interaction.response.defer()
        ctx = await self.bot.get_context(interaction)

        if action not in ACTIONS:
            return await ctx.warn(await ctx.tr("cogs.rp.action.unknown", action=action[:50]))

        await self._do_action(ctx, target, action)

    @command(
        name="angry",
        description="go crazy go stupid, become one with haunt",
        brief="@wanderer",
    )
    async def angry(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "angry")

    @command(
        name="baka",
        description="you're literally such a baka",
        brief="@wanderer",
    )
    async def baka(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "baka")

    @command(
        name="bite",
        description="nom but make it aggressive",
        brief="@wanderer",
    )
    async def bite(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "bite")

    @command(
        name="bleh",
        description="eloquent as always",
        brief="@wanderer",
    )
    async def bleh(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "bleh")

    @command(
        name="blowkiss",
        description="muah muah muah",
        brief="@wanderer",
    )
    async def blowkiss(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "blowkiss")

    @command(
        name="blush",
        description="oh stop it you~",
        brief="@wanderer",
    )
    async def blush(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "blush")

    @command(
        name="bonk",
        description="no horny jail for you",
        brief="@wanderer",
    )
    async def bonk(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "bonk")

    @command(
        name="bored",
        description="entertain me or perish",
        brief="@wanderer",
    )
    async def bored(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "bored")

    @command(
        name="carry",
        description="i got you bestie",
        brief="@wanderer",
    )
    async def carry(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "carry")

    @command(
        name="clap",
        description="i cant think of what to put here cuz it sounds crazy everytime i word it",
        brief="@wanderer",
        aliases=["congratulate"],
    )
    async def clap(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "clap")

    @command(
        name="confused",
        description="i don't know",
        brief="@wanderer",
    )
    async def confused(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "confused")

    @command(
        name="cry",
        description="its okay to let it out",
        brief="@wanderer",
    )
    async def cry(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "cry")

    @command(
        name="cuddle",
        description="squeeze squeeze squeeze",
        brief="@wanderer",
    )
    async def cuddle(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "cuddle")

    @command(
        name="dance",
        description="get down get down get down",
        brief="@wanderer",
    )
    async def dance(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "dance")

    @command(
        name="facepalm",
        description="you did WHAT",
        brief="@wanderer",
    )
    async def facepalm(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "facepalm")

    @command(
        name="feed",
        description="open up here comes the airplane",
        brief="@wanderer",
    )
    async def feed(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "feed")

    @command(
        name="handhold",
        description="holding hands... in this economy?",
        brief="@wanderer",
    )
    async def handhold(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "handhold")

    @command(
        name="handshake",
        description="very professional of you",
        brief="@wanderer",
    )
    async def handshake(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "handshake")

    @command(
        name="happy",
        description="we love to see it",
        brief="@wanderer",
    )
    async def happy(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "happy")

    @command(
        name="highfive",
        description="slap my hand bestie",
        brief="@wanderer",
    )
    async def highfive(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "highfive")

    @command(
        name="hug",
        description="free hugs (limited time offer)",
        brief="@wanderer",
    )
    async def hug(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "hug")

    @command(
        name="kabedon",
        description="anime protagonist moment",
        brief="@wanderer",
    )
    async def kabedon(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "kabedon")

    @command(
        name="smack",
        description="HA. GOTCHA.",
        brief="@wanderer",
        aliases=["hit"],
    )
    async def smack(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "kick")

    @command(
        name="kiss",
        description="smooch city population: you two",
        brief="@wanderer",
        aliases=["smooch"],
    )
    async def kiss(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "kiss")

    @command(
        name="lappillow",
        description="best pillow in the world ngl",
        brief="@wanderer",
    )
    async def lappillow(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "lappillow")

    @command(
        name="laugh",
        description="lmaooooo",
        brief="@wanderer",
    )
    async def laugh(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "laugh")

    @command(
        name="lurk",
        description="👀",
        brief="@wanderer",
    )
    async def lurk(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "lurk")

    @command(
        name="nod",
        description="yes. absolutely. agreed. mhm.",
        brief="@wanderer",
    )
    async def nod(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "nod")

    @command(
        name="nom",
        description="you look delicious",
        brief="@wanderer",
    )
    async def nom(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "nom")

    @command(
        name="nope",
        description="not today not ever",
        brief="@wanderer",
    )
    async def nope(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "nope")

    @command(
        name="nya",
        description="questionable command...",
        brief="@wanderer",
        aliases=["nyah"],
    )
    async def nya(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "nya")

    @command(
        name="pat",
        description="good job here's a pat",
        brief="@wanderer",
        aliases=["pet"],
    )
    async def pat(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "pat")

    @command(
        name="peck",
        description="tiny lil kiss just for you",
        brief="@wanderer",
    )
    async def peck(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "peck")

    @command(
        name="poke",
        description="poke poke poke",
        brief="@wanderer",
    )
    async def poke(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "poke")

    @command(
        name="pout",
        description="bottom lip is trembling",
        brief="@wanderer",
    )
    async def pout(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "pout")

    @command(
        name="punch",
        description="POW right in the kisser",
        brief="@wanderer",
    )
    async def punch(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "punch")

    @command(
        name="run",
        description="i wanna run awaaaay!",
        brief="@wanderer",
    )
    async def run(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "run")

    @command(
        name="salute",
        description="sir yes sir",
        brief="@wanderer",
    )
    async def salute(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "salute")

    @command(
        name="shake",
        description="grab em and shake em",
        brief="@wanderer",
    )
    async def shake(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "shake")

    @command(
        name="shocked",
        description="no way... NO WAY",
        brief="@wanderer",
    )
    async def shocked(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "shocked")

    @command(
        name="shoot",
        description="pew pew pew, not haunt though",
        brief="@wanderer",
    )
    async def shoot(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "shoot")

    @command(
        name="shrug",
        description="idk man idk",
        brief="@wanderer",
    )
    async def shrug(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "shrug")

    @command(
        name="sip",
        description="sipping and judging",
        brief="@wanderer",
    )
    async def sip(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "sip")

    @command(
        name="slap",
        description="the audacity",
        brief="@wanderer",
    )
    async def slap(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "slap")

    @command(
        name="sleep",
        description="zzzzz",
        brief="@wanderer",
    )
    async def sleep(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "sleep")

    @command(
        name="smile",
        description="you have a great smile btw",
        brief="@wanderer",
    )
    async def smile(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "smile")

    @command(
        name="smug",
        description="hehe i know something you don't",
        brief="@wanderer",
    )
    async def smug(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "smug")

    @command(
        name="spin",
        description="round and round we go",
        brief="@wanderer",
    )
    async def spin(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "spin")

    @command(
        name="stare",
        description="............",
        brief="@wanderer",
    )
    async def stare(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "stare")

    @command(
        name="tableflip",
        description="(╯°□°）╯︵ ┻━┻",
        brief="@wanderer",
    )
    async def tableflip(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "tableflip")

    @command(
        name="teehee",
        description="tee. hee.",
        brief="@wanderer",
    )
    async def teehee(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "teehee")

    @command(
        name="think",
        description="galaxy brain moment",
        brief="@wanderer",
    )
    async def think(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "think")

    @command(
        name="thumbsup",
        description="you did great sweetie",
        brief="@wanderer",
    )
    async def thumbsup(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "thumbsup")

    @command(
        name="tickle",
        description="hehehe stop stop i cant breathe",
        brief="@wanderer",
    )
    async def tickle(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "tickle")

    @command(
        name="wag",
        description="tail goes brrrrr",
        brief="@wanderer",
    )
    async def wag(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "wag")

    @command(
        name="wave",
        description="yoohoo over here!",
        brief="@wanderer",
    )
    async def wave(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "wave")

    @command(
        name="wink",
        description="😉 no words needed",
        brief="@wanderer",
    )
    async def wink(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "wink")

    @command(
        name="yawn",
        description="so sleepy... so very sleepy",
        brief="@wanderer",
    )
    async def yawn(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "yawn")

    @command(
        name="yeet",
        description="YEET (still funny every time)",
        brief="@wanderer",
    )
    async def yeet(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        if not member and ctx.message.reference:
            ref = ctx.message.reference.resolved

            if isinstance(ref, discord.Message):
                if isinstance(ref.author, discord.Member):
                    member = ref.author

        await self._do_action(ctx, member, "yeet")
