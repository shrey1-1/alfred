# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.

from cogs.music.music import Music

__all__ = ["Music"]


async def setup(bot):
    await bot.add_cog(Music(bot))
