from pathlib import Path

from literature_bot.models import Annotation, PaperCandidate
from literature_bot.zotero_sync import ZoteroSync


def test_paper_candidate_round_trip() -> None:
    paper = PaperCandidate(
        input_id="pubmed:42",
        source="pubmed",
        title="MEA culture",
        authors=["Ada Lovelace"],
        year=2026,
    )
    assert PaperCandidate.from_dict(paper.to_dict()).to_dict()["input_id"] == "pubmed:42"


def test_dry_run_does_not_call_zotero_api(tmp_path: Path) -> None:
    class FailingSession:
        def request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise AssertionError("Zotero API should not be called in dry-run")

    paper = PaperCandidate(
        input_id="pubmed:7",
        source="pubmed",
        title="Microelectrode array neuronal culture",
        authors=["Jane Doe"],
        abstract="Microelectrode array recordings from neuronal culture.",
        journal="Example Journal",
        doi="10.1000/example",
        pmid="7",
        url="https://pubmed.ncbi.nlm.nih.gov/7/",
    )
    annotation = Annotation(
        input_id="pubmed:7",
        is_relevant=True,
        relevance_score=5,
        summary_ja="MEA上の神経細胞培養を扱う研究。",
        tags=["MEA", "neuronal culture"],
        reason="対象分野と強く関連する",
        recommended_action="keep",
    )
    sync = ZoteroSync(
        library_type="user",
        library_id="123",
        collection_key="ABC",
        api_key="dummy",
        session=FailingSession(),
    )
    result = sync.sync([paper], [annotation], dry_run=True, reports_dir=tmp_path)
    assert result.registered_count == 0
    assert len(result.planned) == 1
    assert Path(result.dry_run_report_path).exists()
