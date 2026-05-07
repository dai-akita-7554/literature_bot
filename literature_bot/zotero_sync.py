from __future__ import annotations

import html
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from literature_bot.db import StateDB
from literature_bot.models import Annotation, PaperCandidate, utc_now_iso
from literature_bot.normalize import normalize_doi, normalize_pmid, slugify_tag

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ZoteroSyncResult:
    registered: dict[str, str] = field(default_factory=dict)
    skipped_existing: list[str] = field(default_factory=list)
    planned: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run_report_path: str = ""

    @property
    def registered_count(self) -> int:
        return len(self.registered)


class ZoteroSync:
    API_BASE = "https://api.zotero.org"

    def __init__(
        self,
        *,
        library_type: str,
        library_id: str,
        collection_key: str,
        api_key: str = "",
        minimum_relevance_score: int = 3,
        db: StateDB | None = None,
        session: requests.Session | None = None,
        retries: int = 3,
        timeout: int = 30,
    ) -> None:
        self.library_type = library_type
        self.library_id = library_id
        self.collection_key = collection_key
        self.api_key = api_key
        self.minimum_relevance_score = minimum_relevance_score
        self.db = db
        self.session = session or requests.Session()
        self.retries = retries
        self.timeout = timeout

    def sync(
        self,
        papers: list[PaperCandidate],
        annotations: list[Annotation],
        *,
        dry_run: bool,
        skip_zotero: bool = False,
        reports_dir: str | Path = "data/reports",
    ) -> ZoteroSyncResult:
        annotations_by_id = {annotation.input_id: annotation for annotation in annotations}
        result = ZoteroSyncResult()
        for paper in papers:
            annotation = annotations_by_id.get(paper.input_id)
            if annotation is None or not self._should_register(annotation):
                continue
            item = build_zotero_item(paper, annotation, self.collection_key)
            note = build_zotero_note(paper, annotation)
            result.planned.append({"paper": paper.to_dict(), "item": item, "note": note})

        if dry_run or skip_zotero:
            result.dry_run_report_path = self._write_dry_run_report(
                result.planned,
                reports_dir=reports_dir,
                mode="dry_run" if dry_run else "skip_zotero",
            )
            return result

        if not self.api_key:
            result.errors.append("ZOTERO_API_KEY is not set")
            return result

        for planned in result.planned:
            paper = PaperCandidate.from_dict(planned["paper"])
            if self.db and self.db.zotero_item_exists(paper):
                result.skipped_existing.append(paper.input_id)
                continue
            try:
                key = self._create_item(planned["item"])
                self._create_note(key, planned["note"])
                result.registered[paper.input_id] = key
                if self.db:
                    self.db.record_zotero_item(
                        paper,
                        zotero_item_key=key,
                        collection_key=self.collection_key,
                        item=planned["item"],
                    )
            except Exception as exc:
                logger.exception("Zotero sync failed for %s", paper.input_id)
                result.errors.append(f"{paper.input_id}: {exc}")
        return result

    def _should_register(self, annotation: Annotation) -> bool:
        return (
            annotation.is_relevant
            and annotation.relevance_score >= self.minimum_relevance_score
            and annotation.recommended_action == "keep"
        )

    def _create_item(self, item: dict[str, Any]) -> str:
        response = self._request("POST", self._items_url(), json_payload=[item])
        payload = response.json()
        successful = payload.get("successful", {})
        first = successful.get("0") or successful.get(0)
        if not first or not first.get("key"):
            raise RuntimeError(f"Unexpected Zotero create response: {payload}")
        return str(first["key"])

    def _create_note(self, parent_key: str, note_html: str) -> None:
        note = {"itemType": "note", "parentItem": parent_key, "note": note_html}
        self._request("POST", self._items_url(), json_payload=[note])

    def _items_url(self) -> str:
        library_path = _library_path(self.library_type, self.library_id)
        return f"{self.API_BASE}/{library_path}/items"

    def _request(
        self,
        method: str,
        url: str,
        *,
        json_payload: list[dict[str, Any]] | None = None,
    ) -> requests.Response:
        headers = {
            "Zotero-API-Version": "3",
            "Zotero-API-Key": self.api_key,
            "Content-Type": "application/json",
            "User-Agent": "literature-bot/0.1",
        }
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    headers=headers,
                    json=json_payload,
                    timeout=self.timeout,
                )
                if response.status_code in {408, 429, 500, 502, 503, 504}:
                    raise requests.HTTPError(
                        f"Retryable Zotero error {response.status_code}",
                        response=response,
                    )
                response.raise_for_status()
                return response
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.retries:
                    break
                wait = min(2**attempt, 10)
                logger.warning("Zotero request failed; retrying in %ss: %s", wait, exc)
                time.sleep(wait)
        raise RuntimeError(f"Zotero request failed after retries: {last_error}")

    def _write_dry_run_report(
        self,
        planned: list[dict[str, Any]],
        *,
        reports_dir: str | Path,
        mode: str,
    ) -> str:
        reports_path = Path(reports_dir)
        reports_path.mkdir(parents=True, exist_ok=True)
        path = reports_path / f"zotero_{mode}_{_timestamp_for_filename()}.json"
        payload = {
            "mode": mode,
            "generated_at": utc_now_iso(),
            "collection_key": self.collection_key,
            "planned_count": len(planned),
            "items": planned,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)


