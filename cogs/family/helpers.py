# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from types import SimpleNamespace
import asyncio
import os
from contextlib import suppress
from collections import deque
from datetime import datetime, timezone
from typing import Iterable, Optional, TYPE_CHECKING

from bot.slug.compat import log

if TYPE_CHECKING:
    from bot.slug.compat import Slug


_famtree_missing_logged = False

DEFAULT_MAX_PARTNERS = 1
DEFAULT_MAX_CHILDREN = 25
WALK_HARD_CAP = 5000
IMAGE_NODE_CAP = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def get_config(
    bot: "Slug",
    guild_id: int,
) -> dict:
    row = await bot.db.fetchrow(
        "SELECT scope, max_partners, max_children FROM family.config WHERE guild_id = $1",
        guild_id,
    )
    if row is None:
        return {
            "scope": "global",
            "max_partners": DEFAULT_MAX_PARTNERS,
            "max_children": DEFAULT_MAX_CHILDREN,
        }
    return dict(row)


async def scope_id(
    bot: "Slug",
    guild_id: Optional[int],
) -> int:
    if guild_id is None:
        return 0
    cfg = await get_config(bot, guild_id)
    return guild_id if cfg["scope"] == "guild" else 0


async def get_partners(
    bot: "Slug",
    user_id: int,
    scope: int,
) -> list[int]:
    rows = await bot.db.fetch(
        "SELECT a_id, b_id FROM family.partnerships "
        "WHERE guild_id = $1 AND (a_id = $2 OR b_id = $2)",
        scope,
        user_id,
    )
    out: list[int] = []
    for r in rows:
        other = r["b_id"] if r["a_id"] == user_id else r["a_id"]
        out.append(int(other))
    return out


async def get_partners_since(
    bot: "Slug",
    user_id: int,
    scope: int,
) -> list[tuple[int, Optional[datetime]]]:
    rows = await bot.db.fetch(
        "SELECT a_id, b_id, since FROM family.partnerships "
        "WHERE guild_id = $1 AND (a_id = $2 OR b_id = $2) "
        "ORDER BY since ASC NULLS LAST",
        scope,
        user_id,
    )
    out: list[tuple[int, Optional[datetime]]] = []
    for r in rows:
        other = r["b_id"] if r["a_id"] == user_id else r["a_id"]
        out.append((int(other), r["since"]))
    return out


async def get_parent(
    bot: "Slug",
    user_id: int,
    scope: int,
) -> Optional[int]:
    val = await bot.db.fetchval(
        "SELECT parent_id FROM family.parentage WHERE guild_id = $1 AND child_id = $2 LIMIT 1",
        scope,
        user_id,
    )
    return int(val) if val is not None else None


async def get_children(
    bot: "Slug",
    user_id: int,
    scope: int,
) -> list[int]:
    rows = await bot.db.fetch(
        "SELECT child_id FROM family.parentage "
        "WHERE guild_id = $1 AND parent_id = $2 ORDER BY since",
        scope,
        user_id,
    )
    return [int(r["child_id"]) for r in rows]


async def _family_lock(conn, scope: int) -> None:
    """One family change per server (or the global tree) at a time, until commit."""
    await conn.execute("SELECT pg_advisory_xact_lock(7202, $1)", scope % 2_000_000_000)


async def add_partnership(
    bot: "Slug",
    a: int,
    b: int,
    scope: int,
    max_partners: int | None = None,
) -> bool:
    """Marry a and b. The rules are checked again here, under a lock: the proposal waits
    up to 2 minutes, and slug only checked before it, so two accepted proposals could
    break the partner cap. False, with nothing changed, if a rule no longer holds."""
    lo, hi = (a, b) if a < b else (b, a)
    async with bot.db.acquire() as conn, conn.transaction():
        await _family_lock(conn, scope)
        # Checks run on this transaction's connection; borrowing a second one from
        # the pool while holding this could stall the pool under load.
        tx = SimpleNamespace(db=conn)
        partners_a = await get_partners(tx, a, scope)
        if a == b or b in partners_a:
            return False
        if max_partners is not None and (
            len(partners_a) >= max_partners or len(await get_partners(tx, b, scope)) >= max_partners
        ):
            return False
        await conn.execute(
            "INSERT INTO family.partnerships (a_id, b_id, guild_id) "
            "VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            lo,
            hi,
            scope,
        )
    return True


