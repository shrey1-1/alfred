import base64
import inspect
import os
import pathlib
import re

import pytest


def test_mod_action_dispatch_matches_listener():
    """Alfred's cases and slug's antinuke both dispatch mod_action; slug's logging
    listener must accept exactly what they send (it was silently broken before)."""
    from cogs.setup.listeners.logging import LogListenersMixin

    params = list(inspect.signature(LogListenersMixin._log_mod_action).parameters)[1:]
    assert params == ["guild", "actor", "target", "action", "reason", "case_id"]
    for path in [*pathlib.Path("cogs").rglob("*.py"), *pathlib.Path("bot").rglob("*.py")]:
        for call in re.findall(r'dispatch\(\s*"mod_action",(.*?)\)\n', path.read_text(), re.S):
            args = [a for a in re.split(r",(?![^()]*\))", call) if a.strip()]
            assert len(args) in (5, 6), (path, call)  # case_id is optional


async def test_memstore_sets_lists_and_pipelines():
    from bot.slug.memstore import MemoryRedis

    r = MemoryRedis()
    assert await r.sadd("s", 1, 2, 2) == 2
    assert await r.sismember("s", 1) and not await r.sismember("s", 3)
    assert sorted(await r.spop("s", 5)) == ["1", "2"] and await r.smembers("s") == set()
    assert await r.rpush("l", "a", "b") == 2 and await r.lrange("l", 0, -1) == ["a", "b"]
    assert await r.exists("l", "nope") == 1
    assert await r.expire("l", 60) and not await r.expire("l", 1, nx=True)  # nx keeps the first
    p = r.pipeline()
    p.incr("c")
    p.expire("c", 30, nx=True)
    p.sismember("s", 1)
    assert await p.execute() == [1, True, False]
    _, keys = await r.scan(0, match="l*")
    assert keys == ["l"]


async def test_squall_client_authenticates_and_follows_fallback(monkeypatch):
    """slug relied on squall holding the bot token; Alfred's doesn't, so the
    anti-nuke client must send it, and use Discord directly when squall is down."""
    import discord.http

    from bot import squall
    from bot.slug.squall_client import Squall

    sent = {}

    class FakeResp:
        status = 204

        async def json(self, content_type=None):
            return {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

    class FakeSession:
        closed = False

        def request(self, method, url, json=None, headers=None):
            sent.update(method=method, url=url, headers=headers)
            return FakeResp()

    monkeypatch.setenv("DISCORD_TOKEN", "abc")
    client = Squall("http://unused")
    client._session = FakeSession()

    monkeypatch.setattr(discord.http.Route, "BASE", "http://squall:7777/api/v10")
    await client.ban(1, 2, reason="AntiNuke")
    assert sent["url"] == "http://squall:7777/api/v10/guilds/1/bans/2"
    assert sent["headers"]["Authorization"] == "Bot abc"
    assert sent["headers"]["X-Squall-Priority"] == "critical"

    monkeypatch.setattr(discord.http.Route, "BASE", squall.DIRECT)
    await client.kick(1, 2)
    assert sent["url"] == "https://discord.com/api/v10/guilds/1/members/2"


def test_guardian_crypto_round_trip(monkeypatch):
    from bot.slug import guardian_crypto as gc

    monkeypatch.setenv("GUARDIAN_KEY", base64.b64encode(os.urandom(32)).decode())
    secret = gc.random_totp_secret_b32()
    ct, nonce = gc.encrypt_totp(secret)
    assert gc.decrypt_totp(ct, nonce) == secret
    h = gc.hash_password("correct horse")
    assert gc.verify_password("correct horse", h) and not gc.verify_password("wrong", h)
    monkeypatch.setenv("GUARDIAN_KEY", "short")
    with pytest.raises(RuntimeError):
        gc.encrypt_totp(secret)
