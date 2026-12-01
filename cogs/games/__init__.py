# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from cogs.games.fun import Fun

__all__ = ["Fun"]


async def setup(bot):
    await bot.add_cog(Fun(bot))