async def remove_partnership(
    bot: "Slug",
    a: int,
    b: int,
    scope: int,
) -> bool:
    lo, hi = (a, b) if a < b else (b, a)
    result = await bot.db.execute(
        "DELETE FROM family.partnerships WHERE a_id = $1 AND b_id = $2 AND guild_id = $3",
        lo,
        hi,
        scope,
    )
    return not result.endswith(" 0")


async def add_parentage(
    bot: "Slug",
    parent_id: int,
    child_id: int,
    scope: int,
    max_children: int | None = None,
) -> bool:
    """Make parent_id the parent of child_id. Checked again here, under a lock (slug only
    checked before the 2-minute proposal): the child has no parent, the link makes no
    loop, and the parent is under the cap. False, with nothing changed, otherwise."""
    async with bot.db.acquire() as conn, conn.transaction():
        await _family_lock(conn, scope)
        # Checks run on this transaction's connection; borrowing a second one from
        # the pool while holding this could stall the pool under load.
        tx = SimpleNamespace(db=conn)
        if parent_id == child_id or await get_parent(tx, child_id, scope) is not None:
            return False
        if await is_ancestor_of(tx, child_id, parent_id, scope):
            return False
        if (
            max_children is not None
            and len(await get_children(tx, parent_id, scope)) >= max_children
        ):
            return False
        await conn.execute(
            "INSERT INTO family.parentage (parent_id, child_id, guild_id) "
            "VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            parent_id,
            child_id,
            scope,
        )
    return True


async def remove_parentage(
    bot: "Slug",
    parent_id: int,
    child_id: int,
    scope: int,
) -> bool:
    result = await bot.db.execute(
        "DELETE FROM family.parentage WHERE parent_id = $1 AND child_id = $2 AND guild_id = $3",
        parent_id,
        child_id,
        scope,
    )
    return not result.endswith(" 0")


async def remove_parent_of(
    bot: "Slug",
    child_id: int,
    scope: int,
) -> Optional[int]:
    row = await bot.db.fetchrow(
        "DELETE FROM family.parentage WHERE child_id = $1 AND guild_id = $2 RETURNING parent_id",
        child_id,
        scope,
    )
    return int(row["parent_id"]) if row else None


async def is_ancestor_of(
    bot: "Slug",
    candidate: int,
    descendant: int,
    scope: int,
) -> bool:
    if candidate == descendant:
        return True
    visited: set[int] = set()
    queue: deque[int] = deque([descendant])
    while queue:
        node = queue.popleft()
        if node in visited:
            continue
        visited.add(node)
        parent = await get_parent(bot, node, scope)
        if parent is None:
            continue
        if parent == candidate:
            return True
        queue.append(parent)
        if len(visited) > WALK_HARD_CAP:
            return False
    return False


async def _neighbors(
    bot: "Slug",
    user_id: int,
    scope: int,
    *,
    blood_only: bool = False,
) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    parent = await get_parent(bot, user_id, scope)
    if parent is not None:
        out.append((parent, "P"))
    for child in await get_children(bot, user_id, scope):
        out.append((child, "C"))
    if not blood_only:
        for partner in await get_partners(bot, user_id, scope):
            out.append((partner, "S"))
    return out


async def walk_family(
    bot: "Slug",
    root: int,
    scope: int,
    *,
    blood_only: bool = False,
    cap: int = WALK_HARD_CAP,
) -> list[tuple[int, int]]:
    """Return (user_id, depth) tuples reachable from root."""
    visited: dict[int, int] = {root: 0}
    queue: deque[int] = deque([root])
    while queue and len(visited) < cap:
        node = queue.popleft()
        depth = visited[node]
        for neigh, _ in await _neighbors(bot, node, scope, blood_only=blood_only):
            if neigh in visited:
                continue
            visited[neigh] = depth + 1
            queue.append(neigh)
    return list(visited.items())


async def family_size(
    bot: "Slug",
    user_id: int,
    scope: int,
    *,
    blood_only: bool = False,
) -> int:
    return len(await walk_family(bot, user_id, scope, blood_only=blood_only))


