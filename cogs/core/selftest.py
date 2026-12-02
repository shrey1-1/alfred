"""Owner-only smoke test that reports which commands crash.

`selftest` runs every read-only command that needs no arguments. Nothing changes.
Only commands that haven't passed before are run (new ones, or ones that failed);
passes are kept in the selftest_passed table. `selftest all` re-checks everything.

`selftest full` also builds a sandbox (a private channel, a role and a message in that
channel) and runs SCENARIOS against it: setup, config and channel/role tools. Every
scenario only touches the sandbox or a name unique to the test, and its undo lines
always run. Commands aimed at members (ban, kick, mute, jail, ...) are never run.
"""

import asyncio
import copy
import logging
import re
import traceback

import discord
from discord.ext import commands

from bot.errors import UserError

log = logging.getLogger(__name__)

# Subcommand names that only display things. Anything else is never invoked.
SAFE_NAMES = {
    "list", "ls", "show", "config", "view", "settings", "status", "info",
    "about", "ping", "invite", "prefix", "help", "modlog", "appeals",
}  # fmt: skip
TIMEOUT = 20
SANDBOX = "alfred-selftest"
EMOJI = "🧪"

# (steps, undo). Placeholders: {ch} sandbox channel, {msg} link to a message in it,
# {me} the owner running the test, {role} a role that features may hand to members
# (autorole, rewards, reaction roles), {secrole} a second role that is never given to
# anyone and is the only one given security powers (antinuke staff, command access), so a
# member who picks up {role} mid-test never gains privileges.
# Keys are the sandbox or "alfredst*" names, so existing settings are never overwritten.
# Steps that fail are reported; undo still runs. tests/test_core.py checks this list.
SCENARIOS: list[tuple[list[str], list[str]]] = [
    # read-only commands that need an argument
    (["history {me}", "warnings {me}", "welcome view {ch}"], []),
    (["boost test {ch}", "goodbye test {ch}"], []),
    # server setup
    (["alias add alfredst ping", "alias view alfredst", "alias list"], ["alias remove alfredst"]),
    (["autoresponder add alfredst, hi", "autoresponder list"], ["autoresponder remove alfredst"]),
    (["autoreact add alfredst, " + EMOJI, "autoreact list"], ["autoreact remove alfredst"]),
    (["autoreact channel add {ch}, " + EMOJI], ["autoreact channel remove {ch}"]),
    (["autoreact role add {role}, " + EMOJI], ["autoreact role remove {role}"]),
    (["autorole humans add {role}", "autorole humans list"], ["autorole humans remove {role}"]),
    (["botonly add {ch}", "botonly list"], ["botonly remove {ch}"]),
    (["disable commands add invite"], ["disable commands remove invite"]),
    (
        ["restrictcommand add invite {secrole}", "restrictcommand list"],
        ["restrictcommand remove invite {secrole}"],
    ),  # fmt: skip
    (["logging ignore add {ch}", "logging ignore list"], ["logging ignore remove {ch}"]),
    (
        [
            "pagination create alfredst",
            "pagination add alfredst {embed}$v{title: Page 1}",
            "pagination add alfredst {embed}$v{title: Page 2}",
            "pagination send alfredst {ch}",
        ],
        ["pagination delete alfredst"],
    ),  # fmt: skip
    (["starboard create alfredst {ch} " + EMOJI + " 5"], ["starboard delete alfredst"]),
    (["stickymessage add {ch} Self-test sticky"], ["stickymessage remove {ch}"]),
    (
        [
            "embed create {ch} {embed}$v{title: Self-test}",
            "embed save alfredst {embed}$v{title: Self-test}",
            "embed list",
        ],
        ["embed delete alfredst"],
    ),  # fmt: skip
    (["reactionrole add {msg} " + EMOJI + " {role}"], ["reactionrole remove {msg} " + EMOJI]),
    (["tag reward add {role}"], ["tag reward remove {role}"]),
    (["vanity reward add {role}"], ["vanity reward remove {role}"]),
    # security
    (["filter add alfredstword", "filter list"], ["filter remove alfredstword"]),
    (
        ["antinuke staff add {secrole}", "antinuke staff list"],
        ["antinuke staff remove {secrole}"],
    ),  # fmt: skip
    (
        ["antinuke rolelock add {secrole}", "antinuke rolelock list"],
        ["antinuke rolelock remove {secrole}"],
    ),  # fmt: skip
    # tickets and applications (config only; opening a ticket needs a person to click)
    (
        [
            "ticket topic add alfredst",
            "ticket topic description alfredst Self-test topic",
            "ticket topic emoji alfredst " + EMOJI,
            "ticket support add alfredst {secrole}",
            "ticket support list",
            "ticket topics",
        ],
        ["ticket support remove alfredst {secrole}", "ticket topic remove alfredst"],
    ),  # fmt: skip
    (
        [
            "ticket forms create alfredst",
            "ticket forms field add alfredst Name name short_text yes",
            "ticket forms fields alfredst",
        ],
        ["ticket forms delete alfredst"],
    ),  # fmt: skip
    (
        ["ticket panelconfig create alfredst", "ticket panelconfig channel alfredst {ch}"],
        ["ticket panelconfig delete alfredst"],
    ),  # fmt: skip
    (
        [
            "application create alfredst",
            "application option label alfredst Self-test",
            "application settings alfredst",
        ],
        ["application delete alfredst"],
    ),  # fmt: skip
    # leveling and stats: the image commands exercise bot/render.py
    (
        [
            "level {me}",
            "level leaderboard",
            "level voice leaderboard",
            "messages {me}",
            "messages leaderboard",
            "vctime {me}",
            "vctime leaderboard",
            "user {me}",
            "server",
            "me",
            "rankings",
            "chart joins",
            "chart leaves",
            "chart voice",
            "chart messages {ch}",
            "chart combined",
            "streaks leaderboard",
        ],
        [],
    ),  # fmt: skip
    (["level ignore add {ch}", "level ignore list"], ["level ignore remove {ch}"]),
    (
        ["level rewards add 9999 {role}", "level rewards list"],  # level nobody reaches
        ["level rewards remove {role}"],
    ),  # fmt: skip
    (
        ["level rolemultiplier add {role} 1.5", "level multipliers"],
        ["level rolemultiplier remove {role}"],
    ),  # fmt: skip
    (["stats ignore {ch}", "stats ignored"], ["stats unignore {ch}"]),
    # economy, games, family, roleplay: views only (they read your own account)
    (
        [
            "balance",
            "inventory",
            "networth",
            "achievements",
            "boosts",
            "cooldown",
            "transactions",
            "reputation",
            "wanted",
            "econ profile",
            "leaderboard",
            "shares portfolio",
            "shares top",
            "company top",
            "invest hot",
            "quest leaderboard",
            "tictactoe stats",
            "tictactoe leaderboard",
            "blacktea stats",
            "blacktea leaderboard",
            "children",
            "parent",
            "partner",
            "familysize",
            "tree",
            "randomhex",
            "wouldyourather",
            "hug",
        ],
        [],
    ),  # fmt: skip
    # role and channel tools, on the sandbox only
    (["role color {role} #FF8800", "role hoist {role}", "role mentionable {role}"], []),
    (["role create alfred-selftest-tmp"], ["role delete alfred-selftest-tmp"]),
    (["topic {ch} Self-test topic"], ["topic remove {ch}"]),
    (["slowmode {ch} 5s"], ["slowmode disable {ch}"]),
    (["nsfw {ch}"], []),
    (["lockdown {ch} self-test"], ["unlockdown {ch} self-test"]),
]


