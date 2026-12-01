# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Any, Iterable, Optional

from bot.render import RenderSession

_RENDER_URL = "render://activity/leaderboard"  # drawn locally by bot/render.py


async def _bump(
    conn: Any,
    game: str,
    guild_id: int,
    user_id: int,
    *,
    win: int = 0,
    loss: int = 0,
    tie: int = 0,
) -> None:
    await conn.execute(
        """
        INSERT INTO public.game_stats (game, guild_id, user_id, wins, losses, ties, played)
        VALUES ($1, $2, $3, $4, $5, $6, 1)
        ON CONFLICT (game, guild_id, user_id) DO UPDATE
            SET wins = game_stats.wins + $4,
                losses = game_stats.losses + $5,
                ties = game_stats.ties + $6,
                played = game_stats.played + 1
        """,
        game,
        guild_id,
        user_id,
        win,
        loss,
        tie,
    )


async def record_game(
    db: Any,
    game: str,
    guild_id: int,
    *,
    winners: Iterable[int] = (),
    losers: Iterable[int] = (),
    ties: Iterable[int] = (),
) -> None:
    async with db.acquire() as conn:
        async with conn.transaction():
            for uid in winners:
                await _bump(conn, game, guild_id, uid, win=1)
            for uid in losers:
                await _bump(conn, game, guild_id, uid, loss=1)
            for uid in ties:
                await _bump(conn, game, guild_id, uid, tie=1)


async def get_stats(
    db: Any,
    game: str,
    guild_id: int,
    user_id: int,
    *,
    glob: bool = False,
) -> Optional[Any]:
    if glob:
        return await db.fetchrow(
            """
            SELECT COALESCE(SUM(wins), 0) AS wins,
                   COALESCE(SUM(losses), 0) AS losses,
                   COALESCE(SUM(ties), 0) AS ties,
                   COALESCE(SUM(played), 0) AS played
            FROM public.game_stats WHERE game = $1 AND user_id = $2
            """,
            game,
            user_id,
        )
    return await db.fetchrow(
        """
        SELECT wins, losses, ties, played FROM public.game_stats
        WHERE game = $1 AND guild_id = $2 AND user_id = $3
        """,
        game,
        guild_id,
        user_id,
    )


async def get_rank(
    db: Any,
    game: str,
    guild_id: int,
    user_id: int,
    *,
    glob: bool = False,
) -> Optional[int]:
    if glob:
        return await db.fetchval(
            """
            SELECT rank FROM (
                SELECT user_id, RANK() OVER (ORDER BY SUM(wins) DESC) AS rank
                FROM public.game_stats WHERE game = $1 GROUP BY user_id
            ) r WHERE user_id = $2
            """,
            game,
            user_id,
        )
    return await db.fetchval(
        """
        SELECT rank FROM (
            SELECT user_id, RANK() OVER (ORDER BY wins DESC) AS rank
            FROM public.game_stats WHERE game = $1 AND guild_id = $2
        ) r WHERE user_id = $3
        """,
        game,
        guild_id,
        user_id,
    )


async def get_leaderboard(
    db: Any,
    game: str,
    guild_id: int,
    *,
    glob: bool = False,
    limit: int = 50,
) -> list[Any]:
    if glob:
        return await db.fetch(
            """
            SELECT user_id, SUM(wins) AS wins, SUM(losses) AS losses,
                   SUM(ties) AS ties, SUM(played) AS played,
                   ROW_NUMBER() OVER (ORDER BY SUM(wins) DESC, SUM(played) DESC) AS ranking
            FROM public.game_stats WHERE game = $1 GROUP BY user_id
            HAVING SUM(played) > 0
            ORDER BY SUM(wins) DESC, SUM(played) DESC LIMIT $2
            """,
            game,
            limit,
        )
    return await db.fetch(
        """
        SELECT user_id, wins, losses, ties, played,
               ROW_NUMBER() OVER (ORDER BY wins DESC, played DESC) AS ranking
        FROM public.game_stats WHERE game = $1 AND guild_id = $2 AND played > 0
        ORDER BY wins DESC, played DESC LIMIT $3
        """,
        game,
        guild_id,
        limit,
    )


async def render_leaderboard(users: list[dict]) -> Optional[bytes]:
    payload = {"title": "", "subtitle": "", "footer": "", "users": users}
    async with RenderSession() as session:
        async with session.post(_RENDER_URL, json=payload) as resp:
            if resp.status == 200:
                return await resp.read()
    return None


__all__ = (
    "record_game",
    "get_stats",
    "get_rank",
    "get_leaderboard",
    "render_leaderboard",
)
