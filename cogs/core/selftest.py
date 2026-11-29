"""Owner-only smoke test: run every read-only command that needs no arguments
and report which ones crash. Commands that change things (ban, lockdown,
delete, restore...) are never run; their names aren't in SAFE_NAMES.
"""

import asyncio
import copy
import logging
import traceback

import discord
from discord.ext import commands

log = logging.getLogger(__name__)

# Subcommand names that only display things. Anything else is never invoked.
SAFE_NAMES = {
    "list", "ls", "show", "config", "view", "settings", "status", "info",
    "about", "ping", "invite", "prefix", "help", "modlog", "appeals",
}  # fmt: skip
TIMEOUT = 20


def safe_commands(bot: commands.Bot) -> list[commands.Command]:
    """Read-only commands with no required arguments."""
    out = []
    for cmd in bot.walk_commands():
        if cmd.hidden or cmd.name not in SAFE_NAMES:
            continue
        if any(p.required for p in cmd.clean_params.values()):
            continue
        out.append(cmd)
    return sorted(out, key=lambda c: c.qualified_name)


async def run_one(ctx: commands.Context, cmd: commands.Command) -> tuple[str, str]:
    """Returns (outcome, detail). Outcome: ok, skipped, timeout or failed."""
    msg = copy.copy(ctx.message)
    msg.content = f"{ctx.prefix}{cmd.qualified_name}"
    sub = await ctx.bot.get_context(msg)
    if sub.command is None:
        return "failed", "command didn't resolve"
    try:
        await asyncio.wait_for(sub.command.invoke(sub), TIMEOUT)
    except commands.CheckFailure as e:
        return "skipped", f"check: {e}"
    except commands.UserInputError as e:
        return "skipped", f"input: {e}"
    except TimeoutError:
        return "timeout", f"no result in {TIMEOUT}s (may be waiting for a click)"
    except commands.CommandInvokeError as e:
        err = e.original
        log.error(
            "selftest %s failed\n%s", cmd.qualified_name, "".join(traceback.format_exception(err))
        )
        return "failed", f"{type(err).__name__}: {err}"[:300]
    except Exception as e:  # noqa: BLE001 - the point is to report everything
        log.exception("selftest %s failed", cmd.qualified_name)
        return "failed", f"{type(e).__name__}: {e}"[:300]
    return "ok", ""


async def selftest(ctx: commands.Context) -> None:
    cmds = safe_commands(ctx.bot)
    await ctx.send(
        f"Running {len(cmds)} read-only commands here. Expect a burst of messages; "
        "the report comes last. Nothing is changed."
    )
    results: dict[str, list[str]] = {"ok": [], "skipped": [], "timeout": [], "failed": []}
    for cmd in cmds:
        outcome, detail = await run_one(ctx, cmd)
        results[outcome].append(f"`{cmd.qualified_name}`" + (f" — {detail}" if detail else ""))

    failed = results["failed"]
    e = discord.Embed(
        title="Self-test",
        color=discord.Color.red() if failed else discord.Color.green(),
        description=(
            f"✅ {len(results['ok'])} ok · ❌ {len(failed)} failed · "
            f"⏭️ {len(results['skipped'])} skipped · ⏱️ {len(results['timeout'])} timed out"
        ),
    )
    for name in ("failed", "timeout", "skipped"):
        lines = results[name]
        if lines:
            text = "\n".join(lines)
            if len(text) > 1024:
                text = text[:1000] + "\n… (full list in the bot log)"
            e.add_field(name=name.title(), value=text, inline=False)
    log.info("selftest results: %s", {k: len(v) for k, v in results.items()})
    for line in failed:
        log.info("selftest failed: %s", line)
    await ctx.send(embed=e)
