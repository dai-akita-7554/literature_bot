from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

from literature_bot.annotators import CodexAnnotator
from literature_bot.collectors import PubMedCollector
from literature_bot.config import AppConfig, ensure_data_dirs, load_config
from literature_bot.db import StateDB
from literature_bot.dedupe import dedupe_candidates
from literature_bot.logging_utils import configure_logging
from literature_bot.models import Annotation, PaperCandidate, utc_now_iso
from literature_bot.normalize import (
    normalize_arxiv_id,
    normalize_doi,
    normalize_pmid,
    normalize_space,
)
from literature_bot.report import write_markdown_report
from literature_bot.validation import validate_annotations
from literature_bot.zotero_sync import ZoteroSync

logger = logging.getLogger(__name__)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PubMed to Zotero literature bot")
    parser.add_argument("--config", default="config.yml", help="path/to/config.yml")
    parser.add_argument("--dry-run", action="store_true", help="do not write to Zotero")
    parser.add_argument("--max-results", type=int, help="override one-run max results")
    parser.add_argument("--skip-zotero", action="store_true", help="skip Zotero sync")
    parser.add_argument("--skip-annotation", action="store_true", help="skip Codex annotation")
    parser.add_argument("--since", help="YYYY-MM-DD")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = parse_args(argv)
    stats: dict[str, int | str] = {"run_started_at": utc_now_iso()}
    errors: list[str] = []
    accepted: list[tuple[PaperCandidate, Annotation]] = []
    manual_review: list[tuple[PaperCandidate, Annotation]] = []
    config: AppConfig | None = None
    db: StateDB | None = None
    run_id: int | None = None
    exit_code = 0

    try:
        config = load_config(
            args.config,
            dry_run_override=True if args.dry_run else None,
            max_results_override=args.max_results,
        )
        ensure_data_dirs(config.data_dir)
        db = StateDB(config.db_path)
        db.initialize()
        run_id = db.create_run(args.config)

        since = _parse_since(args.since)
        collector = PubMedCollector(
            search_query=config.pubmed.search_query,
            email=config.environment.ncbi_email,
            api_key=config.environment.ncbi_api_key,
        )
        papers = collector.collect(
            lookback_days=config.pubmed.lookback_days,
            max_results=config.annotation.max_results,
            since=since,
        )
        papers = [_normalize_candidate(paper) for paper in papers]
        stats["candidate_count"] = len(papers)

        new_papers, duplicates = dedupe_candidates(papers, db.load_seen_index())
        stats["new_candidate_count"] = len(new_papers)
        stats["duplicate_count"] = len(duplicates)
        candidate_path = _save_json(
            config.data_dir / "candidates",
            "candidates",
            {
                "generated_at": utc_now_iso(),
                "all_candidates": [paper.to_dict() for paper in papers],
                "new_candidates": [paper.to_dict() for paper in new_papers],
                "duplicates": [duplicate.to_dict() for duplicate in duplicates],
            },
        )
        logger.info("Saved candidates to %s", candidate_path)

        if args.skip_annotation:
            annotations = [
                Annotation.manual_review(paper.input_id, "Annotation skipped by CLI")
                for paper in new_papers
            ]
        else:
            annotator = CodexAnnotator(
                backend=config.annotation.codex_backend,
                model=config.annotation.codex_model,
                codex_bin=config.environment.codex_bin,
                openai_api_key=config.environment.openai_api_key,
            )
            annotations = annotator.annotate_batch(new_papers)

        annotations = validate_annotations(
            [annotation.to_dict() for annotation in annotations],
            new_papers,
        )
        annotation_path = _save_json(
            config.data_dir / "annotations",
            "annotations",
            {
                "generated_at": utc_now_iso(),
                "annotations": [annotation.to_dict() for annotation in annotations],
            },
        )
        logger.info("Saved annotations to %s", annotation_path)

        annotation_by_id = {annotation.input_id: annotation for annotation in annotations}
        accepted = [
            (paper, annotation_by_id[paper.input_id])
            for paper in new_papers
            if _is_accepted(annotation_by_id[paper.input_id], config.annotation.minimum_relevance_score)
        ]
        manual_review = [
            (paper, annotation_by_id[paper.input_id])
            for paper in new_papers
            if annotation_by_id[paper.input_id].recommended_action == "manual_review"
        ]
        rejected = [
            annotation
            for annotation in annotations
            if annotation.recommended_action == "reject"
        ]
        stats["accepted_count"] = len(accepted)
        stats["manual_review_count"] = len(manual_review)
        stats["rejected_count"] = len(rejected)

        zotero = ZoteroSync(
            library_type=config.zotero.library_type,
            library_id=config.zotero.library_id,
            collection_key=config.zotero.collection_key,
            api_key=config.environment.zotero_api_key,
            minimum_relevance_score=config.annotation.minimum_relevance_score,
            db=db,
        )
        zotero_result = zotero.sync(
            new_papers,
            annotations,
            dry_run=config.dry_run,
            skip_zotero=args.skip_zotero,
            reports_dir=config.data_dir / "reports",
        )
        errors.extend(zotero_result.errors)
        stats["zotero_registered_count"] = zotero_result.registered_count
        stats["zotero_planned_count"] = len(zotero_result.planned)
        if zotero_result.dry_run_report_path:
            stats["zotero_plan_path"] = zotero_result.dry_run_report_path

        for annotation in annotations:
            db.record_annotation(run_id, annotation)

        if config.dry_run or args.skip_zotero:
            logger.info("dry_run/skip_zotero is active; seen_papers is not updated")
        else:
            for paper in new_papers:
                annotation = annotation_by_id.get(paper.input_id)
                if (
                    annotation
                    and _is_accepted(annotation, config.annotation.minimum_relevance_score)
                    and paper.input_id not in zotero_result.registered
                    and paper.input_id not in zotero_result.skipped_existing
                ):
                    continue
                db.upsert_seen_paper(
                    paper,
                    zotero_item_key=zotero_result.registered.get(paper.input_id, ""),
                )

    except Exception as exc:
        logger.exception("Run failed")
        errors.append(str(exc))
        exit_code = 1
    finally:
        reports_dir = (config.data_dir / "reports") if config else Path("data/reports")
        try:
            report_path = write_markdown_report(
                reports_dir=reports_dir,
                stats=stats,
                accepted=accepted,
                manual_review=manual_review,
                errors=errors,
            )
            logger.info("Saved report to %s", report_path)
            stats["report_path"] = report_path
        except Exception as report_exc:
            logger.exception("Failed to write report")
            errors.append(f"Failed to write report: {report_exc}")

        if db:
            db.finish_run(
                run_id,
                status="failed" if exit_code else "completed",
                stats=stats,
                errors=errors,
            )

    return exit_code


def _normalize_candidate(paper: PaperCandidate) -> PaperCandidate:
    return PaperCandidate(
        input_id=paper.input_id,
        source=normalize_space(paper.source),
        title=normalize_space(paper.title),
        authors=[normalize_space(author) for author in paper.authors if normalize_space(author)],
        abstract=normalize_space(paper.abstract),
        journal=normalize_space(paper.journal),
        year=paper.year,
        published_date=normalize_space(paper.published_date),
        doi=normalize_doi(paper.doi),
        pmid=normalize_pmid(paper.pmid),
        arxiv_id=normalize_arxiv_id(paper.arxiv_id),
        url=normalize_space(paper.url),
        retrieved_at=paper.retrieved_at,
    )


def _is_accepted(annotation: Annotation, minimum_score: int) -> bool:
    return (
        annotation.is_relevant
        and annotation.relevance_score >= minimum_score
        and annotation.recommended_action == "keep"
    )


def _parse_since(value: str | None) -> date | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def _save_json(directory: Path, prefix: str, payload: dict[str, Any]) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = utc_now_iso().replace(":", "").replace("-", "").replace("+", "Z")
    path = directory / f"{prefix}_{timestamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
