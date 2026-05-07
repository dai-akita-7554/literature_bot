from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from literature_bot.annotators.prompts import build_screening_prompt
from literature_bot.models import Annotation, PaperCandidate
from literature_bot.normalize import slugify_tag
from literature_bot.validation import validate_annotations

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CodexAnnotator:
    backend: str = "mock"
    model: str = "gpt-5.3-codex"
    codex_bin: str = ""
    openai_api_key: str = ""

    def annotate_batch(self, papers: list[PaperCandidate]) -> list[Annotation]:
        if not papers:
            return []
        if self.backend == "mock":
            return MockAnnotator().annotate_batch(papers)

        prompt = build_screening_prompt(papers)
        try:
            raw_output = self._call_codex_sdk(prompt)
            parsed = parse_json_array_from_text(raw_output)
            if parsed is None:
                return [
                    Annotation.manual_review(
                        paper.input_id,
                        "Codex output could not be parsed as JSON array",
                    )
                    for paper in papers
                ]
            return validate_annotations(parsed, papers)
        except Exception as exc:
            logger.exception("Codex annotation failed")
            return [
                Annotation.manual_review(paper.input_id, f"Codex annotation failed: {exc}")
                for paper in papers
            ]

    def _call_codex_sdk(self, prompt: str) -> str:
        if self.backend == "codex_sdk":
            return self._call_local_codex_sdk(prompt)
        if self.backend == "openai_responses":
            return self._call_openai_responses(prompt)
        raise ValueError(f"Unsupported Codex backend: {self.backend}")

    def _call_local_codex_sdk(self, prompt: str) -> str:
        try:
            from codex_app_server import AppServerConfig, Codex  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "codex_app_server is not installed. Use CODEX_BACKEND=mock for dry-run "
                "or install the experimental Codex Python SDK from a local Codex checkout."
            ) from exc

        if self.codex_bin:
            config = AppServerConfig(codex_bin=self.codex_bin)
            context = Codex(config)
        else:
            context = Codex()

        with context as codex:
            thread = codex.thread_start(model=self.model)
            result = thread.run(prompt)
        return str(getattr(result, "final_response", result))

    def _call_openai_responses(self, prompt: str) -> str:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("openai package is not installed") from exc

        kwargs: dict[str, str] = {}
        if self.openai_api_key:
            kwargs["api_key"] = self.openai_api_key
        client = OpenAI(**kwargs)
        response = client.responses.create(model=self.model, input=prompt)
        output_text = getattr(response, "output_text", None)
        if output_text:
            return str(output_text)
        return str(response)


class MockAnnotator:
    relevant_terms = {
        "microelectrode": "MEA",
        "multi-electrode": "MEA",
        "multielectrode": "MEA",
        " mea ": "MEA",
        "neuronal culture": "neuronal-culture",
        "neural culture": "neuronal-culture",
        "cultured neuron": "neuronal-culture",
        "pdms": "pdms",
        "microfluidic": "microfluidics",
        "microchannel": "microchannel",
        "surface modification": "surface-modification",
        "electrophysiolog": "electrophysiology",
        "in vitro": "in-vitro",
    }
    exclusion_terms = {
        "clinical eeg": "臨床EEGのみの可能性",
        "cmos circuit": "CMOS回路設計のみの可能性",
        "circuit design": "回路設計のみの可能性",
    }

    def annotate_batch(self, papers: list[PaperCandidate]) -> list[Annotation]:
        return [self._annotate(paper) for paper in papers]

    def _annotate(self, paper: PaperCandidate) -> Annotation:
        if not paper.abstract.strip():
            return Annotation.manual_review(
                paper.input_id,
                "abstractが不足しているため判断不能",
                summary_ja="abstractが不足しているため、指定分野との関連性は手動確認が必要です。",
            )

        text = f" {paper.title} {paper.abstract} ".lower()
        exclusions = [reason for term, reason in self.exclusion_terms.items() if term in text]
        matched_tags = sorted(
            {tag for term, tag in self.relevant_terms.items() if term in text}
        )
        score = min(5, max(1, len(matched_tags)))
        if "MEA" in matched_tags and "neuronal-culture" in matched_tags:
            score = max(score, 4)
        if "microfluidics" in matched_tags and "neuronal-culture" in matched_tags:
            score = max(score, 3)
        if exclusions and score < 4:
            return Annotation(
                input_id=paper.input_id,
                is_relevant=False,
                relevance_score=1,
                summary_ja=_mock_summary(paper),
                tags=[slugify_tag(tag) for tag in matched_tags[:8]],
                reason="; ".join(exclusions),
                recommended_action="reject",
            )

        is_relevant = score >= 3
        return Annotation(
            input_id=paper.input_id,
            is_relevant=is_relevant,
            relevance_score=score,
            summary_ja=_mock_summary(paper),
            tags=[slugify_tag(tag) for tag in matched_tags[:8]],
            reason=(
                "指定分野のキーワードが複数含まれるため採択候補"
                if is_relevant
                else "指定分野との接点が弱いため除外候補"
            ),
            recommended_action="keep" if is_relevant else "reject",
        )


def parse_json_array_from_text(text: str) -> list[Any] | None:
    stripped = text.strip()
    try:
        payload = json.loads(stripped)
        return payload if isinstance(payload, list) else None
    except json.JSONDecodeError:
        pass

    for start, char in enumerate(text):
        if char != "[":
            continue
        candidate = _extract_balanced_array(text, start)
        if candidate is None:
            continue
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, list):
            return payload
    return None


def _extract_balanced_array(text: str, start: int) -> str | None:
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _mock_summary(paper: PaperCandidate) -> str:
    title = paper.title.strip() or "無題"
    abstract = paper.abstract.strip()
    if abstract:
        summary = f"{title}。要旨から、{abstract[:120]}"
    else:
        summary = f"{title}。要旨が不足しています。"
    return summary[:200]
