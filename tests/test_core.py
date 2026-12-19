import os

import discord.http
import pytest
from discord.ext import commands

from bot import config, db, errors, squall


def test_config(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    monkeypatch.setenv("OWNER_IDS", "1, 2,")
    monkeypatch.setenv("ERROR_LOG_CHANNEL_ID", "")
    monkeypatch.setenv("SQUALL_URL", "http://squall:7777/")
    cfg = config.load()
    assert cfg.owner_ids == {1, 2}
    assert cfg.error_log_channel_id is None
    assert cfg.squall_url == "http://squall:7777"
    assert "p%40ss%2Fword@" in cfg.postgres_dsn

    monkeypatch.delenv("DISCORD_TOKEN")
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN"):
        config.load()


async def test_squall_fallback(monkeypatch):
    monkeypatch.setattr(discord.http.Route, "BASE", squall.DIRECT)

    async def up(_):
        return True

    async def down(_):
        return False

    monkeypatch.setattr(squall, "healthy", up)
    await squall.check("http://squall:7777")
    assert discord.http.Route("GET", "/users/@me").url == "http://squall:7777/api/v10/users/@me"
    assert squall.using_squall()

    # Webhook and interaction calls skip squall even while it is up.
    import discord.webhook.async_ as wh

    monkeypatch.setattr(wh, "Route", wh.Route)
    squall.direct_webhooks()
    cb = wh.Route("POST", "/interactions/{id}/{t}/callback", id=1, t="x")
    assert cb.url == "https://discord.com/api/v10/interactions/1/x/callback"

    monkeypatch.setattr(squall, "healthy", down)
    await squall.check("http://squall:7777")
    assert discord.http.Route("GET", "/users/@me").url == "https://discord.com/api/v10/users/@me"


async def test_squall_unreachable_is_unhealthy():
    assert await squall.healthy("http://127.0.0.1:9") is False


def test_error_messages():
    assert errors.user_message(commands.CommandNotFound()) == ""
    missing = errors.user_message(commands.MissingPermissions(["manage_guild"]))
    assert "Manage Server" in missing
    assert errors.user_message(ValueError("bug")) is None
    wrapped = commands.CommandInvokeError(ValueError("bug"))
    assert isinstance(errors.unwrap(wrapped), ValueError)


DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")
async def test_migrations_and_settings_survive_restart():
    pool = await db.connect(DB_URL, 1, 2)
    try:
        await pool.execute("DROP TABLE IF EXISTS guild_settings, cases, schema_migrations")
        assert (await db.migrate(pool))[0] == "001_core.sql"
        assert await db.migrate(pool) == []  # idempotent

        settings = db.GuildSettings(pool)
        assert await settings.get(42, "prefix") is None
        await settings.set(42, "prefix", "?")
        with pytest.raises(KeyError):
            await settings.get(42, "prefix; DROP TABLE cases")
    finally:
        await pool.close()

    # A fresh pool and cache stand in for a restart.
    pool = await db.connect(DB_URL, 1, 2)
    try:
        assert await db.GuildSettings(pool).get(42, "prefix") == "?"
    finally:
        await pool.close()


async def test_all_cogs_load(monkeypatch):
    """Every feature package imports and registers without name clashes."""
    import pkgutil

    import cogs
    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)
    assert {"Core", "Moderation", "ModTools"} <= set(bot.cogs)
    assert bot.get_command("lockdown") and bot.get_command("jail") and bot.get_command("ban")
    await bot.close()


async def test_slash_commands_fit_discord_limits(monkeypatch):
    """Discord rejects the whole slash sync if any one command breaks these."""
    import pkgutil

    from discord import app_commands

    import cogs
    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)
    bad = []
    for cmd in bot.tree.walk_commands():
        if not 1 <= len(cmd.description) <= 100 or len(cmd.name) > 32:
            bad.append(f"{cmd.qualified_name}: description {len(cmd.description)} chars")
        if isinstance(cmd, app_commands.Command):
            for p in cmd.parameters:
                if not 1 <= len(p.description) <= 100 or len(p.choices) > 25:
                    bad.append(f"{cmd.qualified_name} {p.name}: description or choices")
    assert not bad, bad
    await bot.close()


