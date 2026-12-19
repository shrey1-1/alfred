# Alfred

An all-in-one Discord bot: moderation, server setup, anti-nuke and anti-raid, tickets, leveling, economy, games, music, and a web dashboard.

> Status: Phases 0–1 done; Phases 2–6 written, awaiting Discord testing (docs/TESTING.md). See [docs/PLAN.md](docs/PLAN.md) for the full plan.

## Stack

- Python 3.13 and discord.py 2.7
- PostgreSQL 17 (asyncpg)
- [squall](https://github.com/wanderer-npm/squall): a Discord REST proxy, used for the anti-nuke priority path
- Lavalink 4 (music) and FastAPI (dashboard), added in later phases
- Docker Compose, hosted on Oracle Cloud Always Free (Arm)

## Roadmap

- [x] **Phase 0: Core.** Skeleton, config, database and migrations, per-server settings, permission checks, error handling, help, squall hookup, CI
- [x] **Phase 1: Moderation.** Ban, kick, timeout, warn, cases, purge, lockdown, jail, role and channel tools, appeals, mod log
- [ ] **Phase 2: Server setup.** Welcome and goodbye, auto-role, reaction and button roles, logging, starboard, sticky messages, auto-responders, custom commands, tags, embeds, suggestions, giveaways, timers, counters, vanity and booster roles, backups
- [ ] **Phase 3: Security.** Anti-nuke, anti-raid, filter, verification, anti-bot, quarantine, honeypot
- [ ] **Phase 4: Tickets.** Panels, forms, claiming, transcripts, applications
- [ ] **Phase 5: Leveling and stats.** Text and voice XP, rewards, rank cards, stats, streaks, leaderboards, and the `/user` activity dashboard
- [ ] **Phase 6: Economy and games.** Economy, shop, gambling, quests; tic-tac-toe, connect four, chess, wordle, 2048, and more
- [ ] **Phase 7: Voice.** Music, VoiceMaster temporary channels, TTS
- [ ] **Phase 8: Integrations.** YouTube, Twitch, Reddit, Last.fm, esports scrims, utility APIs
- [ ] **Phase 9: Dashboard.** Web settings with Discord login

## Configuration

Settings come from a `.env` file. Copy `.env.example` to `.env` and fill in your own values. `.env` is git-ignored and must never be committed.

## Running

In the [Developer Portal](https://discord.com/developers/applications) → your app → **Bot**, switch on **Server Members Intent** and **Message Content Intent**. Without them Discord refuses the login (members) or prefix commands can't be read (message content).

```sh
docker compose up -d --build   # bot, Postgres 17 and squall
```

Then send `@Alfred sync` (owner only) once to register the slash commands. Use `sync here` for instant registration on one server while testing.

Development checks:

```sh
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/pytest   # set TEST_DATABASE_URL to also run the database test
```

## Credits

The feature set is modelled on [slug](https://github.com/slug-discord/slug) (MIT License, Copyright (c) 2026 slug). Parts of Alfred are copied from slug and keep that notice: `bot/slug/`, `cogs/modtools/`, `cogs/setup/`, `cogs/security/`, `cogs/stats/`, `cogs/economy/`, `cogs/games/`, `cogs/family/`, `cogs/roleplay/`, `locales/en.json`, `migrations/003_modtools.sql`, `005_setup.sql`, `009_security.sql`, `010_antibot.sql`, `012_tickets.sql`, `015_leveling_stats.sql` and `016_economy_games.sql`. [squall](https://github.com/wanderer-npm/squall) (MIT) is vendored in `vendor/squall/`. Ticket transcripts are rendered by [chat-exporter](https://github.com/mahtoid/DiscordChatExporterPy) (GPL-3.0), installed as a dependency. The games engine is [discord-games](https://github.com/Tom-the-Bomb/Discord-Games) (MIT, Copyright (c) 2021-present Tom-the-Bomb) as vendored by slug; chess rules come from [python-chess](https://github.com/niklasf/python-chess) (GPL-3.0); games use the ClearSans font (Apache 2.0). Roleplay GIFs are from [nekos.best](https://nekos.best).
