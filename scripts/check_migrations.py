"""Check that migration-created object names also appear in the full schema baseline."""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "supabase" / "migrations"
SCHEMA = ROOT / "supabase" / "schema.sql"


def uncomment(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"(?m)^\s*--.*$", " ", sql)


def created_objects(sql: str) -> list[tuple[str, str]]:
    """Return (kind, name) for tables, functions, policies, and added columns."""
    objects: list[tuple[str, str]] = []
    patterns = (
        ("table", r"\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?([\w\"]+)"),
        ("function", r"\bcreate\s+(?:or\s+replace\s+)?function\s+(?:public\.)?([\w\"]+)\s*\("),
        ("policy", r"\bcreate\s+policy\s+([\w\"]+)\s+on\s+(?:public\.)?([\w\"]+)"),
    )
    for kind, pattern in patterns:
        for match in re.finditer(pattern, sql, flags=re.I):
            objects.append((kind, match.group(1).strip('"')))
    for match in re.finditer(
        r"\balter\s+table\s+(?:if\s+exists\s+)?(?:public\.)?([\w\"]+)\s+(.*?);",
        sql,
        flags=re.I | re.S,
    ):
        table, clauses = match.groups()
        for column in re.finditer(r"\badd\s+column\s+(?:if\s+not\s+exists\s+)?([\w\"]+)", clauses, flags=re.I):
            objects.append(("column", f"{table.strip(chr(34))}.{column.group(1).strip(chr(34))}"))
    return objects


def exists_in_schema(kind: str, name: str, schema: str) -> bool:
    escaped = re.escape(name)
    if kind == "column":
        table, column = name.split(".", 1)
        return bool(re.search(rf"\b{re.escape(table)}\b[\s\S]{{0,12000}}\b{re.escape(column)}\b", schema, re.I))
    if kind == "policy":
        return bool(re.search(rf"\bcreate\s+policy\s+\"?{escaped}\"?\b", schema, re.I))
    if kind == "table":
        return bool(re.search(rf"\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?\"?{escaped}\"?\b", schema, re.I))
    return bool(re.search(rf"\bcreate\s+(?:or\s+replace\s+)?function\s+(?:public\.)?\"?{escaped}\"?\s*\(", schema, re.I))


def main() -> int:
    baseline = SCHEMA.read_text(encoding="utf-8")
    schema = uncomment(baseline)
    migrations = sorted(MIGRATIONS.glob("*.sql"))
    failures: list[str] = []
    checked = 0
    for path in migrations:
        sql = uncomment(path.read_text(encoding="utf-8"))
        unique: list[tuple[str, str]] = []
        for obj in created_objects(sql):
            if obj not in unique:
                unique.append(obj)
        for kind, name in unique:
            checked += 1
            if not exists_in_schema(kind, name, schema):
                failures.append(f"{path.name}: missing {kind} {name} from schema.sql")
        if path.name.startswith(("0011_", "0012_")) and path.read_text(encoding="utf-8").strip() not in baseline:
            failures.append(f"{path.name}: SQL block differs from schema.sql")
    if failures:
        print("Migration/schema mirror mismatches:")
        print("\n".join(failures))
        return 1
    print(f"Checked {len(migrations)} migrations and {checked} created objects; no schema mismatches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