# Named like a read-only command but not one ("list" as a verb).
NOT_READ_ONLY = {
    "shares list",  # puts the server on the share market
}


def safe_commands(bot: commands.Bot) -> list[commands.Command]:
    """Read-only commands with no required arguments."""
    out = []
    for cmd in bot.walk_commands():
        if cmd.hidden or cmd.name not in SAFE_NAMES or cmd.qualified_name in NOT_READ_ONLY:
            continue
        if any(p.required for p in cmd.clean_params.values()):
            continue
        out.append(cmd)
    return sorted(out, key=lambda c: c.qualified_name)


def resolve(bot: commands.Bot, line: str) -> commands.Command | None:
    """The command a line runs (longest matching name), or None."""
    cmd = None
    lookup = bot.all_commands
    for word in line.split():
        nxt = lookup.get(word)
        if nxt is None:
            break
        cmd = nxt
        lookup = getattr(nxt, "all_commands", {})
    return cmd


async def run_line(ctx: commands.Context, line: str) -> tuple[str, str]:
    """Run `line` (no prefix) as the invoker. Returns (outcome, detail):
    ok, skipped, timeout or failed."""
    msg = copy.copy(ctx.message)
    msg.content = f"{ctx.prefix}{line}"
    sub = await ctx.bot.get_context(msg)
    if sub.command is None:
        return "failed", "command didn't resolve"
    try:
        await asyncio.wait_for(sub.command.invoke(sub), TIMEOUT)
    except commands.CheckFailure as e:
        return "skipped", f"check: {e}"
    except (commands.UserInputError, UserError) as e:
        return "skipped", f"input: {e}"
    except commands.CommandOnCooldown as e:
        return "skipped", f"cooldown {e.retry_after:.0f}s"
    except TimeoutError:
        return "timeout", f"no result in {TIMEOUT}s (may be waiting for a click)"
    except commands.CommandInvokeError as e:
        err = e.original
        log.error("selftest %s failed\n%s", line, "".join(traceback.format_exception(err)))
        return "failed", f"{type(err).__name__}: {err}"[:300]
    except Exception as e:  # noqa: BLE001 - the point is to report everything
        log.exception("selftest %s failed", line)
        return "failed", f"{type(e).__name__}: {e}"[:300]
    return "ok", ""


