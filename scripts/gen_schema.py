"""Generate an Alfred migration for some of slug's tables.

    python scripts/gen_schema.py <slug_checkout> schema.table [...] --title "..." > migrations/NNN_name.sql

Takes each table's CREATE from slug's baseline plus every later slug migration
that touches it, in order, and makes every statement idempotent. Reports tables
it couldn't find. Statements referencing tables outside the list must be added
to the list too (the test suite fails otherwise).
"""

import argparse
import os
import re
import sys

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument(
    "slug", help="slug checkout (has bot/schema/baseline.sql and bot/schema/migrations/)"
)
ap.add_argument("tables", nargs="+", help="schema.table names to generate")
ap.add_argument("--title", default="slug-derived tables")
args = ap.parse_args()
need = set(args.tables)


def split(sql):
    out, buf, d = [], [], False
    for line in sql.split("\n"):
        if not d and (line.strip().startswith("--") or (not buf and not line.strip())):
            continue
        buf.append(line)
        if line.count("$$") % 2:
            d = not d
        if not d and line.rstrip().endswith(";"):
            out.append("\n".join(buf).strip())
            buf = []
    return out


def target(st):
    m = re.match(
        r"(?is)\s*(create\s+table(?:\s+if\s+not\s+exists)?|alter\s+table(?:\s+if\s+exists)?(?:\s+only)?|create\s+(?:unique\s+)?index(?:\s+concurrently)?(?:\s+if\s+not\s+exists)?\s+\S+\s+on(?:\s+only)?|drop\s+table(?:\s+if\s+exists)?|comment\s+on\s+column)\s+([a-z_]+\.[a-z0-9_]+)",
        st,
    )
    if m:
        return m.group(2).lower()
    # A table's own sequences (<table>_<column>_seq), which its nextval() default needs.
    m = re.match(
        r"(?is)\s*(?:create|alter)\s+sequence(?:\s+if\s+(?:not\s+)?exists)?\s+([a-z_]+\.[a-z0-9_]+)",
        st,
    )
    if m and m.group(1).lower().endswith("_seq"):
        seq = m.group(1).lower()
        return max((t for t in need if seq.startswith(t + "_")), key=len, default=None)
    return None


base = os.path.join(args.slug, "bot", "schema")
migs = os.path.join(base, "migrations")
# The full dump is a snapshot the baseline supersedes (and uses invalid types).
files = [os.path.join(base, "baseline.sql")] + [
    os.path.join(migs, f) for f in sorted(os.listdir(migs)) if "full_dump" not in f
]
keep, created = [], set()
for f in files:
    for st in split(open(f).read()):
        t = target(st)
        if t in need:
            keep.append((os.path.basename(f), st))
            if re.match(r"(?i)\s*create\s+table", st):
                created.add(t)
print("missing", sorted(need - created), "statements", len(keep), file=sys.stderr)


def is_create(st):
    return re.match(r"(?i)\s*create\s+table", st) is not None


def has_key(st):
    return re.search(r"(?i)\b(primary\s+key|unique)\b", st) is not None


# slug's baseline declares some tables without their keys (its sequences are never
# attached either); the later slug migration that has the keyed CREATE would then be
# skipped by IF NOT EXISTS. Drop the keyless CREATE so the keyed one runs instead.
for t in sorted(created):
    idx = [i for i, (_, st) in enumerate(keep) if target(st) == t and is_create(st)]
    if len(idx) < 2 or has_key(keep[idx[0]][1]):
        continue
    later = next((i for i in idx[1:] if has_key(keep[i][1])), None)
    if later is None:
        continue
    between = [st for _, st in keep[idx[0] + 1 : later] if target(st) == t]
    if between:
        sys.exit(f"{t}: statements use it before its keyed CREATE; fix by hand")
    print(f"{t}: using the keyed CREATE from {keep[later][0]}", file=sys.stderr)
    del keep[idx[0]]


def fix(st):
    st = re.sub(
        r"(?m)^(\s+\w+) ARRAY( NOT NULL)? DEFAULT '\{\}'::text\[\]",
        r"\1 TEXT[]\2 DEFAULT '{}'::text[]",
        st,
    )
    st = re.sub(r"(?i)\bCREATE TABLE (?!IF NOT EXISTS)", "CREATE TABLE IF NOT EXISTS ", st)
    st = re.sub(
        r"(?i)\bCREATE (UNIQUE )?INDEX (?!IF NOT EXISTS)(?!CONCURRENTLY)",
        lambda m: f"CREATE {m.group(1) or ''}INDEX IF NOT EXISTS ",
        st,
    )
    st = re.sub(r"(?i)\bCREATE SEQUENCE (?!IF NOT EXISTS)", "CREATE SEQUENCE IF NOT EXISTS ", st)
    st = re.sub(r"(?i)\bADD COLUMN (?!IF NOT EXISTS)", "ADD COLUMN IF NOT EXISTS ", st)
    if re.match(r"(?is)\s*alter\s+table", st) and "ADD CONSTRAINT" in st.upper():
        st = (
            "DO $$ BEGIN "
            + st.rstrip(";")
            + "; EXCEPTION WHEN duplicate_object OR duplicate_table "
            "OR invalid_table_definition THEN NULL; END $$;"
        )
    return st


schemas = sorted({t.split(".")[0] for t in need} - {"public"})
body = [
    f"-- Tables for {args.title}.",
    "-- Generated from slug's baseline schema plus every later slug migration that",
    "-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are",
    "-- made idempotent because slug's history re-declares objects its baseline has.",
    "",
]
body += [f"CREATE SCHEMA IF NOT EXISTS {s};" for s in schemas] + [""]
cur = None
for f, st in keep:
    if f != cur:
        body.append(f"\n-- from slug {f}")
        cur = f
    body.append(fix(st))
print("\n".join(body))
