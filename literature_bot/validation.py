from __future__ import annotations

from typing import Any

from literature_bot.models import (
    ALLOWED_RECOMMENDED_ACTIONS,
    Annotation,
    PaperCandidate,
)


class AnnotationValidationError(ValueError):
    pass


def validate_annotation(data: dict[str, Any], input_ids: set[str]) -> Annotation:
    if not isinstance(data, dict):
        raise AnnotationValidationError("Annotation is not an object")

    input_id = data.get("input_id")
    if not isinstance(input_id, str) or input_id not in input_ids:
        raise AnnotationValidationError(f"Unknown input_id: {input_id}")

    is_relevant = data.get("is_relevant")
    if not isinstance(is_relevant, bool):
        raise AnnotationValidationError(f"is_relevant must be boolean: {input_id}")

    relevance_score = data.get("relevance_score")
    if isinstance(relevance_score, bool) or not isinstance(relevance_score, int):
        raise AnnotationValidationError(f"relevance_score must be integer: {input_id}")
    if not 1 <= relevance_score <= 5:
        raise AnnotationValidationError(f"relevance_score out of range: {input_id}")

    summary_ja = data.get("summary_ja")
    if not isinstance(summary_ja, str) or not summary_ja.strip():
        raise AnnotationValidationError(f"summary_ja is empty: {input_id}")

    tags = data.get("tags")
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise AnnotationValidationError(f"tags must be list[str]: {input_id}")

    reason = data.get("reason", "")
    if not isinstance(reason, str):
        raise AnnotationValidationError(f"reason must be string: {input_id}")

    recommended_action = data.get("recommended_action")
    if recommended_action not in ALLOWED_RECOMMENDED_ACTIONS:
        raise AnnotationValidationError(f"Invalid recommended_action: {input_id}")

    return Annotation(
        input_id=input_id,
        is_relevant=is_relevant,
        relevance_score=relevance_score,
        summary_ja=summary_ja.strip(),
        tags=[tag.strip() for tag in tags if tag.strip()][:8],
        reason=reason.strip(),
        recommended_action=recommended_action,
    )


def validate_annotations(
    raw_annotations: Any,
    papers: list[PaperCandidate],
) -> list[Annotation]:
    input_ids = {paper.input_id for paper in papers}
    if not isinstance(raw_annotations, list):
        return [
            Annotation.manual_review(paper.input_id, "Codex output was not a JSON array")
            for paper in papers
        ]

    raw_by_input: dict[str, dict[str, Any]] = {}
    for item in raw_annotations:
        if not isinstance(item, dict):
            continue
        input_id = item.get("input_id")
        if isinstance(input_id, str) and input_id in input_ids:
            raw_by_input[input_id] = item

    validated: list[Annotation] = []
    for paper in papers:
        raw = raw_by_input.get(paper.input_id)
        if raw is None:
            validated.append(
                Annotation.manual_review(
                    paper.input_id,
                    "Codex output did not include this input_id",
                )
            )
            continue
        try:
            validated.append(validate_annotation(raw, input_ids))
        except AnnotationValidationError as exc:
            validated.append(Annotation.manual_review(paper.input_id, str(exc)))
    return validated
