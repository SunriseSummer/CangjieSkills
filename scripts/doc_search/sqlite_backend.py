"""Read structured documents from the same SQLite store used by the editor."""

from __future__ import annotations

import atexit
import json
import sqlite3
from functools import lru_cache
from pathlib import Path

from .models import Page

METADATA_COLUMNS = (
    "id,kind,level,parent_id,path,title,summary,domain,package,"
    "signature,signatures,source,revision,availability"
)


def as_record(row: sqlite3.Row) -> dict:
    record = dict(row)
    record["parent"] = record.pop("parent_id")
    record["provenance"] = record.pop("source")
    record["signatures"] = json.loads(record.get("signatures") or "[]")
    return {key: value for key, value in record.items() if value}


class SQLiteBackend:
    def __init__(self, skill_root: Path, database: Path | None = None):
        from knowledge import DEFAULT_DB

        self.skill_root = skill_root.resolve()
        self.database = database or DEFAULT_DB
        self._connection: sqlite3.Connection | None = None
        atexit.register(self.close)

    def connection(self) -> sqlite3.Connection:
        from knowledge import connect

        if self._connection is None:
            if not self.database.is_file():
                raise ValueError(f"knowledge database is missing: {self.database}")
            self._connection = connect(self.database)
            # A batch must not mix the index from one revision with an updated
            # body. Keep one read snapshot until the CLI invocation completes.
            self._connection.execute("BEGIN")
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
            from .content import (
                normalized_search_fields,
                normalized_search_record,
                searchable_page_content,
            )
            from .receiver import siblings, type_names
            from .scoped import headings, members, tool_sections

            siblings.cache_clear()
            type_names.cache_clear()
            tool_sections.cache_clear()
            headings.cache_clear()
            members.cache_clear()
            normalized_search_fields.cache_clear()
            normalized_search_record.cache_clear()
            searchable_page_content.cache_clear()
            self.load_records.cache_clear()
            self.load_page_content.cache_clear()

    @lru_cache(maxsize=1)
    def load_records(self) -> list[dict]:
        return [
            as_record(row)
            for row in self.connection().execute(
                f"SELECT {METADATA_COLUMNS} FROM documents ORDER BY rowid"
            )
        ]

    def subtrees(self, roots: list[str]) -> list[dict] | None:
        """Fast path for exact IDs. A missing ID defers the entire batch to alias resolution."""
        roots = list(dict.fromkeys(roots))
        if not roots or len(roots) > 64:
            return None
        marks = ",".join("?" * len(roots))
        db = self.connection()
        if db.execute(f"SELECT count(*) FROM documents WHERE id IN ({marks})", roots).fetchone()[0] != len(roots):
            return None
        # UNION visits each node once, also for overlapping roots or a cycle.
        return [
            as_record(row)
            for row in db.execute(
                f"""WITH RECURSIVE branch(key) AS (
                    SELECT id FROM documents WHERE id IN ({marks})
                    UNION
                    SELECT id FROM branch JOIN documents ON parent_id=branch.key
                )
                SELECT {METADATA_COLUMNS} FROM documents WHERE id IN (SELECT key FROM branch)
                ORDER BY rowid""",
                roots,
            )
        ]

    def children(self, parent_id: str) -> list[dict]:
        return [
            as_record(row)
            for row in self.connection().execute(
                f"SELECT {METADATA_COLUMNS} FROM documents WHERE parent_id=? ORDER BY rowid",
                (parent_id,),
            )
        ]

    def exact(self, selector: str) -> list[dict]:
        return [
            as_record(row)
            for row in self.connection().execute(
                f"SELECT {METADATA_COLUMNS} FROM documents WHERE id=? OR path=? ORDER BY rowid",
                (selector, selector),
            )
        ]

    def candidates(
        self,
        expression: str,
        domains: set[str],
        kinds: set[str],
        *,
        weighted: bool,
        limit: int,
    ) -> list[tuple[dict, float]]:
        """Rank only rowids before materializing candidate metadata."""
        params: list = [expression]
        filters = []
        if domains and "all" not in domains:
            clauses = ["d.domain IN (" + ",".join("?" * len(domains)) + ")"]
            params.extend(sorted(domains))
            if "api" in domains:
                clauses.append("d.path LIKE 'api/%'")
            if {"examples", "guides"} & domains:
                clauses.append("d.path LIKE 'examples/%'")
            filters.append("(" + " OR ".join(clauses) + ")")
        if kinds:
            filters.append("d.kind IN (" + ",".join("?" * len(kinds)) + ")")
            params.extend(sorted(kinds))
        join = "JOIN documents d ON d.rowid=search.rowid" if filters else ""
        where = "".join(" AND " + clause for clause in filters)
        rank = "bm25(search,5,8,3,1)" if weighted else "bm25(search)"
        query = f"""
            WITH candidates AS (
                SELECT search.rowid AS doc, {rank} AS cost
                FROM search {join} WHERE search MATCH ? {where}
                ORDER BY cost, doc LIMIT ?
            )
            SELECT {METADATA_COLUMNS}, cost FROM candidates
            JOIN documents ON documents.rowid=candidates.doc
            ORDER BY cost, doc
        """
        records = []
        for row in self.connection().execute(query, (*params, limit)):
            record = as_record(row)
            records.append((record, -float(record.pop("cost", 0))))
        return records

    def load_search_content_index(self) -> dict[str, str]:
        """Compatibility API for audits. Query execution is lazy and uses FTS."""
        from .content import prepare_search_content

        return {
            path: prepare_search_content(body)
            for path, body in self.connection().execute("SELECT path,body FROM documents")
        }

    @lru_cache(maxsize=512)
    def load_page_content(self, relative_path: str) -> str:
        row = (
            self.connection()
            .execute("SELECT body FROM documents WHERE path=?", (relative_path,))
            .fetchone()
        )
        return "" if row is None else row[0]

    def load_pages(self, selected: list[tuple[dict, int]], include_content: bool = True) -> list[Page]:
        ids = [str(record["id"]) for record, _ in selected]
        stored: dict[str, tuple[int, str | None]] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            columns = "id,length(body),body" if include_content else "id,length(body),NULL"
            for record_id, characters, body in self.connection().execute(
                f"SELECT {columns} FROM documents WHERE id IN ({placeholders})", chunk
            ):
                stored[record_id] = (characters, body)
        pages: list[Page] = []
        for record, distance in selected:
            if record["id"] not in stored:
                raise ValueError(f"missing page for {record['id']}")
            characters, content = stored[record["id"]]
            pages.append(Page(record, content, distance, characters))
        return pages