async def test_noprefix_only_for_opted_in_admins(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import discord

    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    bot._noprefix = {1: {10}}  # user 10 opted in on server 1

    def msg(user_id, admin):
        author = MagicMock(spec=discord.Member)
        author.id = user_id
        author.guild_permissions = discord.Permissions(administrator=admin)
        return SimpleNamespace(guild=SimpleNamespace(id=1), author=author)

    assert await bot.uses_noprefix(msg(10, admin=True))
    assert not await bot.uses_noprefix(msg(10, admin=False))  # lost Administrator
    assert not await bot.uses_noprefix(msg(11, admin=True))  # never opted in
    bot.owner_ids = {10}
    assert await bot.uses_noprefix(msg(10, admin=False))  # bot owner needs no Administrator
    await bot.close()


async def test_help_lists_every_command_within_discord_limits(monkeypatch):
    import pkgutil

    import cogs
    from bot.main import Alfred
    from cogs.core import help as h

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)

    def ok(e):
        assert len(e.description or "") <= 4096 and len(e.fields) <= 25 and len(e) <= 6000
        assert all(len(f.value) <= 1024 for f in e.fields)

    ok(h.overview(bot, "?"))
    listed = set()
    for name, _, cmds in h.categories(bot):
        # a category page lists its main commands, 25 at a time (one dropdown's worth)
        for page in range(-(-len(cmds) // h.CHUNK)):
            embed = h.category_page(name, "?", cmds, page)
            ok(embed)
            listed |= {
                c.qualified_name for c in cmds if f"`?{c.qualified_name}`" in embed.description
            }
        # a main command's page lists everything under it, every level deep
        for cmd in cmds:
            for embed in h.command_pages("?", cmd):
                ok(embed)
                text = "\n".join(f.value for f in embed.fields)
                listed |= {
                    c.qualified_name for c in h.every([cmd]) if f"`?{c.qualified_name}`" in text
                }
    hidden = lambda c: c.hidden or (c.parent is not None and hidden(c.parent))  # noqa: E731
    assert listed == {c.qualified_name for c in bot.walk_commands() if not hidden(c)}
    await bot.close()


async def test_help_browses_category_then_command(monkeypatch):
    """Choose a category, then one of its main commands, then see all of its
    subcommands; Back returns to the category."""
    import pkgutil

    import discord

    import cogs
    from bot.main import Alfred
    from cogs.core import help as h

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)

    def selects(view):
        return [i for i in view.children if isinstance(i, discord.ui.Select)]

    def buttons(view):
        return {i.label: i for i in view.children if isinstance(i, discord.ui.Button)}

    view = h.HelpView(bot, 1, "?")
    view.render()
    assert len(selects(view)) == 1  # overview: only the category dropdown

    view.open_category("Economy")  # 70 main commands: more than one dropdown holds
    view.render()
    category, commands_ = selects(view)
    assert len(commands_.options) == h.CHUNK and "1-25 of" in commands_.placeholder
    assert set(buttons(view)) == {"◀", "▶"} and buttons(view)["◀"].disabled

    view.open_command(bot.get_command("ticket option trainee"))  # deep in another category
    embed = view.render()
    assert view.category == "Server setup"
    assert "Back to Server setup" in buttons(view)
    assert "`?ticket option trainee add`" in "\n".join(f.value for f in embed.fields)
    for select in selects(view):  # Discord's limits for select options
        assert len(select.options) <= 25
        for opt in select.options:
            assert 1 <= len(opt.value) <= 100 and 1 <= len(opt.label) <= 100
            assert opt.description is None or len(opt.description) <= 100
    await bot.close()


async def test_selftest_only_runs_read_only_commands(monkeypatch):
    import pkgutil

    import cogs
    from bot.main import Alfred
    from cogs.core.selftest import SAFE_NAMES, safe_commands

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)
    cmds = safe_commands(bot)
    assert len(cmds) > 40
    assert all(c.name in SAFE_NAMES for c in cmds)
    names = {c.qualified_name for c in cmds}
    assert not names & {
        "ban", "kick", "lockdown", "backup restore", "jail reset", "purge", "shares list",
    }  # fmt: skip
    await bot.close()


