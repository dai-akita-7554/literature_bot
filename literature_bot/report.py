from __future__ import annotations

from pathlib import Path

from literature_bot.models import Annotation, PaperCandidate, utc_now_iso


def write_markdown_report(
    *,
    reports_dir: str | Path,
    stats: dict[str, int | str],
    accepted: list[tuple[PaperCandidate, Annotation]],
    manual_review: list[tuple[PaperCandidate, Annotation]],
    errors: list[str],
) -> str:
    reports_path = Path(reports_dir)
    reports_path.mkdir(parents=True, exist_ok=True)
    path = reports_path / f"weekly_report_{_timestamp_for_filename()}.md"
    content = build_markdown_report(
        stats=stats,
        accepted=accepted,
        manual_review=manual_review,
        errors=errors,
    )
    path.write_text(content, encoding="utf-8")
    return str(path)


def build_markdown_report(
    *,
    stats: dict[str, int | str],
    accepted: list[tuple[PaperCandidate, Annotation]],
    manual_review: list[tuple[PaperCandidate, Annotation]],
    errors: list[str],
) -> str:
    lines = [
        "# Literature Bot Weekly Report",
        "",
        f"- 実行日時: {stats.get('run_started_at', utc_now_iso())}",
        f"- 取得候補数: {stats.get('candidate_count', 0)}",
        f"- 新規候補数: {stats.get('new_candidate_count', 0)}",
        f"- 採択数: {stats.get('accepted_count', 0)}",
        f"- 除外数: {stats.get('rejected_count', 0)}",
        f"- manual_review数: {stats.get('manual_review_count', 0)}",
        f"- Zotero登録数: {stats.get('zotero_registered_count', 0)}",
        "",
        "## 採択論文一覧",
        "",
    ]
    if accepted:
        for paper, annotation in accepted:
            lines.extend(_paper_lines(paper, annotation))
    else:
        lines.append("- なし")

    lines.extend(["", "## manual_review論文一覧", ""])
    if manual_review:
        for paper, annotation in manual_review:
            lines.extend(_paper_lines(paper, annotation))
    else:
        lines.append("- なし")

    lines.extend(["", "## エラー一覧", ""])
    if errors:
        lines.extend(f"- {error}" for error in errors)
    else:
        lines.append("- なし")

    lines.append("")
    return "\n".join(lines)


def _paper_lines(paper: PaperCandidate, annotation: Annotation) -> list[str]:
    return [
        f"- {paper.title}",
        f"  - input_id: {paper.input_id}",
        f"  - journal: {paper.journal}",
        f"  - date: {paper.published_date}",
        f"  - score: {annotation.relevance_score}",
        f"  - action: {annotation.recommended_action}",
        f"  - reason: {annotation.reason}",
        f"  - url: {paper.url}",
    ]


def _timestamp_for_filename() -> str:
    return utc_now_iso().replace(":", "").replace("-", "").replace("+", "Z")
