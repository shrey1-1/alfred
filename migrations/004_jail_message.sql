-- slug's jail code also reads/writes jail_config.message (added after its baseline).
ALTER TABLE mod.jail_config ADD COLUMN IF NOT EXISTS message TEXT;
