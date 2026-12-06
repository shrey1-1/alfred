from types import SimpleNamespace as NS

from cogs.setup.modules.vcnotify import main as vcn


def _channel(name, sent):
    async def send(text, **_):
        sent.append((name, text))

    perms = NS(send_messages=True)
    return NS(guild=NS(me=None), permissions_for=lambda _me: perms, send=send)


async def test_join_leave_switch_and_off():
    sent, enabled = [], {"on": True}

    async def fetchval(*_):
        return 1 if enabled["on"] else None

    cog = NS(bot=NS(db=NS(fetchval=fetchval)))
    a, b = _channel("a", sent), _channel("b", sent)
    member = NS(bot=False, mention="@m", guild=NS(id=1))
    state = lambda ch: NS(channel=ch)  # noqa: E731
    listen = vcn.VcNotifyMixin.vcnotify_on_voice

    await listen(cog, member, state(None), state(a))  # join
    await listen(cog, member, state(a), state(b))  # switch
    await listen(cog, member, state(b), state(b))  # mute etc.: same channel
    await listen(cog, member, state(b), state(None))  # leave
    assert sent == [
        ("a", "@m joined the VC."),
        ("a", "@m left the VC."),
        ("b", "@m joined the VC."),
        ("b", "@m left the VC."),
    ]

    sent.clear()
    await listen(cog, NS(**{**vars(member), "bot": True}), state(None), state(a))  # bots
    enabled["on"] = False
    await listen(cog, member, state(None), state(a))  # server turned it off
    assert sent == []
