from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


RecommendedAction = Literal["keep", "reject", "manual_review"]
ALLOWED_RECOMMENDED_ACTIONS: set[str] = {"keep", "reject", "manual_review"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass(slots=True)
class PaperCandidate:
    input_id: str
    source: str
    title: str
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    journal: str = ""
    year: int | None = None
    published_date: str = ""
    doi: str = ""
    pmid: str = ""
    arxiv_id: str = ""
    url: str = ""
    retrieved_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PaperCandidate":
        values = {field_name: data.get(field_name) for field_name in cls.__dataclass_fields__}
        values["authors"] = list(values.get("authors") or [])
        values["year"] = _coerce_optional_int(values.get("year"))
        values["retrieved_at"] = values.get("retrieved_at") or utc_now_iso()
        for field_name in (
            "input_id",
            "source",
            "title",
            "abstract",
            "journal",
            "published_date",
            "doi",
            "pmid",
            "arxiv_id",
            "url",
            "retrieved_at",
        ):
            values[field_name] = str(values.get(field_name) or "")
        return cls(**values)


@dataclass(slots=True)
class Annotation:
    input_id: str
    is_relevant: bool
    relevance_score: int
    summary_ja: str
    tags: list[str] = field(default_factory=list)
    reason: str = ""
    recommended_action: RecommendedAction = "manual_review"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def manual_review(
        cls,
        input_id: str,
        reason: str,
        summary_ja: str = "判定結果を自動検証できなかったため、手動確認が必要です。",
    ) -> "Annotation":
        return cls(
            input_id=input_id,
            is_relevant=False,
            relevance_score=1,
            summary_ja=summary_ja,
            tags=["manual-review"],
            reason=reason,
            recommended_action="manual_review",
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Annotation":
        return cls(
            input_id=str(data.get("input_id", "")),
            is_relevant=bool(data.get("is_relevant", False)),
            relevance_score=int(data.get("relevance_score", 1)),
            summary_ja=str(data.get("summary_ja", "")),
            tags=list(data.get("tags") or []),
            reason=str(data.get("reason", "")),
            recommended_action=data.get("recommended_action", "manual_review"),
        )


@dataclass(slots=True)
class DuplicateRecord:
    paper: PaperCandidate
    matched_by: str
    matched_value: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "paper": self.paper.to_dict(),
            "matched_by": self.matched_by,
            "matched_value": self.matched_value,
        }


def _coerce_optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
