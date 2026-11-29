# Alfred

An all-in-one Discord bot: moderation, server setup, anti-nuke and anti-raid, tickets, leveling, economy, games, music, and a web dashboard.

> Status: planning done, Phase 0 not started. See [docs/PLAN.md](docs/PLAN.md) for the full plan.

## Stack

- Python 3.13 and discord.py 2.7
- PostgreSQL 17 (asyncpg)
- [squall](https://github.com/wanderer-npm/squall): a Discord REST proxy, used for the anti-nuke priority path
- Lavalink 4 (music) and FastAPI (dashboard), added in later phases
- Docker Compose, hosted on Oracle Cloud Always Free (Arm)

## Roadmap

- [ ] **Phase 0: Core.** Skeleton, config, database and migrations, per-server settings, permission checks, error handling, help, squall hookup, CI
- [ ] **Phase 1: Moderation.** Ban, kick, timeout, warn, cases, purge, lockdown, jail, role and channel tools, appeals, mod log
- [ ] **Phase 2: Server setup.** Welcome and goodbye, auto-role, reaction and button roles, logging, starboard, sticky messages, auto-responders, custom commands, tags, embeds, suggestions, giveaways, timers, counters, vanity and booster roles, backups
- [ ] **Phase 3: Security.** Anti-nuke, anti-raid, filter, verification, anti-bot, quarantine, honeypot
- [ ] **Phase 4: Tickets.** Panels, forms, claiming, transcripts, applications
- [ ] **Phase 5: Leveling and stats.** Text and voice XP, rewards, rank cards, stats, streaks, leaderboards
- [ ] **Phase 6: Economy and games.** Economy, shop, gambling, quests; tic-tac-toe, connect four, chess, wordle, 2048, and more
- [ ] **Phase 7: Voice.** Music, VoiceMaster temporary channels, TTS
- [ ] **Phase 8: Integrations.** YouTube, Twitch, Reddit, Last.fm, esports scrims, utility APIs
- [ ] **Phase 9: Dashboard.** Web settings with Discord login

## Configuration

Settings come from a `.env` file. Copy `.env.example` (added in Phase 0) to `.env` and fill in your own values. `.env` is git-ignored and must never be committed.

## Credits

The feature set is modelled on [slug](https://github.com/slug-discord/slug) (MIT). Alfred is a separate implementation and contains none of slug's code.
