# Porting code from slug

slug (https://github.com/slug-discord/slug, MIT) is the source for most of Alfred's
features. Ported code keeps slug's layout and MIT notice; `bot/slug/compat.py` maps
slug's framework (its Context, converters, settings, Redis, IPC...) onto Alfred.

## Steps for each area
1. **Read it all first**: the slug package and everything it imports, including its
   listeners, background loops and persistent views. Note every assumption about
   slug's bot (`bot.redis`, `bot.ipc`, squall, environment variables, other cogs' tables).
2. **Copy**: `python scripts/port_slug.py <slug_checkout> <slug_path> <alfred_path> ...`
   rewrites imports and lists any slug import left to map.
3. **Map the leftovers** in `bot/slug/compat.py`: copy slug's real helper when it's
   self-contained; stub only what belongs to a later phase. A stub called on a hot path
   (every message, every member event) must return quietly ("no ticket here"), never raise.
4. **Schema**: `python scripts/gen_schema.py <slug_checkout> schema.table ... --title "..."`
   builds the migration from slug's baseline plus all later slug migrations.
5. **Wire it**: compose the mixins in the package `__init__.py` like slug's cog does;
   start/stop slug's loops and register its persistent views; call `super().cog_load()`.
6. **Check**: `ruff check`, `pytest` (CI also runs the Postgres-backed tests). The suite
   catches: missing imports (even inside functions), bot attributes Alfred lacks, SQL that
   doesn't match the schema (including ON CONFLICT keys and tables without keys), missing
   translation keys, cogs that fail to load or clash, help pages over Discord limits.
7. **Write the test list**: add the feature's steps to `docs/TESTING.md`, with the file to
   look at in brackets, so a failed item points straight at the code.

## Things slug assumed that Alfred handles differently
- squall holds no bot token in Alfred; `bot/slug/squall_client.py` sends it and falls back
  to Discord directly when squall is down.
- Redis is in memory (`bot/slug/memstore.py`): one process, lost on restart.
- No premium tiers: every limit is unlimited.
- `mod_action` events use slug's signature `(guild, actor, target, action, reason, case_id)`.
- Transcripts: slug uploaded them to its CDN and linked them on slug.lat. Alfred only attaches
  the HTML file (`cogs/setup/tickets/transcripts.py`); links come with the Phase 9 website.
- Money: route every balance change through `cogs/economy/helpers.py` (`remove_currency`,
  `transfer`, `claim_cooldown`, `remove_from_inventory`), never read-then-write; add a case
  to `tests/test_economy_concurrency.py` for anything new that moves money.
- Images: slug drew rank cards, leaderboards and charts on its own server (api.slug.lat).
  Alfred draws them in `bot/render.py`; point ported calls at `RenderSession()` and a
  `render://...` URL. CI fails on any `slug.lat` left in the code.
- Translations: slug's `locales/en.json` is nested; Alfred's is flat. Copy every key the
  ported code uses (CI fails on a missing one; users would otherwise see the raw key).
