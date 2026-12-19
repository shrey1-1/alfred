# Discord test checklist

CI covers imports, migrations and every SQL query's tables/columns. These need a
person on the test server. Prefix on the test server is `?`. Tick items as they pass.

Every item reads: **do this** → **expect this** → `where the code is` · `its tables`.
When an item fails, note what you saw and use the triage table below to find the layer before opening the file.

## Before you start
1. `docker compose ps`: bot, postgres (healthy) and squall are all `Up`.
2. `docker compose logs bot | grep loaded` lists **core, moderation, modtools, setup, security**. A missing cog means it crashed on load, so grep the logs for its name first.
3. As the bot owner or a server admin, in a test channel, run `?selftest`. It runs the read-only commands that haven't passed a self-test before (new commands, or ones that failed last time) and lists the ones that crash; `?selftest all` re-checks everything, e.g. after changing existing code. Then run `?selftest full`: it also runs ~60 setup, security-config and role/channel commands against a temporary private `#alfred-selftest` channel and `@alfred-selftest` role, undoes them, and deletes both. It never targets a member (no ban, mute, jail...). Fix every **Failed** line before testing by hand; the full traceback is in `docker compose logs bot | grep -A40 "selftest <command>"`. **Skipped** usually means the feature isn't configured yet, which is fine.
4. Use an alt account whose top role is **below** Alfred's role. Alfred needs **View Audit Log**.

## Triage: what you saw → where the bug is

| What you saw | Layer | Look at |
|---|---|---|
| No reply at all, nothing in logs | Command not registered, or the prefix/alias is wrong | `?help <cmd>`; the cog's `__init__.py`; `?selftest` |
| "You can't use that here." | A check failed (permissions, disabled or restricted command) | `bot/checks.py`; `?disablecmd` / `?restrictcmd` settings |
| "You need **X**" / "I need **X**" | Missing Discord permission (expected behaviour) | Server role settings |
| "Discord says I'm not allowed…" | Alfred's role is too low or a channel override blocks it | Role order; channel permissions |
| "Something went wrong… Reference: `abc123`" | A bug: the command raised an exception | `docker compose logs bot \| grep -A40 abc123` (also posted to the error-log channel) |
| "… isn't available yet." | The feature belongs to a later phase (tickets, leveling) | `bot/slug/compat.py` `_NotYet` (expected until Phase 4/5) |
| The command replies but the event never happens (join, message, reaction) | Listener not firing, or it errors silently | The listener file in the item; `docker compose logs bot \| grep -i <feature>`; the intents in `bot/main.py` |
| Works until `docker compose restart bot` | Persistent view, task loop or cache not restored in `cog_load` | The cog's `cog_load`; `bot.add_view(...)` calls |
| Setting "saves" but is gone later | Write went to the wrong table/column, or no row exists | `docker compose exec postgres psql -U <DB user> -c "SELECT * FROM <table> WHERE guild_id=<id>"` |
| Works without squall, slow or broken with it | REST proxy | `bot/squall.py`, `bot/slug/squall_client.py`; `docker compose logs squall` |

Log tip: `docker compose logs --since 10m bot | grep -E "ERROR|Traceback"` shows only what broke while you were testing.

---

## Phase 0: Core
- [ ] `?ping` and `/ping` → both reply → `cogs/core/__init__.py`
- [ ] `?help`: pick a category, then a main command from the second dropdown: its page lists every subcommand at every level; ◀ ▶ page; Back returns to the category; categories with more than 25 main commands (Economy) page their dropdown → `cogs/core/help.py`
- [ ] `?help jail` lists the jail subcommands; `?help emoji add` shows `many`; `?help moderation` opens that category → `cogs/core/help.py`
- [ ] `/help` works the same; someone else can't click your help buttons → `cogs/core/help.py`
- [ ] `?prefix !`: `!ping` works and `?ping` doesn't; `!prefix reset` puts it back → `cogs/core/__init__.py` · `guild_settings`
- [ ] No-prefix: as an admin `?noprefix`, then `ping` with no prefix replies; `noprefix` turns it off → `cogs/core/__init__.py`, `bot/main.py` (prefix lookup) · `noprefix`
- [ ] Remove your Administrator role: `ping` with no prefix stops working; a non-admin can't run `?noprefix` → same
- [ ] With `ERROR_LOG_CHANNEL_ID` set, any "Reference: `abc123`" reply also appears in that channel and in `docker compose logs bot | grep abc123` → `bot/errors.py`