# Commands that act on members or wipe data; `selftest full` must never run them.
NEVER_RUN = {
    "ban", "unban", "softban", "hardban", "kick", "timeout", "untimeout", "mute", "unmute",
    "warn", "jail", "unjail", "chatban", "vcban", "quarantine", "purge", "nuke", "massban",
    "role add", "role remove", "role all", "role humans", "role bots", "nickname",
    "lockdown all", "unlockdown all", "backup", "extraowner", "guardian", "panicmode",
    "ticket close", "ticket blacklist", "ticket reset", "ticket settings reset", "ticket setup",
    "ticket admin", "ticket allow", "ticket move", "ticket profiles clear", "apply",
    "level reset", "level set", "level rewards reset", "level rewards sync", "messages add",
    "messages remove", "messages set", "messages reset", "messages resetall", "streaks claim",
    "streaks restore", "daily", "work", "beg", "crime", "rob", "heist", "pay", "give",
    "deposit", "withdraw", "gamble", "bet", "slots", "blackjack", "roulette", "coinflip",
    "shares buy", "shares sell", "shares list", "marry", "divorce", "adopt", "disown",
    "emancipate", "runaway",
}  # fmt: skip
SECURITY_ROOTS = {
    "antinuke", "antiraid", "filter", "restrictcommand", "disable", "guardian", "ticket",
}  # fmt: skip
ROLE_GRANTING_ROOTS = {
    "autorole", "reactionrole", "buttonrole", "vanity", "tag", "boosterrole", "application",
    "level", "streaks",
}  # fmt: skip
# commands with no undo in SCENARIOS that only display things (checked to issue no
# INSERT/UPDATE/DELETE when added)
READ_ONLY = {
    "history", "warnings", "level", "level leaderboard", "level voice leaderboard",
    "messages", "messages leaderboard", "vctime", "vctime leaderboard", "user", "server",
    "me", "rankings", "chart joins", "chart leaves", "chart voice", "chart combined",
    "streaks leaderboard", "balance", "inventory", "networth", "achievements", "boosts",
    "cooldown", "transactions", "reputation", "wanted", "econ profile", "leaderboard",
    "shares portfolio", "shares top", "company top", "invest hot", "quest leaderboard",
    "tictactoe stats", "tictactoe leaderboard", "blacktea stats", "blacktea leaderboard",
    "children", "parent", "partner", "familysize", "tree", "randomhex", "wouldyourather",
    "hug",
}  # fmt: skip


async def test_selftest_full_scenarios_are_real_and_safe(monkeypatch):
    import pkgutil

    import cogs
    from bot.main import Alfred
    from cogs.core.help import command_pages
    from cogs.core.selftest import SANDBOX, SCENARIOS, fill, resolve

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)

    fields = {"ch": "<#1>", "role": "<@&2>", "secrole": "<@&5>", "msg": "https://x/3", "me": "<@4>"}
    for steps, undo in SCENARIOS:
        for line in steps + undo:
            cmd = resolve(bot, line)
            assert cmd is not None, f"{line!r} doesn't resolve to a command"
            name = cmd.qualified_name
            bad = {n for n in NEVER_RUN if name == n or name.startswith(n + " ")}
            assert not bad, f"{line!r} runs {name}, which selftest must never run"
            text = fill(line, fields)
            assert not {"{ch}", "{role}", "{secrole}", "{me}"} & set(text.split())
            # anything that takes a member must point at the owner, never someone else
            rest = text.replace("<@4>", "").replace("<@&2>", "").replace("<@&5>", "")
            assert "@" not in rest or "embed" in text
            # security powers only ever go to {secrole}, which nothing hands to members
            if name.split()[0] in SECURITY_ROOTS:
                assert "{role}" not in line, f"{line!r} gives the assignable role security powers"
            if name.split()[0] in ROLE_GRANTING_ROOTS:
                assert "{secrole}" not in line, f"{line!r} could hand the security role out"
        if not undo:  # nothing to restore, so every line must be read-only or sandbox-only
            for line in steps:
                sandbox_only = any(p in line for p in ("{ch}", "{role}", "{secrole}"))
                assert sandbox_only or resolve(bot, line).qualified_name in READ_ONLY, (
                    f"{line!r} has no undo but may change server settings"
                )
    # the cleanup deletes by name prefix, so temp roles must share it
    assert all(SANDBOX in line for s, u in SCENARIOS for line in s + u if "role create" in line)

    # help renders for every command (catches broken docstrings/signatures)
    for cmd in bot.walk_commands():
        for page in command_pages("?", cmd):
            assert len(page) <= 6000
    await bot.close()


async def test_memstore_matches_what_slug_code_expects():
    from bot.slug.memstore import MemoryRedis, RateLimiter

    r = MemoryRedis()
    assert await r.get("k") is None
    assert await r.set("k", 5) and await r.get("k") == "5"
    assert await r.set("k", 6, nx=True) is None and await r.get("k") == "5"  # nx: keep existing
    assert await r.incr("n") == 1 and await r.incr("n") == 2 and await r.decr("n") == 1
    assert await r.getdel("k") == "5" and await r.get("k") is None
    await r.set("t", "x", ex=0.01)
    import asyncio

    await asyncio.sleep(0.02)
    assert await r.get("t") is None  # expired

    rl = RateLimiter()
    assert not await rl.is_rate_limited("u", limit=2, window=60)
    assert not await rl.is_rate_limited("u", limit=2, window=60)
    assert await rl.is_rate_limited("u", limit=2, window=60)
    assert not await rl.is_rate_limited("other", limit=2, window=60)