def build_zotero_item(
    paper: PaperCandidate,
    annotation: Annotation,
    collection_key: str,
) -> dict[str, Any]:
    return {
        "itemType": "journalArticle",
        "title": paper.title,
        "creators": [_creator_from_author(author) for author in paper.authors],
        "publicationTitle": paper.journal,
        "date": paper.published_date or (str(paper.year) if paper.year else ""),
        "DOI": normalize_doi(paper.doi),
        "url": paper.url,
        "abstractNote": paper.abstract,
        "tags": [{"tag": tag} for tag in _zotero_tags(paper, annotation)],
        "collections": [collection_key],
    }


def build_zotero_note(paper: PaperCandidate, annotation: Annotation) -> str:
    retrieved_at = paper.retrieved_at or utc_now_iso()
    text = f"""
【AI要約】
{annotation.summary_ja}

【関連性判定】
score: {annotation.relevance_score}
reason: {annotation.reason}

【取得情報】
source: {paper.source}
pmid: {normalize_pmid(paper.pmid)}
doi: {normalize_doi(paper.doi)}
retrieved_at: {retrieved_at}
""".strip()
    paragraphs = [
        f"<p>{html.escape(line) if line else '<br/>'}</p>" for line in text.splitlines()
    ]
    return "\n".join(paragraphs)


def _zotero_tags(paper: PaperCandidate, annotation: Annotation) -> list[str]:
    tags = [
        f"auto/source/{slugify_tag(paper.source or 'unknown')}",
        f"auto/priority/{annotation.relevance_score}",
        "status/to-review",
    ]
    for tag in annotation.tags[:8]:
        slug = slugify_tag(tag)
        if slug:
            tags.append(f"auto/topic/{slug}")
    return list(dict.fromkeys(tags))


def _creator_from_author(author: str) -> dict[str, str]:
    parts = [part for part in author.strip().split() if part]
    if not parts:
        return {"creatorType": "author", "name": author}
    if len(parts) == 1:
        return {"creatorType": "author", "lastName": parts[0], "firstName": ""}
    return {
        "creatorType": "author",
        "firstName": " ".join(parts[:-1]),
        "lastName": parts[-1],
    }


def _library_path(library_type: str, library_id: str) -> str:
    normalized = library_type.lower()
    if normalized in {"user", "users"}:
        return f"users/{library_id}"
    if normalized in {"group", "groups"}:
        return f"groups/{library_id}"
    raise ValueError("zotero.library_type must be user or group")


def _timestamp_for_filename() -> str:
    return utc_now_iso().replace(":", "").replace("-", "").replace("+", "Z")
