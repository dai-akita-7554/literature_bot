from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from literature_bot.models import Annotation, PaperCandidate, utc_now_iso
from literature_bot.normalize import (
    normalize_arxiv_id,
    normalize_doi,
    normalize_pmid,
    normalize_title,
)


class StateDB:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_papers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    input_id TEXT,
                    source TEXT,
                    title TEXT,
                    doi TEXT,
                    pmid TEXT,
                    arxiv_id TEXT,
                    normalized_title TEXT,
                    zotero_item_key TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    config_path TEXT,
                    stats_json TEXT,
                    errors_json TEXT
                );

                CREATE TABLE IF NOT EXISTS annotations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER,
                    input_id TEXT NOT NULL,
                    annotation_json TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    relevance_score INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES runs(id)
                );

                CREATE TABLE IF NOT EXISTS zotero_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    input_id TEXT,
                    doi TEXT,
                    pmid TEXT,
                    zotero_item_key TEXT NOT NULL,
                    collection_key TEXT NOT NULL,
                    item_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_seen_doi
                    ON seen_papers(doi)
                    WHERE doi IS NOT NULL AND doi != '';
                CREATE UNIQUE INDEX IF NOT EXISTS idx_seen_pmid
                    ON seen_papers(pmid)
                    WHERE pmid IS NOT NULL AND pmid != '';
                CREATE UNIQUE INDEX IF NOT EXISTS idx_seen_arxiv
                    ON seen_papers(arxiv_id)
                    WHERE arxiv_id IS NOT NULL AND arxiv_id != '';
                CREATE UNIQUE INDEX IF NOT EXISTS idx_seen_title
                    ON seen_papers(normalized_title)
                    WHERE normalized_title IS NOT NULL AND normalized_title != '';
                CREATE UNIQUE INDEX IF NOT EXISTS idx_zotero_key
                    ON zotero_items(zotero_item_key);
                """
            )

    def create_run(self, config_path: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs(started_at, status, config_path) VALUES (?, ?, ?)",
                (utc_now_iso(), "running", config_path),
            )
            return int(cur.lastrowid)

    def finish_run(
        self,
        run_id: int | None,
        *,
        status: str,
        stats: dict[str, Any],
        errors: list[str],
    ) -> None:
        if run_id is None:
            return
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET finished_at = ?, status = ?, stats_json = ?, errors_json = ?
                WHERE id = ?
                """,
                (
                    utc_now_iso(),
                    status,
                    json.dumps(stats, ensure_ascii=False),
                    json.dumps(errors, ensure_ascii=False),
                    run_id,
                ),
            )

    def load_seen_index(self) -> dict[str, set[str]]:
        index = {"doi": set(), "pmid": set(), "arxiv_id": set(), "normalized_title": set()}
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT doi, pmid, arxiv_id, normalized_title FROM seen_papers"
            ).fetchall()
        for row in rows:
            for key in index:
                value = row[key]
                if value:
                    index[key].add(str(value))
        return index

    def find_seen_match(self, paper: PaperCandidate) -> sqlite3.Row | None:
        keys = _paper_keys(paper)
        queries = (
            ("doi", keys["doi"]),
            ("pmid", keys["pmid"]),
            ("arxiv_id", keys["arxiv_id"]),
            ("normalized_title", keys["normalized_title"]),
        )
        with self.connect() as conn:
            for column, value in queries:
                if not value:
                    continue
                row = conn.execute(
                    f"SELECT * FROM seen_papers WHERE {column} = ? LIMIT 1",
                    (value,),
                ).fetchone()
                if row:
                    return row
        return None

    def upsert_seen_paper(
        self,
        paper: PaperCandidate,
        *,
        zotero_item_key: str = "",
    ) -> None:
        keys = _paper_keys(paper)
        now = utc_now_iso()
        existing = self.find_seen_match(paper)
        with self.connect() as conn:
            if existing:
                conn.execute(
                    """
                    UPDATE seen_papers
                    SET input_id = COALESCE(NULLIF(?, ''), input_id),
                        source = COALESCE(NULLIF(?, ''), source),
                        title = COALESCE(NULLIF(?, ''), title),
                        doi = COALESCE(NULLIF(?, ''), doi),
                        pmid = COALESCE(NULLIF(?, ''), pmid),
                        arxiv_id = COALESCE(NULLIF(?, ''), arxiv_id),
                        normalized_title = COALESCE(NULLIF(?, ''), normalized_title),
                        zotero_item_key = COALESCE(NULLIF(?, ''), zotero_item_key),
                        last_seen_at = ?
                    WHERE id = ?
                    """,
                    (
                        paper.input_id,
                        paper.source,
                        paper.title,
                        keys["doi"],
                        keys["pmid"],
                        keys["arxiv_id"],
                        keys["normalized_title"],
                        zotero_item_key,
                        now,
                        existing["id"],
                    ),
                )
                return
            conn.execute(
                """
                INSERT INTO seen_papers(
                    input_id, source, title, doi, pmid, arxiv_id, normalized_title,
                    zotero_item_key, first_seen_at, last_seen_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper.input_id,
                    paper.source,
                    paper.title,
                    keys["doi"],
                    keys["pmid"],
                    keys["arxiv_id"],
                    keys["normalized_title"],
                    zotero_item_key,
                    now,
                    now,
                ),
            )

    def record_annotation(self, run_id: int | None, annotation: Annotation) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO annotations(
                    run_id, input_id, annotation_json, recommended_action,
                    relevance_score, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    annotation.input_id,
                    json.dumps(annotation.to_dict(), ensure_ascii=False),
                    annotation.recommended_action,
                    annotation.relevance_score,
                    utc_now_iso(),
                ),
            )

    def zotero_item_exists(self, paper: PaperCandidate) -> bool:
        keys = _paper_keys(paper)
        with self.connect() as conn:
            if paper.input_id:
                row = conn.execute(
                    "SELECT 1 FROM zotero_items WHERE input_id = ? LIMIT 1",
                    (paper.input_id,),
                ).fetchone()
                if row:
                    return True
            for column in ("doi", "pmid"):
                value = keys[column]
                if not value:
                    continue
                row = conn.execute(
                    f"SELECT 1 FROM zotero_items WHERE {column} = ? LIMIT 1",
                    (value,),
                ).fetchone()
                if row:
                    return True
            seen = self.find_seen_match(paper)
            return bool(seen and seen["zotero_item_key"])

    def record_zotero_item(
        self,
        paper: PaperCandidate,
        *,
        zotero_item_key: str,
        collection_key: str,
        item: dict[str, Any],
    ) -> None:
        keys = _paper_keys(paper)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO zotero_items(
                    input_id, doi, pmid, zotero_item_key, collection_key,
                    item_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper.input_id,
                    keys["doi"],
                    keys["pmid"],
                    zotero_item_key,
                    collection_key,
                    json.dumps(item, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )


def _paper_keys(paper: PaperCandidate) -> dict[str, str]:
    return {
        "doi": normalize_doi(paper.doi),
        "pmid": normalize_pmid(paper.pmid),
        "arxiv_id": normalize_arxiv_id(paper.arxiv_id),
        "normalized_title": normalize_title(paper.title),
    }
