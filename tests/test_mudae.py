from cogs.mudae import parse_tu

TU = """**Shrey**, you __can__ claim right now! The next claim reset is in **2h 14** min.
You have **8** rolls left. Next rolls reset in **14** min.
Next $daily reset in **3h 05** min.
You can't react to kakera for **45** min.
Power: **100%**
You have **2** rolls reset in stock.
Next $dk in **19h** min.
You may vote again in **8h 12** min."""


def test_parse_tu():
    name, timers = parse_tu(TU)
    assert name == "Shrey"
    assert timers == {
        "claim": 134,
        "rolls": 14,
        "daily": 185,
        "kakera react": 45,
        "$dk": 1140,
        "vote": 492,
    }


def test_parse_tu_ready_timers_and_other_messages():
    name, timers = parse_tu("**Shrey**, you __can__ react to kakera right now!\n$dk is ready!")
    assert name == "Shrey" and timers == {}
    assert parse_tu("Some random Mudae roll embed text") == (None, {})


async def test_sync_only_for_whoever_typed_tu():
    from types import SimpleNamespace as NS

    from cogs.mudae import MUDAE_ID, Mudae

    victim = NS(id=1, bot=False, display_name="Shrey", name="shrey", global_name=None)
    faker = NS(id=2, bot=False, display_name="Shrey", name="faker", global_name=None)
    synced = []

    class Conn:
        async def execute(self, sql, *a):
            if sql.startswith("UPDATE"):
                synced.append(a[1])

        async def executemany(self, *_):
            pass

        def transaction(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

    async def fetchval(*_):
        return 1

    db = NS(fetchval=fetchval, acquire=lambda: Conn())
    cog = NS(bot=NS(db=db), _last_tu={})
    guild = NS(id=9, get_member={1: victim, 2: faker}.get)
    chan = NS(id=5)

    async def react(_):
        pass

    def msg(author, content):
        return NS(guild=guild, channel=chan, author=author, content=content, add_reaction=react)

    mudae = NS(id=MUDAE_ID, bot=True)
    listen = Mudae._sync_from_tu
    await listen(cog, msg(faker, "$tu"))
    await listen(cog, msg(mudae, TU))  # faker's nickname copies the victim's: still faker
    await listen(cog, msg(mudae, TU))  # nobody typed $tu just now: ignored
    await listen(cog, msg(victim, "$tu"))
    await listen(cog, msg(mudae, TU))
    assert synced == [2, 1]
