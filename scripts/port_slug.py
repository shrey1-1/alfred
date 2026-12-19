"""Copy part of slug into Alfred and rewrite its imports.

    python scripts/port_slug.py <slug_checkout> <slug_path> <alfred_path> [<slug_path> <alfred_path> ...]

Copies each slug file or directory (keeping its layout), adds slug's MIT notice,
rewrites imports with REWRITES, and prints any slug-framework import still left
so it can be mapped in bot/slug/compat.py. Run it again after changing REWRITES;
it overwrites the copies. See docs/PORTING.md for the checks that follow.
"""

import re
import sys
from pathlib import Path

HEADER = (
    "# Copied from slug (https://github.com/slug-discord/slug), MIT License,\n"
    "# Copyright (c) 2026 slug. Imports adapted to Alfred.\n"
)

# Order matters: specific modules first, then the catch-all into bot.slug.compat.
REWRITES = [
    (r"\bextensions\.cogs\.cfg\.", "cogs.setup."),
    (r"\bextensions\.cogs\.security\b", "cogs.security"),
    (r"\bextensions\.events\.customcommand\b", "bot.slug.customcommand"),
    (r"\bextensions\.events\.guild\.autoresponders\b", "cogs.setup.autoresponders"),
    (r"\bextensions\.features\.giveaway\b", "cogs.setup.giveaway_feature"),
    (r"\bextensions\.features\.tickets\b", "cogs.setup.tickets"),
    (r"\bbot\.utilities\.arsenal\.tickets\b", "cogs.setup.tickets.checks"),
    (r"\bbot\.utilities\.media\.transcripts\b", "cogs.setup.tickets.transcripts"),
    (r"\bextensions\.features\.leveling\b", "cogs.setup.leveling"),
    (r"\bextensions\.cogs\.stats\b", "cogs.stats"),
    (r"\bextensions\.cogs\.vm\b", "cogs.voice"),
    (r"\bbot\.utilities\.arsenal\.period\b", "bot.slug.period"),
    (r"\bextensions\.cogs\.eco\b", "cogs.economy"),
    (r"\blib\.games\b", "cogs.games.engine"),
    (r"\bextensions\.cogs\.fun\b", "cogs.games"),
    (r"\bextensions\.cogs\.family\b", "cogs.family"),
    (r"\bextensions\.cogs\.rp\b", "cogs.roleplay"),
    (r"\blib\.parser\b", "bot.slug.parser"),
    (r"\bbot\.utilities\.runtime\.log_buffer\b", "bot.slug.log_buffer"),
    (r"\bbot\.utilities\.runtime\.squall\b", "bot.slug.squall_client"),
    (r"\bbot\.utilities\.economy\.guardian_crypto\b", "bot.slug.guardian_crypto"),
    (r"\bbot\.models\.base\b", "bot.slug.models_base"),
    (r"\bextensions\.cogs\.donor\.modules\.ai\.clients\b", "bot.slug.ai_clients"),
    (r"\bbot\.utilities\.script\.variables\b", "bot.slug.variables"),
    (r"\bextensions\.cogs\.music\b", "cogs.music"),
    (r"\blib\.lavalink\.manager\b", "cogs.music.lavalink"),
    (r"\blib\.lavalink\b", "cogs.music.lavalink"),
]
# Any remaining import from these goes to the compat layer.
TO_COMPAT = re.compile(
    r"^(\s*)from (bot\.(?:utilities|pipeline|ui|logger|checks)[\w.]*|bot\.slug(?=\s+import)"
    r"|settings[\w.]*|lib\.regex"
    r"|extensions\.cogs\.mod[\w.]*) import",
    re.M,
)
LEFTOVER = re.compile(
    r"^\s*(?:from|import) (?:extensions|lib|settings)\b.*$|^\s*from bot\.(?!slug\b|context\b|errors\b|checks\b|net\b|utils\b|db\b|squall\b)\S+ import.*$",
    re.M,
)


def convert(text: str) -> str:
    for pattern, repl in REWRITES:
        text = re.sub(pattern, repl, text)
    return TO_COMPAT.sub(lambda m: f"{m.group(1)}from bot.slug.compat import", text)


def port(src: Path, dst: Path) -> list[str]:
    files = [src] if src.is_file() else sorted(src.rglob("*.py"))
    problems = []
    for f in files:
        out = dst if src.is_file() else dst / f.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        text = convert(f.read_text())
        out.write_text(HEADER + text)
        problems += [f"{out}: {m.group(0).strip()}" for m in LEFTOVER.finditer(text)]
    return problems


if __name__ == "__main__":
    root, pairs = Path(sys.argv[1]), sys.argv[2:]
    left = []
    for i in range(0, len(pairs), 2):
        left += port(root / pairs[i], Path(pairs[i + 1]))
    print("\n".join(left) if left else "no slug imports left")