async def shortest_path(
    bot: "Slug",
    a: int,
    b: int,
    scope: int,
) -> Optional[str]:
    if a == b:
        return ""
    visited: set[int] = {a}
    queue: deque[tuple[int, str]] = deque([(a, "")])
    while queue:
        node, path = queue.popleft()
        if len(path) > 6:
            return None
        for neigh, edge in await _neighbors(bot, node, scope):
            if neigh in visited:
                continue
            new_path = path + edge
            if neigh == b:
                return new_path
            visited.add(neigh)
            queue.append((neigh, new_path))
            if len(visited) > 200:
                return None
    return None


def _greats(prefix: str, n: int) -> str:
    if n <= 0:
        return prefix
    if n == 1:
        return f"great-{prefix}"
    return f"{n}x great-{prefix}"


def label_for_path(path: str) -> Optional[str]:
    if not path:
        return None
    if set(path) == {"P"}:
        n = len(path)
        if n == 1:
            return "parent"
        if n == 2:
            return "grandparent"
        return _greats("grandparent", n - 2)
    if set(path) == {"C"}:
        n = len(path)
        if n == 1:
            return "child"
        if n == 2:
            return "grandchild"
        return _greats("grandchild", n - 2)
    if path == "S":
        return "partner"
    if path == "PC":
        return "sibling"
    if path == "PCC":
        return "niece or nephew"
    if path == "PPC":
        return "aunt or uncle"
    if path == "PCS" or path == "SPC":
        return "sibling-in-law"
    if path == "PS":
        return "step-parent"
    if path == "SC":
        return "step-child"
    if path == "SP":
        return "parent-in-law"
    if path == "CS":
        return "child-in-law"
    p_count = path.count("P")
    c_count = path.count("C")
    if path == "P" * p_count + "C" * c_count and p_count >= 2 and c_count >= 2:
        common = min(p_count, c_count) - 1
        removed = abs(p_count - c_count)
        ordinal = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}.get(
            common, f"{common}th"
        )
        if removed == 0:
            return f"{ordinal} cousin"
        suffix = "once removed" if removed == 1 else f"{removed} times removed"
        return f"{ordinal} cousin {suffix}"
    return None


async def get_gender(
    bot: "Slug",
    user_id: int,
) -> Optional[str]:
    return await bot.db.fetchval("SELECT gender FROM family.profile WHERE user_id = $1", user_id)


async def set_gender(
    bot: "Slug",
    user_id: int,
    gender: Optional[str],
) -> None:
    if gender is None:
        await bot.db.execute("DELETE FROM family.profile WHERE user_id = $1", user_id)
        return
    await bot.db.execute(
        """INSERT INTO family.profile (user_id, gender) VALUES ($1, $2)
           ON CONFLICT (user_id) DO UPDATE SET gender = EXCLUDED.gender""",
        user_id,
        gender,
    )


_GENDER_LABELS: dict[str, tuple[str, str]] = {
    "parent": ("father", "mother"),
    "grandparent": ("grandfather", "grandmother"),
    "child": ("son", "daughter"),
    "grandchild": ("grandson", "granddaughter"),
    "partner": ("husband", "wife"),
    "sibling": ("brother", "sister"),
    "niece or nephew": ("nephew", "niece"),
    "aunt or uncle": ("uncle", "aunt"),
    "step-parent": ("step-father", "step-mother"),
    "step-child": ("step-son", "step-daughter"),
    "parent-in-law": ("father-in-law", "mother-in-law"),
    "child-in-law": ("son-in-law", "daughter-in-law"),
    "sibling-in-law": ("brother-in-law", "sister-in-law"),
}


def gender_label(label: str, gender: Optional[str]) -> str:
    """Map a neutral relationship label to a gendered one when gender is known."""
    if not gender:
        return label
    idx = 0 if gender == "male" else 1
    if label in _GENDER_LABELS:
        return _GENDER_LABELS[label][idx]
    for base, forms in _GENDER_LABELS.items():
        if label.startswith("great-") and base in label:
            return label.replace(base, forms[idx])
    return label


async def relationship_label(
    bot: "Slug",
    a: int,
    b: int,
    scope: int,
) -> Optional[str]:
    if a == b:
        return None
    path = await shortest_path(bot, a, b, scope)
    if path is None:
        return None
    label = label_for_path(path)
    if label is None:
        return "extended family"
    return gender_label(label, await get_gender(bot, b))


