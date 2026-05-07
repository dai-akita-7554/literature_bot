from __future__ import annotations

from copy import deepcopy

from literature_bot.models import DuplicateRecord, PaperCandidate
from literature_bot.normalize import (
    normalize_arxiv_id,
    normalize_doi,
    normalize_pmid,
    normalize_title,
)


SeenIndex = dict[str, set[str]]


def match_duplicate(paper: PaperCandidate, seen_index: SeenIndex) -> tuple[str, str] | None:
    checks = (
        ("doi", normalize_doi(paper.doi)),
        ("pmid", normalize_pmid(paper.pmid)),
        ("arxiv_id", normalize_arxiv_id(paper.arxiv_id)),
        ("normalized_title", normalize_title(paper.title)),
    )
    for key, value in checks:
        if value and value in seen_index.get(key, set()):
            return key, value
    return None


def dedupe_candidates(
    papers: list[PaperCandidate],
    seen_index: SeenIndex,
) -> tuple[list[PaperCandidate], list[DuplicateRecord]]:
    working_index: SeenIndex = deepcopy(seen_index)
    for key in ("doi", "pmid", "arxiv_id", "normalized_title"):
        working_index.setdefault(key, set())

    unique: list[PaperCandidate] = []
    duplicates: list[DuplicateRecord] = []
    for paper in papers:
        match = match_duplicate(paper, working_index)
        if match:
            duplicates.append(
                DuplicateRecord(paper=paper, matched_by=match[0], matched_value=match[1])
            )
            continue
        unique.append(paper)
        _add_to_index(paper, working_index)
    return unique, duplicates


def _add_to_index(paper: PaperCandidate, index: SeenIndex) -> None:
    values = {
        "doi": normalize_doi(paper.doi),
        "pmid": normalize_pmid(paper.pmid),
        "arxiv_id": normalize_arxiv_id(paper.arxiv_id),
        "normalized_title": normalize_title(paper.title),
    }
    for key, value in values.items():
        if value:
            index.setdefault(key, set()).add(value)
