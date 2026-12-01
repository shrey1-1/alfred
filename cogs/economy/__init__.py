# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from cogs.economy.economy import Economy

__all__ = ["Economy"]


async def setup(bot):
    await bot.add_cog(Economy(bot))
