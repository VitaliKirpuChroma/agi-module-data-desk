"""Small pieces the tools share: how a table's columns are written for the agent, and quoting names that need it in SQL."""

import re
from typing import Any, Dict, Sequence

from ..loader import Loaded

PLAIN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def sql_name(name: str) -> str:
    return name if PLAIN.match(name) else '"' + name.replace('"', '""') + '"'


def schema_line(columns: Sequence[Dict[str, Any]], limit: int = 60) -> str:
    parts = [f"{sql_name(c['name'])} {c.get('type') or 'text'}" for c in columns[:limit]]
    if len(columns) > limit:
        parts.append(f"… {len(columns) - limit} more")
    return ", ".join(parts)


def loaded_text(item: Loaded) -> str:
    cols = []
    for c in item.columns:
        bit = f"{sql_name(c['name'])} {c.get('detail') or c['type']}"
        if c.get("failures"):
            ex = ", ".join(repr(e) for e in c.get("examples") or [])
            bit += f" [{c['failures']} kept as text, like {ex}]"
        cols.append(bit)
    head = f"{item.table}: {item.rows:,} rows × {len(item.columns)} columns from {item.label}"
    notes = "; ".join(item.notes)
    return head + (f" ({notes})" if notes else "") + "\n  Columns: " + ", ".join(cols)