async def gedcom_for(
    bot: "Slug",
    root: int,
    scope: int,
    name_lookup,
) -> str:
    members = [uid for uid, _ in await walk_family(bot, root, scope)]
    if not members:
        return "0 HEAD\n1 SOUR slug\n0 TRLR\n"
    member_set = set(members)

    indi_id: dict[int, str] = {}
    for i, uid in enumerate(members, start=1):
        indi_id[uid] = f"@I{i}@"

    lines: list[str] = ["0 HEAD", "1 SOUR slug", "1 GEDC", "2 VERS 5.5.1"]

    for uid in members:
        name = await name_lookup(uid)
        lines.append(f"0 {indi_id[uid]} INDI")
        lines.append(f"1 NAME {name} /{uid}/")

    seen_partners: set[tuple[int, int]] = set()
    covered_children: set[int] = set()
    fam_counter = 0

    for uid in members:
        partners = [p for p in await get_partners(bot, uid, scope) if p in member_set]
        for partner in partners:
            pair = tuple(sorted((uid, partner)))
            if pair in seen_partners:
                continue
            seen_partners.add(pair)
            fam_counter += 1
            children: list[int] = []
            for c in await get_children(bot, uid, scope):
                if c not in member_set:
                    continue
                parent = await get_parent(bot, c, scope)
                if parent in {uid, partner}:
                    children.append(c)
                    covered_children.add(c)
            lines.append(f"0 @F{fam_counter}@ FAM")
            lines.append(f"1 HUSB {indi_id[pair[0]]}")
            lines.append(f"1 WIFE {indi_id[pair[1]]}")
            for c in children:
                lines.append(f"1 CHIL {indi_id[c]}")

    for uid in members:
        unmatched: list[int] = []
        for c in await get_children(bot, uid, scope):
            if c in member_set and c not in covered_children:
                unmatched.append(c)
                covered_children.add(c)
        if not unmatched:
            continue
        fam_counter += 1
        lines.append(f"0 @F{fam_counter}@ FAM")
        lines.append(f"1 HUSB {indi_id[uid]}")
        for c in unmatched:
            lines.append(f"1 CHIL {indi_id[c]}")

    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def _dot_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


async def render(
    bot: "Slug",
    root: int,
    members: list[int],
    parent_edges: list[tuple[int, int]],
    partner_edges,
    names: dict[int, str],
    scope: int,
    theme_name: str = "dark",
) -> Optional[bytes]:
    """Render via the standalone famtree package, or return None so the caller
    falls back to graphviz.

    Off by default: famtree serialises node ids into JS as raw numbers, and
    Discord snowflakes exceed Number.MAX_SAFE_INTEGER, so every edge lookup
    misses and the tree renders as disconnected cards. Set FAMTREE_ENABLED=true
    to try it once that is fixed upstream.
    """
    global _famtree_missing_logged

    if os.getenv("FAMTREE_ENABLED", "false").lower() not in ("1", "true", "yes"):
        return None

    try:
        import famtree
    except ImportError:
        if not _famtree_missing_logged:
            _famtree_missing_logged = True
            log.warning("famtree is not installed; falling back to graphviz for family trees")
        return None
    try:
        people = {}
        for uid in members:
            user = bot.get_user(uid)
            avatar = user.display_avatar.url if user else None
            people[uid] = famtree.Person(
                id=uid,
                name=names.get(uid, str(uid)),
                avatar_url=avatar,
                gender=await get_gender(bot, uid),
            )
        tree = famtree.Tree(
            root=root,
            people=people,
            parent_edges=list(parent_edges),
            partner_edges=list(partner_edges),
        )
        return await famtree.render_png(tree, famtree.Theme.named(theme_name))
    except Exception:
        log.exception("famtree render failed; falling back to graphviz")
        return None