- [ ] After a rebuild with new slash commands, they appear in the `/` menu without running `?sync` (Ctrl+R in Discord); `docker compose logs bot | grep synced` shows it. `?sync here` lists the commands this version added and removed, and every command shows only once in `/` → `bot/command_sync.py`, `cogs/core/__init__.py` `sync` · `bot_state`

## Phase 1: Moderation (core tested 2026-11-29)
- [x] Cases, mod log, warn/kick/ban/timeout, hierarchy refusals, lockdown, jail → `cogs/moderation/__init__.py`, `cases.py` · `cases`
- [ ] `?purge 10` → 10 messages gone, reply shows the count → `cogs/moderation/__init__.py` `purge`
- [ ] Mod actions in the server log: with `?logging` set for "Bot Moderation Actions", a `?warn` appears there → `cogs/moderation/__init__.py` `log()` · `public.logging`

### Jail
- [ ] `?jail role @ExistingRole`, `?jail channel #existing`, `?jail log #existing`, then `?jail @alt` uses them → `cogs/modtools/jail.py` · `mod.jail_config`, `mod.jail_roles`
- [ ] `?jail message {user.mention} you have been jailed`, then `?jail @alt` posts it in the jail channel → `jail.py` · `mod.jail_config`
- [ ] `?jail @alt 2m test`: the reply and the DM say "for 2m (released in 2 minutes)" → `jail.py` · `mod.tempjail`
- [ ] `?jail list` shows when the alt is released → `jail.py`
- [ ] Within ~3 min: the alt has its roles back, there's an unjail case in the mod log, the jail log has an entry and the alt gets a DM → `jail.py` release loop · `mod.tempjail`, `cases`. If it fails: `docker compose logs bot | grep -i tempjail`

### Mod tools
- [ ] Give the alt a role; the alt leaves and rejoins; `?role restore @alt` gives it back (also after a restart) → `cogs/modtools/role.py`, `listeners.py` · `role_restore`
- [ ] `?nickname force @alt Bob`; the alt changes their nickname and it snaps back to Bob → `cogs/modtools/members.py`, `listeners.py` · `public.forcenick`
- [ ] `?role icon @Role <link to a .webp or .jpg>` sets the icon (needs boost level 2) → `cogs/modtools/role.py`
- [ ] `?emoji add many :a: :b: :c:` (emojis from another server) adds all three; replying to a message with `?emoji many` also works → `cogs/modtools/emoji.py`
- [ ] Chat ban / VC ban: `?help chatban`, ban the alt, the alt can't talk, unban → `chatban.py`, `vc.py` · `mod.chat_bans`, `mod.vc_bans`
- [ ] `?lockdown` / unlock on one channel → `cogs/modtools/lockdown.py`

### Appeals
- [ ] `?appeals set #appeals`, then `?ban @alt test`: the alt's DM has an "Appeal this ban" button → `cogs/moderation/appeals.py` · `appeals`
- [ ] The alt submits the form: the appeal appears in #appeals with Accept/Deny → `appeals.py`
- [ ] Restart the bot, then press Accept: the alt is unbanned, an unban case is logged and the alt gets a DM (tests the persistent view) → `appeals.py` · `appeals`, `cases`
- [ ] Ban again, appeal, press Deny: the alt gets a "denied" DM; a second appeal for that ban is refused → `appeals.py`
- [ ] Someone without Ban Members presses Accept: refused → `appeals.py`

## Phase 2: Server setup (untested)
For each feature: configure it, test it, then `docker compose restart bot` and test it again.
A feature lives in `cogs/setup/modules/<name>/main.py` (commands) and, when it reacts to events, `cogs/setup/listeners/<name>.py`.

