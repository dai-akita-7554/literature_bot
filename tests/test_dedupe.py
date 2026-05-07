from literature_bot.dedupe import dedupe_candidates, match_duplicate
from literature_bot.models import PaperCandidate


def paper(**overrides: str) -> PaperCandidate:
    data = {
        "input_id": "pubmed:1",
        "source": "pubmed",
        "title": "MEA with neuronal culture",
        "doi": "10.1000/test",
        "pmid": "1",
    }
    data.update(overrides)
    return PaperCandidate(**data)


def test_duplicate_priority_uses_doi_before_pmid() -> None:
    seen = {
        "doi": {"10.1000/test"},
        "pmid": {"1"},
        "arxiv_id": set(),
        "normalized_title": set(),
    }
    assert match_duplicate(paper(), seen) == ("doi", "10.1000/test")


def test_dedupe_detects_duplicates_within_batch_by_title() -> None:
    first = paper(input_id="pubmed:1", doi="", pmid="1")
    second = paper(input_id="pubmed:2", doi="", pmid="2")
    unique, duplicates = dedupe_candidates(
        [first, second],
        {"doi": set(), "pmid": set(), "arxiv_id": set(), "normalized_title": set()},
    )
    assert [item.input_id for item in unique] == ["pubmed:1"]
    assert duplicates[0].matched_by == "normalized_title"
