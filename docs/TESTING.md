# Discord test checklist

CI covers imports, migrations and every SQL query's tables/columns. These need a
person on the test server. Prefix on the test server is `?`. Tick items as they pass.

## Phase 1 (tested 2026-11-29, works)
- [x] Cases, mod log, warn/kick/ban/timeout, hierarchy refusals, lockdown, jail
- [ ] `?jail role @ExistingRole`, `?jail channel #existing`, `?jail log #existing`, then `?jail @alt` uses them
- [ ] `?jail message {user.mention} you have been jailed` then `?jail @alt` posts it in the jail channel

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