- [ ] Welcome / goodbye / join DM: `?welcome`, `?goodbye`, `?joindm`, then the alt joins and leaves → `modules/wlc`, `goodbye`, `joindm`; `listeners/wlc.py`, `goodbye.py`, `joindm.py` · `public.welcome_settings`, `public.goodbye_settings`, `public.joindm_settings`
- [ ] Auto-role: `?autorole add @Role`; the alt rejoins and gets it → `modules/autorole` · `public.autorole`
- [ ] Boost messages: `?boost` (needs a booster to fully test) → `modules/boost`, `listeners/boost.py` · `public.boost_settings`
- [ ] Reaction roles: `?reactionrole`, react → role given; unreact → role removed → `modules/reactionrole` · `public.reaction_roles`
- [ ] Button roles: `?buttonrole`, click → role toggled, also after a restart → `modules/buttonrole`, `listeners/buttons.py` · `public.button_roles`, `public.button_messages`
- [ ] Vanity roles: `?vanity` → `modules/vanity`, `listeners/vanity.py` · `public.vanity_*`
- [ ] Booster roles: `?boosterrole` → `modules/boosterrole` · `boosterrole.*`
- [ ] Auto-responder: `?autoresponder add hello Hi there`; the alt says "hello" → `modules/autoresponder`, `cogs/setup/__init__.py` `_slug_message_features` · `public.autoresponders`
- [ ] Auto-react: `?autoreact add hello 👋`, then say "hello" → `modules/autoreact`, `listeners/main.py` `_handle_autoreact` · `public.autoreact*`
- [ ] Custom command: `?customcommand` / `?cc`, then run it → `modules/customcommand`, `cogs/setup/__init__.py` · `customcommands.commands`, `customcommands.history`
- [ ] Tags: `?tag create`, `?tag <name>` → `modules/tag`, `listeners/tag.py` · `public.tag_*`
- [ ] Embed builder: `?embed` → `modules/embed` · `dashboard.embeds`
- [ ] Sticky message: `?stickymessage`; post 3 messages and the sticky stays at the bottom → `modules/stickymessage`, `listeners/stickymessage.py` · `public.stickymessage`
- [ ] Alias: `?alias add b ban`, then `?b @alt` → `modules/alias` · `public.aliases`
- [ ] Restrict / disable commands: `?restrictcmd`, `?disablecmd`; the blocked user gets "You can't use that here." → `modules/restrictcmd`, `disablecmd`, `bot/checks.py` · `public.restricted_commands`, `public.guild_disabled_commands`
- [ ] VC join/leave messages: `?vcnotify on`; join, switch and leave a VC with the alt: its chat says "joined the VC" / "left the VC" (a switch posts in both); `?vcnotify off` stops it → `modules/vcnotify` · `public.vcnotify_guilds`
- [ ] Starboard: `?starboard`, star a message past the threshold → `modules/starboard`, `listeners/starboard.py` · `public.starboards`, `public.starboard_entries`
- [ ] Suggestions: `?suggestions`, `?suggest something`, vote with the buttons, restart, vote again → `modules/suggestions` · `public.suggestion*`
- [ ] Giveaway: `?giveaway start 1m 1 prize`, the alt enters, restart before it ends, a winner is still drawn → `modules/giveaway`, `cogs/setup/__init__.py` (giveaway task) · `public.giveaways`, `public.giveaway_entrants`
- [ ] Giveaway with an invite requirement: can't work until invite tracking is ported (expected)
- [ ] Timer (repeating message): `?timer` → `modules/timer`, `_timer_loop` · `public.timers`
- [ ] Counters: `?counter`; the member-count channel name updates → `modules/counter` · `public.counters`
- [ ] Bump reminder: `?bump`, then bump with Disboard; the reminder posts later → `modules/bump`, `listeners/bump.py` · `public.bump_settings`
- [ ] Pagination: `?pagination create rules`, `?pagination add rules {embed}$v{title: Page 1}` (twice), `?pagination send rules #channel`; the arrows flip pages, also after a restart → `modules/pagination` · `public.pagination*`
- [ ] Logging: `?logging` / `?log`, then edit/delete a message and have the alt join/leave → `modules/logging`, `listeners/logging.py` · `public.logging`, `public.logging_ignore`
- [ ] Backup: `?backup create`, `?backup list` (restore on a throwaway server only) → `modules/backup` · `backups.*`

## Phase 3: Security (untested)
Use `?help <command>` to see each group's subcommands. Run the nuke tests with the alt (below Alfred).
Commands live in `cogs/security/modules/<name>/main.py`. Most detection lives in `cogs/security/guardian.py`
(audit-log events) and `cogs/security/modules/listeners/main.py` (messages and joins). Whitelists and
config are cached in `cogs/security/cache.py`, so if a change doesn't take effect, suspect the cache before the DB.