async def test_bot_has_every_attribute_ported_code_uses(monkeypatch):
    """slug code calling bot.<x> that Alfred lacks fails silently inside try/except
    (that's how auto-react broke). Catch it here instead."""
    import pathlib
    import re

    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    set_at_runtime = {
        "settings",
        "_bulk_delete_cache",
        "_counter_loop_task",
        "_log_webhook_fail_until",
    }
    used = {}
    for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot/slug").rglob("*.py")]:
        for name in re.findall(
            r"\b(?:self\.bot|ctx\.bot|interaction\.client)\.([A-Za-z_]\w*)", path.read_text()
        ):
            used.setdefault(name, str(path))
    missing = {k: v for k, v in used.items() if not hasattr(bot, k) and k not in set_at_runtime}
    assert not missing, missing
    await bot.close()


def test_no_placeholders_left():
    """Phases 4 and 5 replaced every "not available yet" stand-in with real code."""
    from bot.slug import compat
    from cogs.setup.modules import _header
    from cogs.setup.tickets import utils, views

    assert _header.is_ticket_channel is utils.is_ticket_channel
    assert _header.TicketControlView is views.TicketControlView
    assert not hasattr(compat, "is_ticket_channel") and not hasattr(compat, "create_ticket")
    assert not hasattr(compat, "_NotYet") and not hasattr(compat, "required_xp")
    from cogs.setup.leveling import leveling

    assert _header.required_xp is leveling.required_xp and _header.LevelData is leveling.LevelData


def test_every_import_in_ported_code_resolves():
    """Imports inside functions only fail when that path runs (a paged custom
    command imported a module that didn't exist). Resolve them all up front."""
    import ast
    import importlib
    import pathlib

    problems = []
    for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]:
        tree = ast.parse(path.read_text())
        # Imports under `if TYPE_CHECKING:` or in try/except ImportError are guarded already.
        guarded = {
            id(n)
            for node in ast.walk(tree)
            if isinstance(node, (ast.If, ast.Try))
            and (
                (isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test))
                or (
                    isinstance(node, ast.Try)
                    and any("ImportError" in ast.unparse(h) for h in node.handlers)
                )
            )
            for n in ast.walk(node)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.level or id(node) in guarded:
                continue
            if not node.module or node.module.split(".")[0] not in ("bot", "cogs"):
                continue
            try:
                mod = importlib.import_module(node.module)
            except Exception as e:  # noqa: BLE001
                problems.append(f"{path}:{node.lineno} {node.module}: {e}")
                continue
            for alias in node.names:
                if alias.name != "*" and not hasattr(mod, alias.name):
                    try:
                        importlib.import_module(f"{node.module}.{alias.name}")
                    except ImportError:
                        problems.append(f"{path}:{node.lineno} {node.module}.{alias.name} missing")
    assert not problems, "\n".join(problems)


def test_every_translation_key_used_exists():
    """A missing key shows users the raw key ("cogs.security.filter...") instead of
    a sentence, and nothing crashes, so only this catches it."""
    import json
    import pathlib
    import re

    strings = json.loads(pathlib.Path("locales/en.json").read_text(encoding="utf-8"))
    pat = re.compile(r"""\btr\(\s*["']([\w.]+)["']""")
    missing = sorted(
        f"{key}  <- {path}"
        for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]
        for key in pat.findall(path.read_text())
        if key not in strings
    )
    assert not missing, "keys missing from locales/en.json:\n" + "\n".join(missing)


def test_auto_granted_roles_refuse_powerful_roles():
    """Applications and the ticket owner role give roles out automatically; slug
    allowed Administrator-level roles there."""
    import functools

    from bot.slug.compat import role_grant_problem

    @functools.total_ordering
    class Role:
        def __init__(self, pos, perms=(), default=False, managed=False, assignable=True):
            self.position, self.managed = pos, managed
            self.permissions = [(p, True) for p in perms]
            self._default, self._assignable = default, assignable

        def is_default(self):
            return self._default

        def is_assignable(self):
            return self._assignable

        def __eq__(self, other):
            return self.position == other.position

        def __lt__(self, other):
            return self.position < other.position

    class Member:
        def __init__(self, top, owner=False):
            self.id, self.top_role = (1 if owner else 2), top
            self.guild = type("G", (), {"owner_id": 1})()

    mod = Member(Role(10))
    assert role_grant_problem(Role(5), mod) is None
    assert role_grant_problem(Role(5, ["administrator"]), mod) == "common.role_grant.dangerous"
    assert role_grant_problem(Role(5, ["manage_roles"]), mod) == "common.role_grant.dangerous"
    assert role_grant_problem(Role(10), mod) == "common.role_grant.above_you"
    assert role_grant_problem(Role(10), Member(Role(1), owner=True)) is None
    assert role_grant_problem(Role(5, managed=True), mod) == "common.role_grant.unassignable"
    assert role_grant_problem(Role(5, assignable=False), mod) == "common.role_grant.unassignable"
    assert role_grant_problem(Role(0, default=True), mod) == "common.role_grant.unassignable"
    # at grant time there is no member to compare with; power still blocks it
    assert role_grant_problem(Role(50), None) is None
    assert role_grant_problem(Role(5, ["ban_members"]), None) == "common.role_grant.dangerous"


