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
