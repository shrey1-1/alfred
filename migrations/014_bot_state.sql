-- Small bot-wide state: the command list of the last version that ran, what changed
-- since, and a fingerprint of the slash commands last synced (bot/command_sync.py).
CREATE TABLE IF NOT EXISTS bot_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