- [ ] Anti-nuke setup: `?antinuke`, enable it, punishment ban, a log channel, the `channeldelete` and `ban` modules at threshold 2 → `modules/antinuke/main.py` · `antinuke.config`, `antinuke.modules`
- [ ] Simulated nuke: give the alt Manage Channels and have it delete 2+ channels quickly. The alt is banned, the channels are recreated and the log shows "AntiNuke Event" with "Punished in: …s" → `cogs/security/guardian.py` · `antinuke.punished`
- [ ] Time to ban with and without squall: note "Punished in" with squall running; `docker compose stop squall`, wait 20s, repeat; then `docker compose start squall` → `guardian.py`, `bot/slug/squall_client.py`
- [ ] Whitelist: a whitelisted user deleting channels is NOT punished → `modules/antinuke/whitelist_ui.py`, `cache.py` · `antinuke.whitelist`
- [ ] Bot add: the alt (with Manage Server) adds a bot; the bot is kicked and the alt punished → `guardian.py` `handle_botadd`
- [ ] Panic mode: `?panicmode` locks the text channels → `modules/antinuke/main.py` · `antinuke.panic_config`
- [ ] Role snapshots: `?snapshot` (see subcommands) → `modules/antinuke/snapshot.py` · `antinuke.role_snapshots`
- [ ] Anti-raid: `?antiraid`, enable mass join / account age / no avatar; join with a fresh alt → `modules/antiraid/`, `modules/listeners/main.py` · `antiraid.config`, `antiraid.modules`
- [ ] Filter: `?filter`, enable invites, links, caps, spam and words; a non-admin alt trips each one → `modules/filter/`, `modules/listeners/main.py` `on_message` · `public.filter_*`
- [ ] Link allowlist: allow `example.com`; `https://sub.example.com/x` passes and `https://example.com.evil.io` is blocked → `modules/filter/` · `public.filter_link_whitelist`
- [ ] Verification: `?verification` enable + post the panel; the alt solves the CAPTCHA and gets the role; wrong answers hit the attempt limit; still works after a restart → `modules/verification/` · `public.verification_config`
- [ ] Quarantine: `?quarantine` a member; they rejoin and are still quarantined → `modules/quarantine/`, `modules/listeners/main.py` `_reapply_quarantine` · `public.quarantined_members`
- [ ] Honeypot: `?honeypot` set a channel; the alt posts there and is punished; the counter button goes up → `modules/honeypot/main.py` · `public.honeypot_config`
- [ ] Guardian (needs the `GUARDIAN_KEY` setting: `openssl rand -base64 32`): `?guardian` set a master password/2FA; giving a role Administrator is reverted until confirmed by DM → `cogs/security/guardianPW.py`, `modules/guardian/main.py` · `antinuke.guardian_*`
- [ ] Extra owner: `?extraowner add @user`; they bypass anti-nuke and filters → `modules/extraowner/main.py` · `public.extra_owners`
- [ ] Anti-bot: `?antibot`, protect a channel; a bot posting there is deleted → `cogs/setup/modules/antibot/`, `cogs/setup/listeners/antibot.py` · `public.antibot_channels`, `public.antibot_whitelist`
- [ ] Bot-only: `?botonly` a channel; a non-mod human's message there is deleted → `cogs/setup/modules/botonly/`, `listeners/botonly.py` · `public.botonly_channels`

## Phase 4: Tickets and applications (untested)
Use the alt as the member opening tickets and your account as staff. Commands live in
`cogs/setup/modules/ticket/` and `cogs/setup/modules/application/`; opening, closing,
claiming and transcripts live in `cogs/setup/tickets/utils.py`, buttons in
`cogs/setup/tickets/views.py`. All tables are in the `tickets` and `applications` schemas.

### Setup
- [ ] `?ticket setup` walks through the wizard and ends with a working config → `modules/ticket/wizard.py`, `_base.py` · `tickets.config`
- [ ] `?ticket settings logs #ticket-logs`, `?ticket settings supportrole add @Support` → `modules/ticket/settings.py` · `tickets.config`
- [ ] `?ticket topic add Support`, then `?ticket topics` lists it → `modules/ticket/topic.py` · `tickets.topics`
- [ ] `?ticket send #support`: a panel with an open button or dropdown appears → `_base.py` `ticket_send`, `tickets/views.py` `TicketPanelView` · `tickets.panels`

### A full ticket (the Phase 4 goal)
- [ ] The alt clicks the panel: a private ticket channel opens and only the alt, staff and Alfred can see it → `tickets/utils.py` `create_ticket` · `tickets.open`
- [ ] Click **Claim** as staff: the ticket shows who claimed it → `tickets/views.py` `TicketControlView`, `modules/ticket/claim.py`
- [ ] `?ticket allow @someone` adds a third person; `?ticket unallow` removes them → `modules/ticket/extra.py` · `tickets.open`
- [ ] Click **Close**: the ticket log gets a "Ticket Closed" entry **with a `transcript-….html` file**, and the alt gets the same in DM. Open the file in a browser: it shows the conversation → `tickets/utils.py` `close_ticket`, `tickets/transcripts.py`
- [ ] Reopen it from the closed message, then delete it → `tickets/views.py` `TicketClosedView`, `utils.py` `reopen_ticket`/`delete_ticket`
- [ ] Restart the bot (`docker compose restart bot`), then use the panel and ticket buttons again: they still work → `cogs/setup/__init__.py` `cog_load` (add_view)
- [ ] If no transcript arrives: `docker compose logs bot | grep -i transcript` (export failures are logged, and closing still works)