async def run_one(ctx: commands.Context, cmd: commands.Command) -> tuple[str, str]:
    return await run_line(ctx, cmd.qualified_name)


async def _make_sandbox(ctx: commands.Context):
    guild = ctx.guild
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    reason = f"self-test by {ctx.author}"
    channel = await guild.create_text_channel(SANDBOX, overwrites=overwrites, reason=reason)
    role = await guild.create_role(name=SANDBOX, reason=reason)
    secrole = await guild.create_role(name=f"{SANDBOX}-sec", reason=reason)  # never assigned
    message = await channel.send("Self-test message. This channel is deleted when the test ends.")
    return channel, role, secrole, message


async def _remove_sandbox(guild: discord.Guild) -> list[str]:
    """Delete every channel and role whose name starts with the sandbox name."""
    problems = []
    targets = [c for c in guild.channels if c.name.startswith(SANDBOX)]
    targets += [r for r in guild.roles if r.name.startswith(SANDBOX)]
    for t in targets:
        try:
            await t.delete(reason="self-test cleanup")
        except discord.HTTPException as e:
            problems.append(f"couldn't delete {t.name}: {e}")
    return problems


def fill(line: str, fields: dict[str, str]) -> str:
    """Swap {ch}/{role}/{secrole}/{msg}/{me}; TagScript like {embed}$v{title: x} is left alone."""
    for key, value in fields.items():
        line = line.replace("{" + key + "}", value)
    return line


async def _record(results, ctx, line, fields, passed_now):
    outcome, detail = await run_line(ctx, fill(line, fields))
    results[outcome].append(f"`{line}`" + (f" — {detail}" if detail else ""))
    if outcome == "ok":
        passed_now.append(line)


FIELD_LIMIT = 1024  # Discord's limit for an embed field's value
MORE = "\n… (full list in the bot log)"


def field_text(lines: list[str]) -> str:
    """The lines joined, cut so the result (with the "full list" note) fits a field."""
    text = "\n".join(lines)
    if len(text) <= FIELD_LIMIT:
        return text
    return text[: FIELD_LIMIT - len(MORE)].rsplit("\n", 1)[0] + MORE


def redact(line: str) -> str:
    """A failure line without the error message, for admins who aren't the bot owner:
    error text can name tables and internals. The full line is in the bot log."""
    return re.sub(r" — (\w+):.*$", r" — \1 (details in the bot log)", line, flags=re.S)


