from literature_bot.annotators.codex_annotator import CodexAnnotator, parse_json_array_from_text
from literature_bot.models import PaperCandidate
from literature_bot.validation import validate_annotations


def paper() -> PaperCandidate:
    return PaperCandidate(
        input_id="pubmed:123",
        source="pubmed",
        title="MEA neuronal culture",
        abstract="Microelectrode array recording of neuronal culture.",
    )


def test_validate_annotations_accepts_valid_annotation() -> None:
    annotations = validate_annotations(
        [
            {
                "input_id": "pubmed:123",
                "is_relevant": True,
                "relevance_score": 4,
                "summary_ja": "MEA上の神経細胞培養を扱う研究。",
                "tags": ["MEA", "neuronal culture"],
                "reason": "対象分野に合致する",
                "recommended_action": "keep",
            }
        ],
        [paper()],
    )
    assert annotations[0].recommended_action == "keep"
    assert annotations[0].relevance_score == 4


def test_invalid_annotation_becomes_manual_review() -> None:
    annotations = validate_annotations(
        [
            {
                "input_id": "pubmed:123",
                "is_relevant": True,
                "relevance_score": 6,
                "summary_ja": "不正なスコア。",
                "tags": ["MEA"],
                "reason": "score out of range",
                "recommended_action": "keep",
            }
        ],
        [paper()],
    )
    assert annotations[0].recommended_action == "manual_review"


def test_parse_json_array_recovers_markdown_wrapped_json() -> None:
    raw = 'Here:\n```json\n[{"input_id":"pubmed:123"}]\n```'
    assert parse_json_array_from_text(raw) == [{"input_id": "pubmed:123"}]


def test_invalid_json_becomes_manual_review() -> None:
    class BadAnnotator(CodexAnnotator):
        def _call_codex_sdk(self, prompt: str) -> str:
            return "not json"

    annotations = BadAnnotator(backend="codex_sdk").annotate_batch([paper()])
    assert annotations[0].recommended_action == "manual_review"
