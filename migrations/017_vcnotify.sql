-- Servers that want "X joined / X left the VC" posted in voice-channel chats
-- (cogs/setup/modules/vcnotify). A row means on.
CREATE TABLE IF NOT EXISTS public.vcnotify_guilds (
    guild_id BIGINT PRIMARY KEY
);