def test_selftest_only_picks_what_has_not_passed():
    from types import SimpleNamespace as NS

    from cogs.core.selftest import untested

    cmds = [NS(qualified_name="ping"), NS(qualified_name="ticket list")]
    scenarios = [(["alias add x ping"], ["alias remove x"]), (["topic {ch} hi"], [])]
    passed = {"ping", "alias add x ping", "alias remove x"}
    new_cmds, new_scenarios = untested(cmds, scenarios, passed)
    assert [c.qualified_name for c in new_cmds] == ["ticket list"]
    assert new_scenarios == [(["topic {ch} hi"], [])]
    # one line of a scenario not passed (e.g. its undo failed) reruns the whole scenario
    _, again = untested(cmds, scenarios, {"alias add x ping"})
    assert (["alias add x ping"], ["alias remove x"]) in again
    # nothing passed yet (or `selftest all`): everything runs
    assert untested(cmds, scenarios, set()) == (cmds, scenarios)


def test_command_changes_are_tracked_between_versions():
    from bot.command_sync import diff_commands

    assert diff_commands(None, ["ping"]) == ([], [])  # first start: nothing is "new"
    assert diff_commands(["ping", "old"], ["ping", "ticket", "apply"]) == (
        ["apply", "ticket"],
        ["old"],
    )
    assert diff_commands(["ping"], ["ping"]) == ([], [])


async def test_slash_fingerprint_changes_only_when_slash_commands_do(monkeypatch):
    import pkgutil

    import discord

    import cogs
    from bot.command_sync import slash_fingerprint
    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)
    before = slash_fingerprint(bot)
    assert slash_fingerprint(bot) == before  # stable, so restarts don't re-sync

    @discord.app_commands.command(name="zz-test", description="x")
    async def zz(interaction):
        pass

    bot.tree.add_command(zz)
    assert slash_fingerprint(bot) != before
    await bot.close()


def test_no_member_data_goes_to_slugs_servers():
    """slug drew rank cards and charts on its own server; Alfred draws them locally."""
    import pathlib

    hits = [
        str(p)
        for p in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]
        if "slug.lat" in p.read_text() and p.name != "render.py"
    ]
    assert not hits, f"calls to slug's servers: {hits}"


async def test_renderer_draws_every_image_slug_did():
    from bot import render

    dates = ["11/29", "11/30"]
    payloads = {
        "activity/leaderboard": {
            "title": "Top",
            "users": [{"rank": 1, "username": "a", "value": "5"}],
        },
        "activity/server": {
            "guild_name": "S",
            "messages": {"d1": "1"},
            "message_chart": [1, 2],
            "dates": dates,
        },
        "activity/user": {
            "username": "u",
            "voice_chart": [0.5, 1.0],
            "dates": dates,
            "top_channels": [],
        },
        "activity/channel": {
            "channel_name": "c",
            "messages": [1, 2],
            "contributors": [1, 1],
            "dates": dates,
        },
        "activity/chart/overview": {"title": "Voice", "series": [1.5, 2.0], "dates": dates},
        "activity/chart/status": {"online": [3, 4], "dates": dates},
        "activity/chart/members": {
            "title": "Joins",
            "datasets": [{"label": "Joins", "data": [1, 2]}],
        },
    }
    async with render.RenderSession() as session:
        for endpoint, payload in payloads.items():
            async with session.post(f"render://{endpoint}", json=payload) as resp:
                assert resp.status == 200, endpoint
                assert (await resp.read())[:4] == b"\x89PNG", endpoint
        async with session.post("render://activity/unknown", json={}) as resp:
            assert resp.status == 500  # callers show their "failed to render" reply
    card = render.rank_card("Name", "@name", None, 3, 40, 100, 1, 500)
    assert card[:4] == b"\x89PNG"
    # avatars and icons only ever come from Discord's CDN, over https
    assert await render.fetch_image("https://example.com/a.png") is None
    assert await render.fetch_image("http://cdn.discordapp.com/a.png") is None
    assert render.plain("<strong>3</strong> • x…") == "3 · x..."


