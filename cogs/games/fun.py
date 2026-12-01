# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import asyncio
import io
import os
import random
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote


from PIL import Image, ImageDraw, ImageOps

import discord
from discord import Member, Interaction, ButtonStyle
from discord.ui import View, button, Button, Modal, TextInput
from discord.ext import commands
from discord.ext.commands import (
    Cog,
    command,
    group,
    parameter,
    max_concurrency,
    BucketType,
    cooldown,
)
from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import Paginator
from bot.slug.compat import CompositeMetaClass, MixinMeta
from bot.slug.compat import COLORS, format_timespan
from cogs.games.engine import (
    Chess,
    ConnectFour,
    CountryGuesser,
    ReactionGame,
    RockPaperScissors,
    Tictactoe,
    Twenty48,
    TypeRacer,
    Wordle,
    FlagGuesser,
)
from cogs.games.engine.stats import (
    record_game,
    get_stats,
    get_rank,
    get_leaderboard,
    render_leaderboard,
)
from cogs.games.engine.battleship_button import ButtonBattleShip


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


_WYR = [
    "Have the ability to fly or be invisible?",
    "Always be 10 minutes late or 20 minutes early?",
    "Live without music or without movies?",
    "Be able to talk to animals or speak every human language?",
    "Never use social media again or never watch another show?",
    "Have unlimited money or unlimited time?",
    "Fight one horse-sized duck or a hundred duck-sized horses?",
    "Know how you die or when you die?",
    "Be famous or be the best friend of someone famous?",
    "Only whisper or only shout for the rest of your life?",
    "Give up coffee forever or give up your phone for a month?",
    "Always have to say what's on your mind or never speak again?",
]


def parse_poll(text: str) -> tuple[str, list[str], int] | str:
    """`[2h|3d] question | option | option` -> (question, options, hours), or an error
    message. Discord's limits: 1 hour to 32 days, 2-10 options, 300/55 characters."""
    hours = 24
    first, _, rest = text.strip().partition(" ")
    if m := re.fullmatch(r"(\d{1,3})([hd])", first.lower()):
        hours = int(m[1]) * (24 if m[2] == "d" else 1)
        text = rest
        if not 1 <= hours <= 768:
            return "A poll can run from 1 hour to 32 days."
    parts = [p.strip() for p in text.split("|") if p.strip()]
    if not parts:
        return "Give a question, e.g. `poll 2d Best pizza? | Margherita | Pepperoni`."
    question, options = parts[0], parts[1:] or ["Yes", "No"]
    if not 2 <= len(options) <= 10:
        return "Give 2 to 10 options, separated by `|`."
    if len(question) > 300 or any(len(o) > 55 for o in options):
        return "Questions can be 300 characters and options 55."
    return question, options, hours


