# Alfred: development plan

Finalized 2026-11-29. Versions and hosting limits were checked on that date.

## Decisions

| Topic | Decision |
|---|---|
| Approach | Built from scratch. [slug](https://github.com/slug-discord/slug) is used only as a feature reference |
| Scope | All of slug's feature areas except Minecraft and the items under "Not building" |
| Commands | Slash and prefix. Message Content can be switched on in the portal until the bot reaches 10,000 unique users; past that, Discord requires an application |
| REST proxy | [squall](https://github.com/wanderer-npm/squall), pinned to commit `40dbe0126414`, on the internal Docker network only |
| Hosting | Docker Compose on Oracle Cloud Always Free (Arm A1) |
| Secrets | `.env` lives on the server only (mode 600) and in a password manager. It is never committed |

## Stack

| Part | Version |
|---|---|
| Python | 3.13-slim |
| discord.py | 2.7.1 |
| asyncpg / PostgreSQL | 0.32.0 / 17 |
| squall | Go 1.24, vendored in `vendor/squall` (the upstream repo is private) and built by `vendor/squall.Dockerfile` |
| Lavalink / fluxwave | 4.3.0 (DAVE voice support) / 0.3.0, plus the YouTube and LavaSrc plugins. fluxwave replaced wavelink (2026-12-19) because slug's music code is written for it |
| FastAPI / Caddy | 0.165 / 2.11 (Phase 9) |
| Tooling | ruff, pytest, GitHub Actions |

Not used until there is a real need: Redis, sharding (Discord requires it at about 2,500 servers), a manager process, Dask, OpenTelemetry.

## Layout

```
bot/         main.py, config.py, db.py, squall.py, checks.py, errors.py, utils/
cogs/        core/ moderation/ config/ security/ tickets/ leveling/ economy/ games/ music/ voice/ feeds/ lastfm/ utility/
migrations/  001_core.sql ...
dashboard/   Phase 9
tests/
vendor/      squall source (MIT, pinned commit)
docker-compose.yml  Dockerfile  requirements.txt  .env.example
.github/workflows/  ci.yml  deploy.yml
```

## Phases

Each phase has to work on the test server before the next one starts.

| # | Phase | Contents | Done when |
|---|---|---|---|
| 0 | Core | skeleton, feature loading, config, database and migrations, per-server settings and prefix, permission checks, error handler, help, ping/about/invite, squall with direct-Discord fallback, CI | the bot is online through squall and settings survive a restart |
| 1 | Moderation | ban, kick, timeout, warn, cases, purge, lockdown, jail, chat-ban, role/channel/emoji/sticker/thread/VC tools, appeals, mod log | every action creates a case, respects the role hierarchy and is logged |
| 2 | Server setup | welcome/goodbye/join-DM, auto-role, reaction and button roles, logging, starboard, sticky messages, auto-responders and auto-reactions, custom commands, tags, embed builder, suggestions, giveaways, timers, counters, vanity and booster roles, bump reminders, aliases, command restrictions, backup and restore | each feature can be configured and persists |
| 3 | Security | anti-nuke through squall's priority path, anti-raid, filter, verification, anti-bot, quarantine, honeypot, extra owners | a simulated nuke and a simulated raid are stopped; time to ban measured with and without squall |
| 4 | Tickets | panels, forms, claiming, transcripts, applications | a full ticket can be opened, handled and closed |
| 5 | Leveling and stats | text and voice XP, rewards, rank cards, stats, streaks, leaderboards, charts | XP follows the settings |
| 6 | Economy and games | wallet, bank, daily, shop, gambling, lottery, quests, reputation; tic-tac-toe, connect four, chess, battleship, wordle, 2048, typeracer, flag guessing; fun and roleplay, family, polls | balances stay correct when two commands run at once |
| 7 | Voice | Lavalink music with filters and playlists, VoiceMaster, TTS | music plays on the Arm server |
| 8 | Integrations | YouTube RSS, Twitch API, Reddit, Last.fm, esports scrims; optional AI chat (official API), weather, TMDB, Tenor, top.gg; deferred from Phase 6: slug's web-API fun commands (anime, manga, character, movie, tvshow, game, book, image, img, tenor, definition, crypto, ocr, ocrtr, wikihow) | each feed posts within minutes |
| 9 | Dashboard | FastAPI with Discord login, Caddy for HTTPS | settings changed on the site take effect in the bot |

## Hosting: Oracle Always Free

- The A1 free allowance is **2 OCPUs and 12 GB** in total. Use **2 OCPUs / 6 GB**. Oracle reclaims an instance when, over 7 days, CPU (95th percentile), network and memory are all below 20%. On 6 GB, normal memory use stays above the 20% line.
- Upgrade the account to Pay-As-You-Go, which users report prevents reclamation (Oracle doesn't document this). Usage within the free limits stays free. Set a budget alert at $1.
- Firewall: SSH only; HTTPS is added in Phase 9.
- Free limits: 200 GB block storage, 10 TB outbound traffic a month, 10–20 GB object storage.
- Fallbacks: a local PC running the same Docker Compose setup, or a GCP e2-micro (no music).

## Deployment

- `ci.yml` runs ruff and pytest on every push.
- `deploy.yml`: on push to `main`, SSH to the server, then `git pull && docker compose up -d --build`. The only repo secrets are the server host and the SSH key.
- A nightly `pg_dump` keeps 7 days of copies in object storage.

## Environment variables

Values live in `.env` (not committed). These are the names, by the phase that first needs them:

| Phase | Keys |
|---|---|
| 0 | `DISCORD_TOKEN` `DISCORD_CLIENT_ID` `OWNER_IDS` `ERROR_LOG_CHANNEL_ID` `GUILD_EVENTS_LOG_CHANNEL_ID` `COMMAND_WEBHOOK_URL` `ENV` `LOG_LEVEL` `POSTGRES_HOST` `POSTGRES_PORT` `POSTGRES_DB` `POSTGRES_USER` `POSTGRES_PASSWORD` `POSTGRES_MIN_SIZE` `POSTGRES_MAX_SIZE` `SQUALL_URL` |
| 3 | `GUARDIAN_KEY` |
| 4 | `TRANSCRIPT_SECRET` `TRANSCRIPT_DOMAIN` |
| 7 | `LAVALINK_HOST` `LAVALINK_PORT` `LAVALINK_PASSWORD` |
| 8 | `TWITCH_CLIENT_ID` `TWITCH_CLIENT_SECRET` `LASTFM_API_KEY` `LASTFM_SECRET_KEY` `TOPGG_TOKEN` `WEATHER_API_KEY` `TMDB_API_KEY` `TENOR_KEY` `MISTRAL_API_KEY` or `GEMINI_API_KEY` |
| 9 | `DISCORD_CLIENT_SECRET` `DISCORD_REDIRECT_URI` `API_PORT` `API_BASE_URL` `FRONTEND_URL` `API_JWT_SECRET` `API_INTERNAL_TOKEN` `COOKIE_SAMESITE` `SECURITY_WEBHOOK_URL` |

## Not building

| Feature | Reason |
|---|---|
| Minecraft | out of scope |
| Stalk, avatar history | track users without consent, against Discord's developer policy |
| Voice recording | needs every participant's consent; heavy storage |
| AI chat via g4f | bypasses providers' official APIs; an official API key is used instead |
| Instagram and TikTok feeds | scraping; breaks often and violates those sites' terms |
| Crypto wallets and payments | security and legal risk |
| Auto-PFP | reposts other people's images |
| Billing and premium | not needed to launch |

## Risks

- **Oracle reclaims the instance.** Mitigated by the 6 GB size, the PAYG upgrade and nightly backups.
- **squall is unmaintained** (last commit 2026-05-30), and its browser disguise and priority bypass risk a bot or IP block. It's pinned, the priority path stays a few calls per incident, the 429 count is monitored, and the bot falls back to direct Discord when squall is down.
- **Lavalink's Arm image is unconfirmed.** If it doesn't work, build from the official jar on a Java base image.
- **Size.** Months of work, so every phase is built to ship on its own.