### Extras
- [ ] Limits: `?ticket limit 1`, the alt opens a second ticket → refused → `modules/ticket/settings.py` · `tickets.config`
- [ ] Blacklist: `?ticket blacklist @alt test`, the alt can't open a ticket; `?ticket unblacklist @alt` → `modules/ticket/admin.py` · `tickets.blacklist`
- [ ] Forms: `?ticket forms create Feedback`, add a field, `?ticket forms attach Support Feedback`; opening a Support ticket shows the form, and answers appear in the ticket → `modules/ticket/forms.py` · `tickets.forms`, `tickets.form_fields`
- [ ] Inactivity: `?ticket option inactivity Support 1h` (or a short value); the ticket gets a reminder, then auto-closes per `autoclose` → `tickets/utils.py` `inactivity_check_loop`, `modules/ticket/timers.py`
- [ ] Rating: after closing, the alt's DM offers a rating; it shows in `?ticket stats` → `tickets/views.py` `DmRatingSelectView` · `tickets.ratings`
- [ ] Profiles: `?ticket profile set rename claimed-{user}`; claiming renames the channel → `modules/ticket/profiles.py` · `tickets.profiles`

### Applications
- [ ] `?application create staff`, `?application review staff #applications`, `?application panel #apply-here staff` → `modules/application/` · `applications.forms`, `applications.panel_config`
- [ ] The alt applies from the panel and fills the form: the submission appears in #applications with Accept/Deny → `modules/application/views.py` · `applications.submissions`
- [ ] Restart, then Accept: the alt gets the role from `?application role staff @Role` and a DM; Deny sends a DM → `views.py` `ApplicationDecision`

## Phase 5: Leveling and stats (untested)
XP is awarded in `cogs/setup/listeners/leveling.py` (messages, voice, rejoin), the maths is
in `cogs/setup/leveling/`, the `?level` commands in `cogs/setup/modules/level/main.py`, and
stats in `cogs/stats/`. Every image (rank card, leaderboards, charts) is drawn by
`bot/render.py`; if one says "Failed to render", `docker compose logs bot | grep -A20 "render "`
shows why. Tables: `level.*` and `statistics.*`.

### Leveling (the Phase 5 goal: XP follows the settings)
- [ ] `?level enable`, then the alt sends a few messages a minute apart: `?level @alt` shows a rank card with XP rising → `listeners/leveling.py` `level_listener` · `level.member`
- [ ] Cooldown: messages sent faster than the cooldown don't add XP (`?level config` shows it) → `level_listener` · `level.config`
- [ ] `?level multiplier 2` doubles the XP per message; `?level rolemultiplier add @Role 3` beats it for that role → `level.config`, `level.role_multiplier`
- [ ] `?level ignore add #channel`: messages there give no XP → `level.ignore`
- [ ] Level-up: `?level set @alt 4`, then the alt chats to level 5: a level-up message appears (in `?level channel` if set) → `_send_levelup`
- [ ] `?level message {embed}$v{description: {user.mention} hit {level}!}` then `?level message test` → `modules/level/main.py`
- [ ] Rewards: `?level rewards add 5 @Lv5`; reaching level 5 gives the role. A role with Manage Roles, Ban Members or similar is refused → `cogs/setup/leveling/rewards.py` · `level.role`
- [ ] The alt leaves and rejoins: its reward roles come back → `listeners/leveling.py` `restore_level_rewards`
- [ ] Voice XP: `?level voice enable`, the alt sits in voice with someone else for a few minutes; `?level voice leaderboard` shows it → `_voice_level_tick` · `level.voice_active`, `level.member`
- [ ] `?level leaderboard` shows an image with avatars → `bot/render.py` `leaderboard`