async def render_tree_image(
    bot: "Slug",
    root: int,
    scope: int,
    name_lookup,
    *,
    blood_only: bool = False,
    max_nodes: int = IMAGE_NODE_CAP,
) -> Optional[bytes]:
    members_with_depth = await walk_family(
        bot,
        root,
        scope,
        blood_only=blood_only,
        cap=max_nodes,
    )
    if not members_with_depth:
        return None
    members = [uid for uid, _ in members_with_depth]
    member_set = set(members)

    parent_edges: list[tuple[int, int]] = []
    partner_edges: set[tuple[int, int]] = set()

    if blood_only:
        for partner in await get_partners(bot, root, scope):
            if partner not in member_set and len(member_set) < max_nodes:
                members.append(partner)
                member_set.add(partner)
            if partner in member_set:
                pair = (min(root, partner), max(root, partner))
                partner_edges.add(pair)

    for uid in members:
        for child in await get_children(bot, uid, scope):
            if child in member_set:
                parent_edges.append((uid, child))
        if not blood_only:
            for partner in await get_partners(bot, uid, scope):
                if partner in member_set:
                    pair = (min(uid, partner), max(uid, partner))
                    partner_edges.add(pair)

    names: dict[int, str] = {}
    for uid in members:
        names[uid] = await name_lookup(uid)

    rendered = await render(bot, root, members, parent_edges, partner_edges, names, scope)
    if rendered is not None:
        return rendered

    lines: list[str] = [
        "digraph family {",
        '  bgcolor="white";',
        "  rankdir=TB;",
        "  pad=0.4;",
        "  nodesep=0.4;",
        "  ranksep=0.6;",
        '  node [shape=box, style="filled,rounded", fillcolor="black", '
        'color="black", fontcolor="white", fontname="Times-Roman", '
        'fontsize=14, margin="0.22,0.1"];',
        '  edge [color="black", arrowhead=none, penwidth=1.5];',
    ]

    for uid in members:
        label = _dot_escape(names[uid])
        if uid == root:
            attrs = f'label="{label}", fillcolor="#0000ff", color="#0000ff", fontcolor="white"'
        else:
            attrs = f'label="{label}"'
        lines.append(f'  "{uid}" [{attrs}];')

    for parent_id, child_id in parent_edges:
        lines.append(f'  "{parent_id}" -> "{child_id}";')

    for a, b in partner_edges:
        lines.append(
            f'  "{a}" -> "{b}" [style=dashed, color="#888888", penwidth=1.4, constraint=false];'
        )

    lines.append("}")
    dot_source = "\n".join(lines).encode("utf-8")

    try:
        proc = await asyncio.create_subprocess_exec(
            "dot",
            "-Tpng",
            "-Gcharset=UTF-8",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return None

    try:
        stdout, _stderr = await asyncio.wait_for(
            proc.communicate(dot_source),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        return None

    if proc.returncode != 0 or not stdout:
        return None
    return stdout


async def text_tree(
    bot: "Slug",
    root: int,
    scope: int,
    name_lookup,
    *,
    blood_only: bool = False,
    max_lines: int = 60,
) -> str:
    parents_chain: list[int] = []
    cursor = root
    while True:
        parent = await get_parent(bot, cursor, scope)
        if parent is None or parent in parents_chain:
            break
        parents_chain.append(parent)
        cursor = parent
        if len(parents_chain) >= 4:
            break

    lines: list[str] = []

    for i, ancestor in enumerate(reversed(parents_chain)):
        prefix = "  " * i
        name = await name_lookup(ancestor)
        lines.append(f"{prefix}{name}")

    indent = len(parents_chain)
    root_name = await name_lookup(root)
    lines.append(f"{'  ' * indent}> {root_name}")

    if not blood_only:
        for partner in await get_partners(bot, root, scope):
            pname = await name_lookup(partner)
            lines.append(f"{'  ' * indent}= {pname} (partner)")

    async def emit_descendants(uid: int, depth: int) -> None:
        if len(lines) >= max_lines:
            return
        for child in await get_children(bot, uid, scope):
            if len(lines) >= max_lines:
                return
            cname = await name_lookup(child)
            lines.append(f"{'  ' * (indent + depth + 1)}- {cname}")
            await emit_descendants(child, depth + 1)

    await emit_descendants(root, 0)

    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"… ({len(lines) - max_lines} more)"]
    return "\n".join(lines)


__all__ = (
    "get_config",
    "scope_id",
    "get_partners",
    "get_partners_since",
    "get_parent",
    "get_children",
    "add_partnership",
    "remove_partnership",
    "add_parentage",
    "remove_parentage",
    "remove_parent_of",
    "is_ancestor_of",
    "walk_family",
    "family_size",
    "shortest_path",
    "label_for_path",
    "relationship_label",
    "get_gender",
    "set_gender",
    "gender_label",
    "gedcom_for",
    "text_tree",
    "render_tree_image",
)
