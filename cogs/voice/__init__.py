# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from cogs.voice.listeners import VoiceEvents
from cogs.voice.tts import Tts
from cogs.voice.voicemaster import VoiceMaster

__all__ = ["VoiceMaster", "VoiceEvents", "Tts"]


async def setup(bot):
    await bot.add_cog(VoiceMaster(bot))
    await bot.add_cog(VoiceEvents(bot))
    await bot.add_cog(Tts(bot))