def test_images_drop_emoji_instead_of_drawing_boxes():
    from bot import render

    assert render.plain("Shrey 🎉✨") == "Shrey"
    assert render.plain("👍🏽 ok") == "ok"  # skin-tone and joiner characters go too
    assert render.plain("🎉") == ""
    if "DejaVu" in getattr(render.font(20), "path", ""):  # the Docker image installs it
        assert render.plain("café Жена Ελλάδα") == "café Жена Ελλάδα"
    payload = {"username": "u", "global_name": "🎉", "msg_rank": "1", "top_channels": []}
    assert render.user_card(payload, None)[:4] == b"\x89PNG"


async def test_stats_paginators_are_real_views():
    """`chart status` crashed: PeriodPaginator subclassed the simple compat Paginator,
    which isn't a Discord view. Field lists (dicts) must become embed fields, not text."""
    from types import SimpleNamespace

    import discord

    from bot.slug.paginator import Paginator as FullPaginator
    from bot.slug.period import PeriodPaginator

    ctx = SimpleNamespace(author=SimpleNamespace(id=1), guild=None, color=discord.Color.blurple())
    period = PeriodPaginator(ctx, entries=[discord.Embed(title="a"), discord.Embed(title="b")])
    assert isinstance(period, discord.ui.View)
    assert any(isinstance(c, discord.ui.Select) for c in period.children)  # the period picker

    fields = [{"name": f"role {i}", "value": "x2", "inline": True} for i in range(12)]
    pages = FullPaginator(ctx, entries=fields, embed=discord.Embed(title="Multipliers"), per_page=9)
    assert len(pages.entries) == 2
    assert pages.entries[0].fields[0].name == "role 0" and len(pages.entries[0].fields) == 9


def test_every_emoji_name_used_exists():
    """An undefined EMOJIS.X.Y only fails when that button or message is built
    (the ticket wizard, logging setup and the full paginator all did)."""
    import pathlib
    import re

    from bot.slug.compat import EMOJIS

    missing = sorted(
        {
            f"EMOJIS.{group}.{name}  <- {path}"
            for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]
            for group, name in re.findall(r"\bEMOJIS\.([A-Z_]+)\.([A-Z_]+)", path.read_text())
            if not hasattr(getattr(EMOJIS, group, None), name)
        }
    )
    assert not missing, "\n".join(missing)


def test_selftest_report_fields_fit_discord():
    """A long skipped list made the report 1029 characters and Discord refused it."""
    from cogs.core.selftest import FIELD_LIMIT, field_text

    long = [f"`antinuke staff add {{secrole}}` — check: You need permission {i}" for i in range(40)]
    text = field_text(long)
    assert len(text) <= FIELD_LIMIT and text.endswith("(full list in the bot log)")
    assert "\n" in text and not text.split("\n")[-2].endswith("permissio")  # cut at a line break
    assert field_text(["short"]) == "short"


def test_every_color_name_used_exists():
    """Like the emoji check: COLORS.DENY was used by backup restore and the economy
    but never defined, which only fails when that message is built."""
    import pathlib
    import re

    from bot.slug.compat import COLORS

    missing = sorted(
        {
            f"COLORS.{name}  <- {path}"
            for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]
            if not re.search(r"^COLORS\s*=", (text := path.read_text()), re.M)  # own COLORS dict
            for name in re.findall(r"\bCOLORS\.([A-Za-z_]+)", text)
            if not hasattr(COLORS, name)
        }
    )
    assert not missing, "\n".join(missing)


async def test_every_economy_command_runs_one_at_a_time_per_person(monkeypatch):
    """Two quick `daily` (or `work`, `sell`...) both paid out in slug; each economy
    command now allows one run per person at a time."""
    import pkgutil

    from discord.ext import commands

    import cogs
    from bot.main import Alfred

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    for mod in pkgutil.iter_modules(cogs.__path__, "cogs."):
        await bot.load_extension(mod.name)
    eco = [c for c in bot.walk_commands() if c.cog_name == "Economy"]
    assert len(eco) > 100
    unguarded = [c.qualified_name for c in eco if c._max_concurrency is None]
    assert not unguarded, unguarded
    assert all(c._max_concurrency.per is commands.BucketType.user for c in eco)
    await bot.close()


def test_poll_parsing_follows_discords_limits():
    from cogs.games.fun import parse_poll

    assert parse_poll("Best pizza? | Margherita | Pepperoni") == (
        "Best pizza?",
        ["Margherita", "Pepperoni"],
        24,
    )
    assert parse_poll("2d Ship it?") == ("Ship it?", ["Yes", "No"], 48)
    assert parse_poll("3h  q | a | b ")[2] == 3
    assert isinstance(parse_poll("40d q"), str)  # over 32 days
    assert isinstance(parse_poll("q | only one"), str)
    assert isinstance(parse_poll("q | " + " | ".join(str(i) for i in range(11))), str)
    assert isinstance(parse_poll("q | " + "x" * 56 + " | b"), str)
    assert isinstance(parse_poll("   "), str)