class Fun(MixinMeta, Cog, metaclass=CompositeMetaClass):
    """Games and other fun commands that run locally.

    slug's web-API commands (anime, manga, character, movie, tvshow, game, book, image,
    img, tenor, definition, crypto, ocr, ocrtr, wikihow) move to Phase 8."""

    def __init__(self, bot: Slug):
        self.bot = bot

    _GAME_LABELS = {"tictactoe": "TicTacToe", "blacktea": "BlackTea"}

    @staticmethod
    def _win_rate(row) -> str:
        played = row["played"] if row else 0
        if not played:
            return "0%"
        return f"{row['wins'] / played * 100:.1f}%"

    async def _send_game_stats(self, ctx: Context, game: str, member: Member) -> None:
        member = member or ctx.author
        label = self._GAME_LABELS[game]
        server = await get_stats(self.bot.db, game, ctx.guild.id, member.id)
        overall = await get_stats(self.bot.db, game, ctx.guild.id, member.id, glob=True)
        if not overall or not overall["played"]:
            key = "none_self" if member == ctx.author else "none_other"
            return await ctx.warn(
                await ctx.tr(f"cogs.fun.games.stats.{key}", label=label, member=member.mention)
            )

        rank = await get_rank(self.bot.db, game, ctx.guild.id, member.id)
        embed = discord.Embed(
            color=COLORS.NEUTRAL,
            title=await ctx.tr("cogs.fun.games.stats.title", label=label),
        )
        embed.set_author(name=str(member), icon_url=member.display_avatar.url)
        rank_line = (
            await ctx.tr("cogs.fun.games.stats.rank", rank=rank)
            if rank
            else await ctx.tr("cogs.fun.games.stats.rank_none")
        )
        embed.add_field(
            name=await ctx.tr("cogs.fun.games.stats.server_field"),
            value=await ctx.tr(
                "cogs.fun.games.stats.server_value",
                wins=server["wins"] if server else 0,
                losses=server["losses"] if server else 0,
                ties=server["ties"] if server else 0,
                winrate=self._win_rate(server),
                rank_line=rank_line,
            ),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.fun.games.stats.global_field"),
            value=await ctx.tr(
                "cogs.fun.games.stats.global_value",
                wins=overall["wins"],
                losses=overall["losses"],
                ties=overall["ties"],
                winrate=self._win_rate(overall),
                played=overall["played"],
            ),
            inline=True,
        )
        await ctx.send(embed=embed)

    async def _send_game_leaderboard(self, ctx: Context, game: str, scope: str) -> None:
        glob = str(scope).lower() in ("global", "g", "all") if scope else False
        label = self._GAME_LABELS[game]
        rows = await get_leaderboard(self.bot.db, game, ctx.guild.id, glob=glob)
        if not rows:
            key = "none_global" if glob else "none_server"
            return await ctx.warn(await ctx.tr(f"cogs.fun.games.leaderboard.{key}", label=label))

        wins_label = await ctx.tr("cogs.fun.games.leaderboard.wins_label")
        per_page = 5
        total_pages = max(1, (len(rows) + per_page - 1) // per_page)

        async def file_factory(page_index: int):
            chunk = rows[page_index * per_page : page_index * per_page + per_page]
            users = []
            for row in chunk:
                uid = row["user_id"]
                member = ctx.guild.get_member(uid)
                if not member:
                    try:
                        member = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                    except Exception:
                        member = None
                username = member.display_name if member else f"User {uid}"
                played = row["played"]
                winrate = f"{row['wins'] / played * 100:.0f}%" if played else "0%"
                details = await ctx.tr(
                    "cogs.fun.games.leaderboard.details",
                    wins=row["wins"],
                    losses=row["losses"],
                    ties=row["ties"],
                    winrate=winrate,
                )
                users.append(
                    {
                        "rank": row["ranking"],
                        "username": username,
                        "details": details,
                        "avatar_url": member.display_avatar.url
                        if member
                        else "https://cdn.discordapp.com/embed/avatars/0.png",
                        "value": f"{row['wins']:,}",
                        "label": wins_label,
                    }
                )
            data = await render_leaderboard(users)
            if data:
                return [discord.File(fp=io.BytesIO(data), filename="leaderboard.png")]
            return []

        title = await ctx.tr(
            f"cogs.fun.games.leaderboard.title_{'global' if glob else 'server'}",
            label=label,
            guild=ctx.guild.name,
        )
        embeds = []
        for _ in range(total_pages):
            embed = discord.Embed(title=title, color=COLORS.NEUTRAL)
            embed.set_image(url="attachment://leaderboard.png")
            embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds, file_factory=file_factory)
        await paginator.start()

    @group(
        name="tictactoe",
        aliases=["ttt"],
        description="Play a game of tictactoe with someone",
        brief="wanderer",
        invoke_without_command=True,
    )
    @max_concurrency(3, per=BucketType.channel, wait=False)
    async def tictactoe(self, ctx: Context, member: Member):
        if member == ctx.author:
            return await ctx.warn(await ctx.tr("cogs.fun.self_play_error"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.fun.bot_play_error"))
        game = Tictactoe(cross=ctx.author, circle=member)
        await game.start(ctx)

        try:
            if game.winner is not None:
                loser = member if game.winner.id == ctx.author.id else ctx.author
                await record_game(
                    self.bot.db,
                    "tictactoe",
                    ctx.guild.id,
                    winners=[game.winner.id],
                    losers=[loser.id],
                )
            elif game._moves_made >= 9:
                await record_game(
                    self.bot.db,
                    "tictactoe",
                    ctx.guild.id,
                    ties=[ctx.author.id, member.id],
                )
        except Exception:
            pass

    @tictactoe.command(
        name="stats",
        aliases=["stat"],
        description="View TicTacToe win/loss stats.",
        brief="wanderer",
    )
    async def tictactoe_stats(
        self,
        ctx: Context,
        member: Member = parameter(default=lambda ctx: ctx.author),
    ):
        await self._send_game_stats(ctx, "tictactoe", member)

    @tictactoe.command(
        name="leaderboard",
        aliases=["lb", "top"],
        description="View the TicTacToe leaderboard (add 'global' for all servers).",
        brief="global",
    )
    async def tictactoe_leaderboard(
        self,
        ctx: Context,
        *,
        scope: str = "",
    ):
        await self._send_game_leaderboard(ctx, "tictactoe", scope)

    @command(
        name="poll",
        description="Start a Discord poll: question | option | option (up to 10, or Yes/No "
        "if none). Starts with a duration like 2h or 3d; 24h if left out.",
        brief="2d Best pizza? | Margherita | Pepperoni",
    )
    async def poll(self, ctx: Context, *, text: str):
        # Alfred's own: Discord's native polls. slug's poll added 👍/👎 reactions.
        parsed = parse_poll(text)
        if isinstance(parsed, str):
            return await ctx.warn(parsed)
        question, options, hours = parsed
        native = discord.Poll(question=question, duration=timedelta(hours=hours))
        for option in options:
            native.add_answer(text=option)
        await ctx.send(poll=native)

    @command(name="chess", description="Play a game of chess with someone", brief="@zecroyn")
    @max_concurrency(5, per=BucketType.default, wait=False)
    async def chess(self, ctx: Context, player: Member):
        if player == ctx.author:
            return await ctx.warn(await ctx.tr("cogs.fun.self_play_error"))
        if player.bot:
            return await ctx.warn(await ctx.tr("cogs.fun.bot_play_error"))
        game = Chess(white=ctx.author, black=player)
        await game.start(ctx)

    @command(
        name="connect4",
        aliases=["connectfour"],
        description="Play a game of Connect Four with someone",
        brief="wanderer",
    )
    @max_concurrency(3, per=BucketType.channel, wait=False)
    async def connect4(self, ctx: Context, member: Member):
        if member == ctx.author:
            return await ctx.warn(await ctx.tr("cogs.fun.self_play_error"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.fun.bot_play_error"))
        game = ConnectFour(red=ctx.author, blue=member)
        await game.start(ctx)

    @command(
        name="battleship",
        aliases=["bs"],
        description="Play a game of Battleship with someone",
        brief="wanderer",
    )
    @max_concurrency(3, per=BucketType.channel, wait=False)
    async def battleship(self, ctx: Context, member: Member):
        if member == ctx.author:
            return await ctx.warn(await ctx.tr("cogs.fun.self_play_error"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.fun.bot_play_error"))
        game = ButtonBattleShip(player1=ctx.author, player2=member)
        await game.start(ctx, timeout=180)

    @command(name="2048", aliases=["twenty48"], description="Play a game of 2048", brief="wanderer")
    @max_concurrency(1, per=BucketType.user, wait=False)
    async def twenty_48(self, ctx: Context):
        game = Twenty48()
        await game.start(ctx, timeout=120)

    @command(
        name="countryguess",
        aliases=["country"],
        description="Guess the country from its outline",
    )
    @max_concurrency(1, per=BucketType.user, wait=False)
    async def countryguess(self, ctx: Context):
        game = CountryGuesser()
        await game.start(ctx, timeout=100)

    @command(
        name="flagguess",
        aliases=["flag"],
        description="Guess the country by its flag",
    )
    @max_concurrency(1, per=BucketType.user, wait=False)
    async def flagguess(self, ctx: Context, difficulty: str = "moderate"):
        game = FlagGuesser(difficulty)
        await game.start(ctx)

    @command(
        name="wordle",
        description="Play a game of Wordle",
    )
    @max_concurrency(1, per=BucketType.user, wait=False)
    async def wordle(self, ctx: Context):
        game = Wordle()
        await game.start(ctx, timeout=60)

    @command(
        name="typeracer",
        aliases=["typerace"],
        description="Start a typerace in the channel",
    )
    @max_concurrency(1, per=BucketType.channel, wait=False)
    @cooldown(1, 30, BucketType.channel)
    async def typeracer(self, ctx: Context):
        game = TypeRacer()
        await game.start(ctx, timeout=40)

    @command(
        name="reactiontest",
        description="Test your reaction speed",
    )
    @cooldown(1, 10, BucketType.user)
    async def reactiontest(self, ctx: Context):
        game = ReactionGame()
        await game.start(ctx, timeout=15)

    @command(
        name="ship",
        aliases=["compatibility", "love"],
        description="Check the compatibility between two users.",
        brief="wanderer",
    )
    @cooldown(1, 5, BucketType.user)
    async def ship(self, ctx: Context, user: Member = None) -> None:
        author = ctx.author

        if user is None or user == author:
            valid = [m for m in ctx.guild.members if not m.bot and m != author]
            if not valid:
                return await ctx.warn(await ctx.tr("cogs.fun.ship.no_members"))
            user = random.choice(valid)

        percentage = random.randint(0, 100)

        HEART_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "assets", "icons")
        heart_files = [
            f for f in os.listdir(HEART_DIR) if f.startswith("heart") and f.endswith(".png")
        ]
        heart_path = os.path.join(HEART_DIR, random.choice(heart_files)) if heart_files else None

        AVATAR_SIZE = 140

        def _circle(img: Image.Image) -> Image.Image:
            img = img.resize((AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS).convert("RGBA")
            mask = Image.new("L", (AVATAR_SIZE, AVATAR_SIZE), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, AVATAR_SIZE - 1, AVATAR_SIZE - 1), fill=255)
            out = Image.new("RGBA", (AVATAR_SIZE, AVATAR_SIZE), (0, 0, 0, 0))
            out.paste(img, mask=mask)
            return out

        def _build() -> bytes:
            W, H = 500, 220
            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))

            av1_bytes = _av1_data
            av2_bytes = _av2_data
            av1 = _circle(Image.open(io.BytesIO(av1_bytes)))
            av2 = _circle(Image.open(io.BytesIO(av2_bytes)))

            canvas.paste(av1, (20, (H - AVATAR_SIZE) // 2), av1)
            canvas.paste(av2, (W - AVATAR_SIZE - 20, (H - AVATAR_SIZE) // 2), av2)

            if heart_path and os.path.exists(heart_path):
                heart = Image.open(heart_path).convert("RGBA")
                heart = heart.resize((80, 80), Image.LANCZOS)
                hx = (W - 80) // 2
                hy = (H - 80) // 2
                canvas.paste(heart, (hx, hy), heart)

            BAR_W, BAR_H = 300, 22
            bx = (W - BAR_W) // 2
            by = 14
            draw = ImageDraw.Draw(canvas)
            draw.rounded_rectangle(
                [bx, by, bx + BAR_W, by + BAR_H], radius=11, fill=(40, 20, 30, 200)
            )
            fill_w = int(BAR_W * percentage / 100)
            if fill_w > 0:
                r1, g1, b1 = (120, 20, 60)
                r2, g2, b2 = (220, 60, 120)
                r = r1 + int((r2 - r1) * percentage / 100)
                g = g1 + int((g2 - g1) * percentage / 100)
                b = b1 + int((b2 - b1) * percentage / 100)
                draw.rounded_rectangle(
                    [bx, by, bx + fill_w, by + BAR_H], radius=11, fill=(r, g, b, 255)
                )

            buf = io.BytesIO()
            canvas.save(buf, format="PNG")
            buf.seek(0)
            return buf.read()

        async def _read_avatar(u):
            try:
                return await u.display_avatar.with_format("png").with_size(256).read()
            except discord.NotFound:
                return await u.default_avatar.with_format("png").with_size(256).read()

        _av1_data = await _read_avatar(author)
        _av2_data = await _read_avatar(user)

        import asyncio as _asyncio

        loop = _asyncio.get_running_loop()
        img_bytes = await loop.run_in_executor(None, _build)

        if percentage >= 75:
            desc = await ctx.tr(
                "cogs.fun.ship.result_perfect",
                author=author.mention,
                user=user.mention,
                percentage=percentage,
            )
            color = 0xFF69B4
        elif percentage >= 50:
            desc = await ctx.tr(
                "cogs.fun.ship.result_high",
                author=author.mention,
                user=user.mention,
                percentage=percentage,
            )
            color = 0xFF85C1
        elif percentage >= 25:
            desc = await ctx.tr(
                "cogs.fun.ship.result_low",
                author=author.mention,
                user=user.mention,
                percentage=percentage,
            )
            color = 0xC04080
        else:
            desc = await ctx.tr(
                "cogs.fun.ship.result_yikes",
                author=author.mention,
                user=user.mention,
                percentage=percentage,
            )
            color = 0x801040

        embed = discord.Embed(
            title=await ctx.tr("cogs.fun.ship.title"), description=desc, color=color
        )
        embed.set_image(url="attachment://ship.png")
        await ctx.send(embed=embed, file=discord.File(io.BytesIO(img_bytes), filename="ship.png"))

    @group(
        name="blacktea",
        description="Play a game of BlackTea",
        invoke_without_command=True,
    )
    @max_concurrency(1, per=BucketType.channel, wait=False)
    async def blacktea(self, ctx: Context):
        from cogs.games.engine.blacktea import BlackTea

        import time

        start_time = int(time.time() + 15)

        difficulties = {
            "easy": {
                "label": "Easy",
                "prompt_len": 2,
                "lives": 3,
                "base": 9.0,
                "grace": 3,
            },
            "normal": {
                "label": "Normal",
                "prompt_len": 3,
                "lives": 2,
                "base": 7.0,
                "grace": 3,
            },
            "hard": {
                "label": "Hard",
                "prompt_len": 4,
                "lives": 1,
                "base": 5.0,
                "grace": 2,
            },
        }

        class DifficultyModal(Modal):
            def __init__(
                self,
                view_ref,
            ):
                super().__init__(
                    title="BlackTea Difficulty",
                )
                self.view_ref = view_ref
                self.choice = TextInput(
                    label="Difficulty",
                    placeholder="easy, normal, or hard",
                    default="normal",
                    required=True,
                    max_length=6,
                )
                self.add_item(self.choice)

            async def on_submit(
                self,
                interaction: Interaction,
            ):
                view_ref = self.view_ref
                if view_ref.locked:
                    return await interaction.response.send_message(
                        "The game already started!",
                        ephemeral=True,
                    )
                picked = self.choice.value.strip().lower()
                if picked not in difficulties:
                    return await interaction.response.send_message(
                        "Pick one of: easy, normal, hard.",
                        ephemeral=True,
                    )
                view_ref.difficulty = picked
                for child in view_ref.children:
                    if getattr(child, "custom_id", None) == "blacktea_difficulty":
                        child.label = "Difficulty: " + difficulties[view_ref.difficulty]["label"]
                await interaction.response.edit_message(
                    embed=view_ref.render_embed(),
                    view=view_ref,
                )

        class JoinView(View):
            def __init__(self):
                super().__init__(timeout=15.0)
                self.players = set()
                self.players.add(ctx.author)
                self.difficulty = "normal"
                self.locked = False

            def render_embed(self):
                settings = difficulties[self.difficulty]
                return discord.Embed(
                    title="☕ BlackTea",
                    description=(
                        "Waiting for players... click the button below to join!"
                        f"\n\nThe game will begin <t:{start_time}:R>."
                        f"\n\n**Difficulty:** {settings['label']}"
                        f"\n**GOAL:** You have **{int(settings['base'] + settings['grace'])}**"
                        f" seconds to say a word containing the given group of"
                        f" **{settings['prompt_len']}** letters."
                        " Failure to do so within the time will cost you a life."
                        f" Each player has **{settings['lives']}**"
                        f" {'life' if settings['lives'] == 1 else 'lives'}"
                        " to begin with."
                        "\n\n**NOTES:** A word can only be used **once** throughout the game."
                    ),
                    color=COLORS.NEUTRAL,
                )

            @button(label="Join (1)", style=ButtonStyle.green, emoji="✅")
            async def join(self, interaction: Interaction, btn: Button):
                if interaction.user in self.players:
                    return await interaction.response.send_message(
                        "You are already in the game!", ephemeral=True
                    )
                self.players.add(interaction.user)
                btn.label = f"Join ({len(self.players)})"
                await interaction.response.edit_message(view=self)

            @button(
                label="Difficulty: Normal",
                style=ButtonStyle.blurple,
                custom_id="blacktea_difficulty",
            )
            async def difficulty(self, interaction: Interaction, btn: Button):
                if self.locked:
                    return await interaction.response.send_message(
                        "The game already started!", ephemeral=True
                    )
                if interaction.user not in self.players:
                    return await interaction.response.send_message(
                        "Join the game first to change difficulty!", ephemeral=True
                    )
                await interaction.response.send_modal(DifficultyModal(self))

        view = JoinView()
        msg = await ctx.send(embed=view.render_embed(), view=view)

        await view.wait()
        view.locked = True

        if len(view.players) < 2:
            return await ctx.send(
                "Not enough players joined to start the game! (Minimum 2 required)", reference=msg
            )

        await msg.edit(view=None)

        settings = difficulties[view.difficulty]
        game = BlackTea(prompt_len=settings["prompt_len"])
        alive_players = list(view.players)
        random.shuffle(alive_players)
        lives = {p: settings["lives"] for p in alive_players}
        current_turn = 0

        await ctx.send(f"🎮 **Game Started!** {len(alive_players)} players in the lobby.")

        while len(alive_players) > 1:
            player = alive_players[current_turn]
            prompt = game.get_prompt()

            p_embed = discord.Embed(
                description=(
                    f"☕ Type a **word** containing"
                    f" **{settings['prompt_len']}** letters: **{prompt}**"
                ),
                color=COLORS.NEUTRAL,
            )
            prompt_msg = await ctx.send(f"{player.mention}", embed=p_embed)

            def check(m):
                return m.author == player and m.channel == ctx.channel

            guess_task = asyncio.create_task(self.bot.wait_for("message", check=check))

            countdown = ["3️⃣", "2️⃣", "1️⃣"][: settings["grace"]]
            windows = [settings["base"]] + [1.0] * settings["grace"]
            for round_no, window in enumerate(windows):
                try:
                    guess_msg = await asyncio.wait_for(asyncio.shield(guess_task), timeout=window)
                    break
                except asyncio.TimeoutError:
                    if round_no > 0:
                        await prompt_msg.add_reaction(countdown[round_no - 1])
                    continue

            if not guess_task.done():
                guess_task.cancel()
                lives[player] -= 1
                await ctx.send(
                    f"💥 Times up. **{player.name}** has **{lives[player]}** life remaining!"
                )
            else:
                guess_msg = guess_task.result()
                parts = guess_msg.content.strip().split()
                guess = parts[0] if parts else ""

                is_valid, reason = game.is_valid_guess(guess, prompt)
                if is_valid:
                    await guess_msg.add_reaction("✅")
                else:
                    lives[player] -= 1
                    await guess_msg.add_reaction("❌")
                    await ctx.send(
                        f"💥 Invalid word. **{player.name}** has **{lives[player]}** life remaining!"
                    )

            if lives[player] <= 0:
                alive_players.remove(player)
                await ctx.send(f"🚪 **{player.name}** has been **eliminated**!")
                current_turn -= 1

            if len(alive_players) == 0:
                break

            current_turn = (current_turn + 1) % len(alive_players)

        if alive_players:
            winner = alive_players[0]
            await ctx.send(f"🏆 **{winner.name}** has won the game! 🏆")
        else:
            await ctx.send("The game ended in a draw, everyone is eliminated!")

        participants = [p.id for p in view.players]
        try:
            if alive_players:
                win_id = alive_players[0].id
                await record_game(
                    self.bot.db,
                    "blacktea",
                    ctx.guild.id,
                    winners=[win_id],
                    losers=[uid for uid in participants if uid != win_id],
                )
            else:
                await record_game(
                    self.bot.db,
                    "blacktea",
                    ctx.guild.id,
                    ties=participants,
                )
        except Exception:
            pass

    @blacktea.command(
        name="stats",
        aliases=["stat"],
        description="View BlackTea win/loss stats.",
        brief="wanderer",
    )
    async def blacktea_stats(
        self,
        ctx: Context,
        member: Member = parameter(default=lambda ctx: ctx.author),
    ):
        await self._send_game_stats(ctx, "blacktea", member)

    @blacktea.command(
        name="leaderboard",
        aliases=["lb", "top"],
        description="View the BlackTea leaderboard (add 'global' for all servers).",
        brief="global",
    )
    async def blacktea_leaderboard(
        self,
        ctx: Context,
        *,
        scope: str = "",
    ):
        await self._send_game_leaderboard(ctx, "blacktea", scope)

    @command(
        name="timediff",
        description="Find the time difference between any two Discord IDs.",
        brief="id1 id2",
    )
    async def timediff(self, ctx: Context, first: int, second: int):
        t1 = discord.utils.snowflake_time(first)
        t2 = discord.utils.snowflake_time(second)
        diff = abs((t2 - t1).total_seconds())
        await ctx.send(
            embed=discord.Embed(
                color=COLORS.NEUTRAL,
                description=(
                    f"**Difference:** {format_timespan(diff) if diff else 'none'}\n"
                    f"<t:{int(t1.timestamp())}:f> ↔ <t:{int(t2.timestamp())}:f>"
                ),
            )
        )

    @command(
        name="randomhex", aliases=["randomcolor"], description="Generate a random hex (color)."
    )
    async def randomhex(self, ctx: Context):
        value = random.randint(0, 0xFFFFFF)
        await self._send_color(ctx, value, f"#{value:06X}")

    @command(
        name="color",
        aliases=["colour"],
        description="See the color of a user or hex code.",
        brief="#ff0000",
    )
    async def color(self, ctx: Context, *, value: str = None):
        if value is None:
            member = ctx.author
            await self._send_color(ctx, member.color.value or 0, str(member))
            return
        try:
            member = await commands.MemberConverter().convert(ctx, value)
            await self._send_color(ctx, member.color.value or 0, str(member))
            return
        except commands.BadArgument:
            pass
        hexval = value.strip().lstrip("#")
        try:
            parsed = min(int(hexval, 16), 0xFFFFFF)
        except ValueError:
            return await ctx.warn(await ctx.tr("cogs.fun.color.invalid"))
        await self._send_color(ctx, parsed, f"#{parsed:06X}")

    async def _send_color(self, ctx: Context, value: int, label: str):
        url = f"https://singlecolorimage.com/get/{value:06x}/200x200"
        embed = discord.Embed(title=label, color=discord.Color(value))
        embed.add_field(name="Hex", value=f"`#{value:06X}`", inline=True)
        embed.add_field(
            name="RGB",
            value=f"`{(value >> 16) & 255}, {(value >> 8) & 255}, {value & 255}`",
            inline=True,
        )
        embed.set_thumbnail(url=url)
        await ctx.send(embed=embed)

    @command(
        name="choose",
        description="Give me choices and I will pick one for you.",
        brief="pizza, burger",
    )
    async def choose(self, ctx: Context, *, choices: str):
        options = [c.strip() for c in choices.split(",") if c.strip()]
        if len(options) < 2:
            return await ctx.warn(await ctx.tr("cogs.fun.choose.need_two"))
        await ctx.send(
            embed=discord.Embed(
                color=COLORS.NEUTRAL,
                description=await ctx.tr("cogs.fun.choose.result", choice=random.choice(options)),
            )
        )

    @command(name="wouldyourather", aliases=["wyr"], description="Would you rather?")
    async def wouldyourather(self, ctx: Context):
        class WYRView(discord.ui.View):
            def __init__(self):
                super().__init__(timeout=120)

            @discord.ui.button(
                label="Next Question",
                style=discord.ButtonStyle.primary,
            )
            async def next(
                self,
                interaction: discord.Interaction,
                button: discord.ui.Button,
            ):
                if interaction.user != ctx.author:
                    return await interaction.response.send_message(
                        "Only the command author can use this button.",
                        ephemeral=True,
                    )

                button.disabled = True
                await interaction.response.edit_message(view=self)

                await interaction.followup.send(
                    embed=discord.Embed(
                        title=await ctx.tr("cogs.fun.wyr.title"),
                        description=random.choice(_WYR),
                        color=COLORS.NEUTRAL,
                    ),
                    view=WYRView(),
                )

        await ctx.send(
            embed=discord.Embed(
                title=await ctx.tr("cogs.fun.wyr.title"),
                description=random.choice(_WYR),
                color=COLORS.NEUTRAL,
            ),
            view=WYRView(),
        )
