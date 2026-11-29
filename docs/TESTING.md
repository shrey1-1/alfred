# Discord test checklist

CI covers imports, migrations and every SQL query's tables/columns. These need a
person on the test server. Prefix on the test server is `?`. Tick items as they pass.

## Phase 1 (tested 2026-11-29, works)
- [x] Cases, mod log, warn/kick/ban/timeout, hierarchy refusals, lockdown, jail
- [ ] `?jail role @ExistingRole`, `?jail channel #existing`, `?jail log #existing`, then `?jail @alt` uses them
- [ ] `?jail message {user.mention} you have been jailed` then `?jail @alt` posts it in the jail channel

## Phase 3: Security (untested)
Use `?help <command>` to see each group's subcommands. Anti-nuke needs Alfred's role near the
top and **View Audit Log**. Run the nuke tests with an alt whose role is below Alfred's.
If something fails, the file to look at is in brackets.

- [ ] Anti-nuke setup: `?antinuke` (see subcommands): enable it, punishment ban, a log channel, the `channeldelete` and `ban` modules at threshold 2 [cogs/security/modules/antinuke/main.py]
- [ ] Simulated nuke: give the alt Manage Channels, have it delete 2+ channels fast. The alt is banned, the channels are recreated, the log channel shows "AntiNuke Event" with "Punished in: …s" [cogs/security/guardian.py]
- [ ] Time to ban with and without squall (the plan's "done when"): note "Punished in" with squall running; `sudo docker compose stop squall`, wait 20s, repeat; then `sudo docker compose start squall` [cogs/security/guardian.py, bot/slug/squall_client.py]
- [ ] Whitelist: a whitelisted user deleting channels is NOT punished [cogs/security/cache.py]
- [ ] Bot add: the alt (with Manage Server) adds a bot → the bot is kicked, the alt punished [guardian.py handle_botadd]
- [ ] Panic mode: `?panicmode` locks the text channels [antinuke/main.py]
- [ ] Anti-raid: `?antiraid`, enable mass join / account age / no avatar; join with a fresh alt [cogs/security/modules/antiraid/]
- [ ] Filter: `?filter`, enable invites, links, caps, spam, words; a non-admin alt trips each [cogs/security/modules/filter/, modules/listeners/main.py on_message]
- [ ] Verification: `?verification` enable + post the panel; the alt clicks verify and gets the role; still works after a restart [verification/]
- [ ] Quarantine: `?quarantine` a member; they rejoin and are still quarantined [quarantine/, listeners/main.py _reapply_quarantine]
- [ ] Honeypot: `?honeypot` set a channel; the alt posts there and is punished; the counter button goes up [honeypot/main.py]
- [ ] Guardian (needs the GUARDIAN_KEY setting: `openssl rand -base64 32`): `?guardian` set a master password/2FA; giving a role Administrator is reverted until confirmed by DM [cogs/security/guardianPW.py, modules/guardian/main.py]
- [ ] Extra owner: `?extraowner add @user`; they bypass anti-nuke and filters [extraowner/main.py]
- [ ] Role snapshots: `?snapshot` (see subcommands) [antinuke/snapshot.py]
- [ ] Anti-bot: `?antibot`, protect a channel; a bot posting there is deleted [cogs/setup/modules/antibot/, listeners/antibot.py]
- [ ] Bot-only: `?botonly` a channel; a non-mod human's message there is deleted [cogs/setup/modules/botonly/, listeners/botonly.py]
- [ ] Mod actions in the server log: with `?logging` set for "Bot Moderation Actions", a `?warn` shows up there (was silently broken) [cogs/moderation/__init__.py log()]

## Jail durations (fixed 2026-11-30, untested)
- [ ] `?jail @alt 2m test`: reply and DM say "for 2m (released in 2 minutes)"
- [ ] `?jail list` shows when the alt is released
- [ ] Within ~3 minutes: alt has its roles back, an unjail case is in the mod log, the jail log has an entry, the alt gets a DM
- [ ] If not released: `sudo docker compose logs bot | grep -i tempjail` shows why (paste it)

## Fixed after audit 2026-11-30 (untested)
- [ ] Give the alt a role, alt leaves and rejoins, `?role restore @alt` gives it back (also after a bot restart)
- [ ] `?nickname force @alt Bob`, alt changes nickname, it snaps back to Bob
- [ ] `?role icon @Role <link to a .webp or .jpg>` sets the icon (needs boost level 2)
- [ ] `?pagination create rules`, `?pagination add rules {embed}$v{title: Page 1}` (twice), `?pagination send rules #channel`: the arrows flip pages, also after a restart
- [ ] Giveaway with an invite requirement: only works once invite tracking exists (not ported yet)

## Appeals (untested)
- [ ] `?appeals set #appeals`, then `?ban @alt test`: the alt's DM has an "Appeal this ban" button
- [ ] Alt submits the form: the appeal appears in #appeals with Accept/Deny
- [ ] Restart the bot, then press Accept: alt is unbanned, an unban case is logged, alt gets a DM
- [ ] Ban again, appeal, press Deny: alt gets a "denied" DM; a second appeal for that ban is refused
- [ ] Someone without Ban Members presses Accept: refused

## No-prefix and multi-emoji (untested)
- [ ] As an admin: `?noprefix`, then `ping` (no prefix) replies; `noprefix` turns it off
- [ ] Remove your Administrator role: `ping` without prefix stops working
- [ ] A non-admin can't run `?noprefix`
- [ ] `?emoji add many :a: :b: :c:` (emojis from another server) adds all three; also try replying to a message with `?emoji many`

## Help (untested)
- [ ] `?help`: four categories with counts; the dropdown opens each; ◀ ▶ page through Server setup
- [ ] `?help jail` lists all jail subcommands; `?help emoji add` shows `many`; `?help moderation` opens that category
- [ ] `/help` works the same; someone else can't click your help buttons

## Phase 2 (untested)
Each feature: configure it, restart the bot (`sudo docker compose restart bot`), confirm it still works.

- [ ] Welcome / goodbye / join DM: `?welcome`, `?goodbye`, `?joindm` (see each one's subcommands), then join/leave with the alt
- [ ] Auto-role: `?autorole add @Role`, alt rejoins and gets it
- [ ] Boost messages: `?boost` (needs a booster to fully test)
- [ ] Reaction roles: `?reactionrole`; button roles: `?buttonrole`
- [ ] Vanity roles: `?vanity`; booster roles: `?boosterrole`
- [ ] Auto-responder: `?autoresponder add hello Hi there`, alt says "hello"
- [ ] Auto-react: `?autoreact add hello 👋`, then say "hello" (fixed 2026-11-30: was failing silently)
- [ ] Custom command: `?customcommand` / `?cc`, then run it
- [ ] Tags: `?tag create`, `?tag <name>`
- [ ] Embed builder: `?embed`
- [ ] Sticky message: `?stickymessage`
- [ ] Alias: `?alias add b ban`, then `?b @alt`
- [ ] Restrict / disable commands: `?restrictcmd`, `?disablecmd`
- [ ] Starboard: `?starboard`, star a message
- [ ] Suggestions: `?suggestions`, then `?suggest something`, vote with the buttons, restart, vote again
- [ ] Giveaway: `?giveaway start 1m 1 prize`, enter with the alt, restart before it ends, winner still drawn
- [ ] Timer (repeating message): `?timer`
- [ ] Counters: `?counter` (member count channel name updates)
- [ ] Bump reminder: `?bump`
- [ ] Logging: `?logging` / `?log`, then edit/delete a message and join/leave with the alt
- [ ] Backup: `?backup create`, `?backup list` (restore on a throwaway server only)