def test_list_members_ordering():
    from datetime import UTC, datetime
    from types import SimpleNamespace as Member

    from cogs.info.info import order_members

    a = Member(display_name="bob", joined_at=datetime(2026, 1, 1, tzinfo=UTC))
    b = Member(display_name="Alice", joined_at=datetime(2026, 6, 1, tzinfo=UTC))
    c = Member(display_name="carol", joined_at=None)  # unknown join date counts as now
    assert order_members([a, b, c], "new") == [c, b, a]
    assert order_members([a, b, c], "old") == [a, b, c]
    assert order_members([a, b, c], "az") == [b, a, c]


async def test_admins_can_run_selftest_one_at_a_time(monkeypatch):
    from types import SimpleNamespace

    import discord
    from discord.ext import commands

    from bot.main import Alfred
    from cogs.core import Core

    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    bot = Alfred(config.load())
    await bot.add_cog(Core(bot))
    cmd = bot.get_command("selftest")
    assert not cmd.hidden  # admins can find it in help
    assert cmd._max_concurrency.per is commands.BucketType.guild

    async def allowed(*, admin: bool, owner: bool) -> bool:
        async def is_owner(_user):
            return owner

        monkeypatch.setattr(bot, "is_owner", is_owner)
        perms = SimpleNamespace(administrator=admin)
        ctx = SimpleNamespace(
            bot=bot,
            author=SimpleNamespace(id=1),
            guild=object(),
            permissions=perms,
            channel=SimpleNamespace(permissions_for=lambda _m: perms),
        )
        try:  # all of the command's checks: server-only and owner-or-admin
            return all([await discord.utils.maybe_coroutine(c, ctx) for c in cmd.checks])
        except commands.CheckFailure:
            return False

    assert await allowed(admin=True, owner=False)
    assert await allowed(admin=False, owner=True)
    assert not await allowed(admin=False, owner=False)
    await bot.close()


def test_selftest_hides_error_details_from_non_owners():
    from cogs.core.selftest import redact

    line = '`level config` — UndefinedColumnError: column "secret_col" does not exist'
    assert redact(line) == "`level config` — UndefinedColumnError (details in the bot log)"
    assert redact("`ping`") == "`ping`"  # nothing to hide


def test_emoji_links_become_emojis_with_a_usable_name():
    from cogs.modtools.emoji import _emoji_from_cdn_link, _name_from_url, safe_emoji_name

    animated = _emoji_from_cdn_link(
        "https://cdn.discordapp.com/emojis/1234567890123456789.webp?size=96&animated=true", None
    )
    assert animated.id == 1234567890123456789 and animated.animated
    still = _emoji_from_cdn_link(
        "https://media.discordapp.net/emojis/1234567890123456789.png", None
    )
    assert not still.animated
    assert _emoji_from_cdn_link("https://i.imgur.com/abc.png", None) is None
    assert _name_from_url("https://i.imgur.com/cool-cat.png?x=1") == "cool-cat"
    assert safe_emoji_name("cool cat!") == "coolcat"


async def test_labelled_emoji_link_uses_the_label_as_the_name():
    from types import SimpleNamespace

    from cogs.modtools.emoji import _MASKED_LINK_RE, EmojiImage

    ctx = SimpleNamespace(bot=SimpleNamespace(_connection=None))
    link = "https://cdn.discordapp.com/emojis/1234567890123456789.gif?size=48"
    emoji = await EmojiImage().convert(ctx, f"[kannastare]({link})")
    assert emoji.name == "kannastare" and emoji.animated
    assert _MASKED_LINK_RE.fullmatch("[cat](<https://i.imgur.com/a.png>)").groups() == (
        "cat",
        "https://i.imgur.com/a.png",
    )


def test_lavalink_never_fetches_arbitrary_urls():
    """/play passes pasted URLs to Lavalink. With the http and local sources off it only
    loads URLs a site-specific source claims, so a URL can't reach internal services."""
    import re

    text = open("lavalink/application.yml").read()
    assert re.search(r"^\s+http: false\b", text, re.M)
    assert re.search(r"^\s+local: false\b", text, re.M)