### Stats
- [ ] After some chatting: `?server` shows an activity card with numbers and charts → `cogs/stats/modules/activity/`, `bot/render.py` `activity` (`?me` and `?info user` now open the /user dashboard below)
- [ ] `?messages @alt`, `?messages leaderboard`, `?vctime leaderboard` → `cogs/stats/modules/messages/`, `voice/`, `leaderboard/`
- [ ] Charts: `?chart joins`, `?chart leaves`, `?chart voice`, `?chart messages #channel` → `cogs/stats/modules/charts/`
- [ ] Counts survive a restart (they're saved in batches, so wait a minute before restarting) → `cogs/stats/main.py` `_flush_message_stats` · `statistics.member_activity`
- [ ] `?stats ignore #channel`: messages there stop counting; `?stats unignore #channel` → `statistics.ignored_channels`
- [ ] Streaks: `?streaks toggle`, chat on two days: `?streaks` shows a 2-day streak → `cogs/stats/modules/streaks/`, `cogs/stats/listeners.py` `streak_listener` · `statistics.streak_members`

## /user dashboard (untested)
Data in `cogs/profile/data.py`, drawing in `cogs/profile/draw.py`, commands and menus in
`cogs/profile/__init__.py`. Tables: `statistics.member_hourly`, `level.history` and
`public.user_profile` (migration 021), plus the Phase 5 stats and level tables. Dates are UTC.

- [ ] `/user view` shows the Overview image with your avatar, banner (or an accent gradient), level ring, badges and "Updated ..." footer → `draw.py` `header`, `_overview`
- [ ] The Section menu switches through all seven tabs; the Period menu changes the numbers and bars (it greys out on Level, Achievements and History) → `Dashboard` view
- [ ] Your alt can't use the menus on your dashboard (it gets a private "only the person who opened it" reply) → `Dashboard.interaction_check`
- [ ] `?user @alt`, `?u @alt`, `?me` and `?info user @alt` all open the dashboard → `cogs/stats/modules/activity/main.py`
- [ ] Text tab: top channels and the donut leave out channels you can't see (they're summed as "Other") → `Profile._visible`
- [ ] Text tab right after the update: the hourly heatmap says "Hourly tracking started ..." instead of showing empty zeros; after an hour of chatting the cells fill in → `cogs/stats/main.py` `_member_hourly_buf` · `statistics.member_hourly`
- [ ] Days before the server's stats began show as hollow bars/cells ("no data"), not zero → `draw.py` `bucketed`, `calendar`
- [ ] Voice tab after sitting in voice: sessions, average, longest, voice-channel donut, active vs AFK/muted bars → `data.py` `load` (`statistics.voice_sessions`)
- [ ] Level tab: XP bar matches `?level`; "Messages to level up" shows when leveling is on; next level role appears once `?level rewards add` has one above you → `data.py` `level_progress`, `messages_to_level`
- [ ] Level tab XP chart fills in after a day or two (an hourly job snapshots XP) → `Profile._snapshot_xp` · `level.history`
- [ ] Rankings tab: overall/text/voice ranks with "ahead of N% of members"; weekly/monthly show ▲/▼ against the previous week/month → `data.py` `_rank`
- [ ] `/user compare @alt` draws you side by side → `draw.py` `compare`
- [ ] `/user customize accent:#e91e63 title:Night owl bio:Here for the memes` changes the colours and header text; `/user customize accent:auto` goes back to the avatar colour; a bad hex is refused → `Profile.customize` · `public.user_profile`
- [ ] `/user privacy private` on the alt: you now get "keeps their dashboard private" for `/user view @alt` and `/user compare @alt`; the alt still sees its own → `Profile._can_view`
- [ ] `?stats ignore` the alt as a user (or opt the server out): its dashboard says "No activity tracked" → `Profile.render`

## Phase 6: Economy, games, family, roleplay, polls (untested)
The economy is one global account per person (`cogs/economy/`, tables `economy.*`). Money
always moves through `cogs/economy/helpers.py` (`remove_currency`, `transfer`,
`claim_cooldown`, `remove_from_inventory`); `tests/test_economy_concurrency.py` proves
those stay exact under simultaneous use. Games are in `cogs/games/` (engines in
`engine/`), family in `cogs/family/`, roleplay in `cogs/roleplay/`.

### Economy (the Phase 6 goal: balances stay correct)
- [ ] `?balance`, `?daily`, `?work`: money arrives; a second `?daily` says when it's next due → `modules/daily/`, `modules/earn/` · `economy.users`, `economy.cooldowns`
- [ ] Spam `?daily` (or `?work`) several times within a second: it pays **once**; the rest say "You're already running that" or show the cooldown → `economy.py` `cog_load` (max_concurrency)
- [ ] `?pay @alt 100` while the alt runs `?pay @you 100` at the same moment: both succeed or one says insufficient; `?balance` on both adds up → `helpers.py` `transfer`
- [ ] `?deposit 100`, `?withdraw 100` move money between wallet and bank → `modules/core/`
- [ ] Gambling: `?coinflip`, `?slots`, `?blackjack` with a small bet; you can't bet more than you have → `modules/gambling/`
- [ ] Shop: buy an item, use or sell it; double-clicking sell sells it once → `modules/shop/`, `helpers.py` `remove_from_inventory`
- [ ] Shares: `?shares list` (puts this server on the market), `?shares buy` / `?shares sell`; `?shares info` shows a price chart image → `modules/shares/`, `bot/render.py` `price_chart`
- [ ] `?shares dividend` pays once a day (slug paid on every run) → `modules/shares/main.py`
- [ ] Lottery: buy a ticket, refund it; double-clicking refund refunds once → `modules/lottery/`
- [ ] Quests, reputation, companies, housing, police, server bank, role shop: open each group's `?help` and try one command → `modules/<name>/`

