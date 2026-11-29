# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from cogs.security.security import Security

__all__ = ["Security"]


async def setup(bot):
    await bot.add_cog(Security(bot))
