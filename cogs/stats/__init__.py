# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from cogs.stats.main import Statistics

__all__ = ["Statistics"]


async def setup(bot):
    await bot.add_cog(Statistics(bot))