### Games
- [ ] `?tictactoe @alt`, `?connect4 @alt`, `?battleship @alt` play to the end → `cogs/games/engine/`
- [ ] `?chess @alt`: the board is an image (drawn by Alfred) and updates after each move → `engine/chess_game.py`, `bot/render.py` `chess_board`
- [ ] `?wordle`, `?2048`, `?typeracer`, `?flagguess`, `?countryguess`, `?reactiontest` → `cogs/games/fun.py`
- [ ] `?tictactoe stats`, `?tictactoe leaderboard` (image) → `engine/stats.py` · `public.game_stats`

### Family, roleplay, polls
- [ ] `?marry @alt` (alt accepts), `?partner`, `?adopt @alt`, `?tree`, `?divorce` → `cogs/family/` · `family.*`
- [ ] Two adoptions of the same person accepted together: only one becomes their parent → `cogs/family/helpers.py` `add_parentage`
- [ ] `?hug @alt`: a GIF with "Anime · via nekos.best" in the footer → `cogs/roleplay/roleplay.py` `fetch_gif`
- [ ] `?poll 1h Pizza? | Margherita | Pepperoni` posts a Discord poll that closes in an hour → `cogs/games/fun.py` `poll`

## Phase 7: Voice (untested)
Music is ported from slug: `cogs/music/` (mixins in `modules/`, the player in `models.py`,
the Lavalink connection in `lavalink.py`). Lavalink runs as the `lavalink` service; its
settings are `lavalink/application.yml`. YouTube plays through a youtube-plugin snapshot
plus the `yt-cipher` service (release 1.18.2 can't since YouTube went SABR-only). Search
defaults to YouTube Music. Spotify's API needs the app owner to have Premium, so Spotify
track links are resolved from the public page (`helpers.resolve_spotify`) and played from
YouTube Music; Spotify playlists and albums don't load. SoundCloud fails in Lavalink itself. Tables: `public.user_playlists`, `playlist_tracks`, `user_liked_songs`,
`music_source`, `music_panels`, `guild_247`, `statistics.music_plays`. If nothing plays:
`docker compose logs lavalink | grep -E "ERROR|Caused by"`.

### Music (the Phase 7 goal: music plays on the server)
- [ ] Join a voice channel, `?play never gonna give you up`: the bot joins and you hear it → `modules/play/main.py`, `lavalink.py` (node connected?)
- [ ] `/play` shows search suggestions as you type → `play/main.py` `_lavalink_search`
- [ ] `?pause`, `?resume`, `?skip`, `?volume 50`, `?loop track`, `?shuffle`, `?queue` → `modules/controls/main.py`
- [ ] Now-playing card buttons (pause, skip, like, queue, lyrics) work → `components.py`, `panel.py`
- [ ] `?audiofilter nightcore`, then `?audiofilter reset` → `modules/filters/main.py`
- [ ] `?liked` after liking a song; `?playlist create test`, add a song, `?playlist play test` → `modules/collections/main.py`
- [ ] `?247` on: the bot stays when everyone leaves; off: it leaves after a minute alone → `controls/main.py` · `public.guild_247`
- [ ] `?autoplay` on: when the queue ends it keeps playing similar songs → `models.py` `SafeRecommendationProvider`
- [ ] Restart the bot mid-song (`docker compose restart bot`): it rejoins and carries on → `modules/base/main.py` `_try_resume` · volume `botdata`
- [ ] `?lavalink list` shows the node online → `modules/lava/main.py`

### VoiceMaster (temporary voice channels)
`cogs/voice/`: commands in `voicemaster.py`, the control-panel buttons in `interface.py`,
channel creation and cleanup in `listeners.py`. The bot needs **Manage Channels** and
**Move Members**. Tables: `voicemaster.configuration`, `channels`, `generators`,
`channel_logs`, `invite_prefs`, `invite_blocks`, `interface_templates`.
- [ ] `?vm setup`: makes a category, a "join to create" channel and an interface channel → `voicemaster.py` setup
- [ ] Join "join to create": you get your own channel and are moved into it → `listeners.py` `create_channel`
- [ ] Everyone leaves your channel: it's deleted → `listeners.py` `remove_channel`
- [ ] Interface buttons in your channel: lock, unlock, ghost, reveal, limit +/−, kick, info → `interface.py`
- [ ] `?vm name test`, `?vm limit 3`, `?vm bitrate 64`, `?vm lock`, `?vm unlock`, `?vm ghost`, `?vm unghost` → `voicemaster.py`
- [ ] In a normal (non-VoiceMaster) channel, `?vm lock` and `?vm name x` refuse; in someone else's channel they say you don't own it → `voicemaster.py` `cog_check`
- [ ] `?vm permit @user` lets them into a locked channel; `?vm reject @user` removes and blocks them
- [ ] Owner leaves, another member stays: after the grace period `?vm claim` makes them owner; `?vm transfer @user` hands it over → `listeners.py` `_claim_grace_tick`
- [ ] Waiting room button: someone joins it, the owner gets Accept/Deny, Accept moves them in → `listeners.py` `WaitingRoomView`
- [ ] `?vm generator duo` then join it: a 2-slot channel; `?vm generator list`, `?vm generator remove` → `voicemaster.py` generators
- [ ] `?vm invites block`, `?vm invites blockuser @user`, `?vm invites blocked`, `?vm invites allow` → invite preferences
- [ ] `?vm defaultrole @Role`, `?vm defaultregion`, `?vm defaultbitrate 64`, `?vm configuration` → server defaults
- [ ] `?vm interface send #channel`, `?vm interface move #channel` → interface posting
- [ ] `?vm interface template create x` says the builder comes with the website (Phase 9)
- [ ] `docker compose restart bot`: old interface buttons still work → `voicemaster.py` `on_ready` (a channel left empty while the bot was down stays until someone joins and leaves it; slug's behavior)
- [ ] `?vm reset` removes the category and channels → `voicemaster.py` reset. `reset`, `category` and `interface send/move` need Manage Channels as well as Manage Server
- [ ] Open a panel form (e.g. transfer), move to another member's channel, submit: refused → `interface.py` `_still_owner`

### TTS (text to speech)
`cogs/voice/tts.py` (slug's misc-cog TTS as its own cog). Speech comes from Microsoft Edge's
free voices (edge-tts) and plays through discord.py's own voice connection (ffmpeg), not
Lavalink. Music and TTS can't share the bot's voice connection: TTS refuses while music
plays; `play` takes the connection over from TTS. Table: `public.tts_settings`.
- [ ] Join a voice channel, `?tts say hello there`: the bot joins and you hear it; 🔊 reaction → `tts.py` `_tts_play`
- [ ] Two minutes without TTS: the bot leaves → `_tts_idle_disconnect_loop`
- [ ] `?tts channel #tts`, `?tts autojoin on`, then type in #tts while in voice: it's read out → `_tts_on_message`
- [ ] `?tts voice en-GB-RyanNeural` (or `/tts voice` with autocomplete), `?tts pickvoice`, `?tts rate 200`, `?tts settings`, `?tts reset all` → settings commands
- [ ] While music plays, `?tts say hi` says the voice connection is in use; after `?tts say`, `?play` still works → `_tts_ensure_voice_client`, `play/main.py`
- [ ] Text over 500 characters is refused

## Server info (untested)
All in `cogs/info/info.py` (from slug's misc cog, plus `list members`).
- [ ] `?list members`, `?list members az`, `?list members old`: every member, paged, with join dates
- [ ] `?list roles`, `?list inrole @Role`, `?roleinfo @Role`
- [ ] `?list bots`, `?list admins`, `?list noroles`, `?list invc`, `?list boosters`
- [ ] `?list bans` (needs Ban Members), `?list invites`, `?list emojis`, `?list stickers`
- [ ] `?membercount` and `/membercount`
- [ ] `?av`, `?av @user` and `/avatar`: main avatar, plus the server avatar when they have one; download links work
- [ ] `?banner @user`, `?sav @member`, `?mb @member`: image, or a warning when there is none
- [ ] `?servericon`, `?serverbanner`

## Restart and shutdown
- [ ] `docker compose restart bot`: no `never awaited` or `Traceback` in `docker compose logs --since 2m bot` → each cog's `cog_unload` / `cog_load`