def untested(cmds, scenarios, passed: set[str]):
    """What hasn't passed a self-test yet. Keys are a command's name, or a scenario line
    as written in SCENARIOS. A scenario runs again whole if any of its lines is new or
    didn't pass, since its steps depend on each other."""
    return (
        [c for c in cmds if c.qualified_name not in passed],
        [(s, u) for s, u in scenarios if not set(s + u) <= passed],
    )


async def selftest(ctx: commands.Context, full: bool = False, everything: bool = False) -> None:
    owner = await ctx.bot.is_owner(ctx.author)
    db = ctx.bot.db
    passed = set()
    if not everything:
        passed = {r["key"] for r in await db.fetch("SELECT key FROM selftest_passed")}
    cmds, scenarios = untested(safe_commands(ctx.bot), SCENARIOS if full else [], passed)
    if not cmds and not scenarios:
        await ctx.send(
            "Nothing new to test: everything passed before. "
            f"`{ctx.clean_prefix}selftest {'full ' if full else ''}all` re-checks everything."
        )
        return
    scope = "" if everything else "new or previously failing "
    if full:
        steps = sum(len(s) + len(u) for s, u in scenarios)
        intro = (
            f"Running {len(cmds)} {scope}read-only commands, then {steps} commands against "
            f"a private `#{SANDBOX}` channel and two `@{SANDBOX}` roles that are deleted "
            "afterwards. No member is targeted. Expect a burst of messages; the report comes last."
        )
    else:
        intro = (
            f"Running {len(cmds)} {scope}read-only commands here. Expect a burst of "
            "messages; the report comes last. Nothing is changed."
        )
    await ctx.send(intro)
    results: dict[str, list[str]] = {"ok": [], "skipped": [], "timeout": [], "failed": []}
    passed_now: list[str] = []
    for cmd in cmds:
        outcome, detail = await run_one(ctx, cmd)
        results[outcome].append(f"`{cmd.qualified_name}`" + (f" — {detail}" if detail else ""))
        if outcome == "ok":
            passed_now.append(cmd.qualified_name)

    if scenarios:
        try:
            channel, role, secrole, message = await _make_sandbox(ctx)
        except discord.HTTPException as e:
            results["failed"].append(
                f"sandbox — couldn't create it ({e}); needs Manage Channels and Manage Roles"
            )
            results["failed"] += await _remove_sandbox(ctx.guild)  # whatever was half-made
        else:
            fields = {
                "ch": channel.mention,
                "role": role.mention,
                "secrole": secrole.mention,
                "msg": message.jump_url,
                "me": ctx.author.mention,
            }
            try:
                for steps, undo in scenarios:
                    try:
                        for line in steps:
                            await _record(results, ctx, line, fields, passed_now)
                    finally:
                        for line in undo:
                            await _record(results, ctx, line, fields, passed_now)
            finally:
                results["failed"] += await _remove_sandbox(ctx.guild)

    await db.executemany(
        "INSERT INTO selftest_passed (key) VALUES ($1)"
        " ON CONFLICT (key) DO UPDATE SET passed_at = now()",
        [(k,) for k in passed_now],
    )
    failed = results["failed"]
    e = discord.Embed(
        title="Self-test" + (" (full)" if full else "") + ("" if everything else " — new only"),
        color=discord.Color.red() if failed else discord.Color.green(),
        description=(
            f"✅ {len(results['ok'])} ok · ❌ {len(failed)} failed · "
            f"⏭️ {len(results['skipped'])} skipped · ⏱️ {len(results['timeout'])} timed out"
        ),
    )
    for name in ("failed", "timeout", "skipped"):
        lines = results[name]
        if lines:
            if name == "failed" and not owner:
                lines = [redact(line) for line in lines]
            e.add_field(name=name.title(), value=field_text(lines), inline=False)
    log.info("selftest results: %s", {k: len(v) for k, v in results.items()})
    for name in ("failed", "timeout", "skipped"):
        for line in results[name]:
            log.info("selftest %s: %s", name, line)
    await ctx.send(embed=e)