async def test_resolve_spotify(monkeypatch):
    from cogs.music import helpers

    page = (
        '<meta property="og:title" content="Don&#x27;t Stop Me Now"/>'
        '<meta property="og:description" content="Queen · Jazz · Song · 1978"/>'
    )
    seen = []

    class Resp:
        status = 200

        async def text(self):
            return page

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

    class Session:
        def __init__(self, **kw):
            pass

        def get(self, url, **kw):
            seen.append(url)
            return Resp()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

    monkeypatch.setattr(helpers.aiohttp, "ClientSession", Session)
    link = "https://open.spotify.com/intl-de/track/7hQJA50XrCWABAu5v6QZ4i?si=abc"
    assert await helpers.resolve_spotify(link) == "ytmsearch:Don't Stop Me Now Queen"
    assert seen == ["https://open.spotify.com/track/7hQJA50XrCWABAu5v6QZ4i"]
    for other in (
        "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://open.spotify.com.evil.example/track/7hQJA50XrCWABAu5v6QZ4i",
    ):
        assert await helpers.resolve_spotify(other) == other
    assert seen == ["https://open.spotify.com/track/7hQJA50XrCWABAu5v6QZ4i"]


async def test_voicemaster_commands_need_an_owned_voicemaster_channel():
    from datetime import timedelta
    from types import SimpleNamespace as NS

    from bot.errors import UserError
    from cogs.voice.voicemaster import VoiceMaster

    rows = {}  # channel_id -> {owner_id, owner_left_at}

    class DB:
        async def fetchrow(self, _q, channel_id):
            return rows.get(channel_id)

    cog = VoiceMaster.__new__(VoiceMaster)
    cog.bot = NS(db=DB())
    group = NS(name="voicemaster")

    def ctx(cmd, author_id, channel):
        async def tr(key, **_k):
            return key

        voice = NS(channel=channel) if channel else None
        return NS(command=NS(name=cmd, parent=group), author=NS(id=author_id, voice=voice), tr=tr)

    async def denied(c):
        with pytest.raises(UserError) as e:
            await cog.cog_check(c)
        return str(e.value)

    staff = NS(id=10, members=[])
    assert await denied(ctx("lock", 1, None)) == "cogs.vm.configuration.not_in_voice"
    assert await denied(ctx("lock", 1, staff)) == "cogs.vm.interface.not_in_vm_channel"
    assert await denied(ctx("permit", 1, staff)) == "cogs.vm.interface.not_in_vm_channel"

    temp = NS(id=20, members=[NS(id=2)])
    rows[20] = {"owner_id": 2, "owner_left_at": None}
    assert await cog.cog_check(ctx("lock", 2, temp))
    assert await denied(ctx("name", 1, temp)) == "cogs.vm.interface.no_ownership"
    assert await denied(ctx("claim", 1, temp)) == "cogs.vm.interface.owner_still_active"

    temp.members = [NS(id=1)]
    rows[20]["owner_left_at"] = discord.utils.utcnow() - timedelta(seconds=10)
    assert await denied(ctx("claim", 1, temp)) == "cogs.vm.interface.claim_wait"
    rows[20]["owner_left_at"] = discord.utils.utcnow() - timedelta(seconds=61)
    assert await cog.cog_check(ctx("claim", 1, temp))

    # Server-level commands are left to their own permission checks.
    assert await cog.cog_check(ctx("setup", 1, None))
    assert await cog.cog_check(NS(command=NS(name="lock", parent=None)))


async def test_voicemaster_modal_rechecks_ownership_on_submit(monkeypatch):
    from types import SimpleNamespace as NS

    from cogs.voice import interface

    owners = {20: 1, 30: 2}  # channel -> owner
    warned = []

    class DB:
        async def fetchval(self, _q, channel_id):
            return owners.get(channel_id)

    async def fake_iw(_interaction, msg, **_k):
        warned.append(msg)

    async def fake_locale(*_a, **_k):
        return "en"

    monkeypatch.setattr(interface, "_iw", fake_iw)
    monkeypatch.setattr(interface, "resolve_locale", fake_locale)

    def inter(channel_id):
        voice = NS(channel=NS(id=channel_id)) if channel_id else None
        return NS(user=NS(id=1, voice=voice), client=NS(db=DB()), guild=None)

    assert await interface._still_owner(inter(20))  # still in their own channel
    assert not await interface._still_owner(inter(30))  # moved into someone else's
    assert not await interface._still_owner(inter(None))  # left voice
    assert len(warned) == 2


def test_tts_only_speaks_for_members_who_could_speak():
    from types import SimpleNamespace as NS

    from cogs.voice.tts import _tts_check_speaker

    def member(*, channel=True, mute=False, suppress=False, timed_out=False, speak=True):
        ch = NS(mention="#vc", permissions_for=lambda _m: NS(speak=speak)) if channel else None
        voice = NS(channel=ch, mute=mute, suppress=suppress) if channel else None
        return NS(voice=voice, is_timed_out=lambda: timed_out)

    assert _tts_check_speaker(member()).mention == "#vc"
    for blocked in (
        member(channel=False),
        member(mute=True),
        member(suppress=True),
        member(timed_out=True),
        member(speak=False),
    ):
        with pytest.raises(RuntimeError):
            _tts_check_speaker(blocked)
