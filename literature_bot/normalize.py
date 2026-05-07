from __future__ import annotations

import re
import unicodedata

_DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
)


def normalize_space(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def normalize_doi(value: str | None) -> str:
    doi = normalize_space(value).lower()
    for prefix in _DOI_PREFIXES:
        if doi.startswith(prefix):
            doi = doi[len(prefix) :]
            break
    doi = doi.strip().strip(".,;")
    return doi


def normalize_pmid(value: str | None) -> str:
    return re.sub(r"\D+", "", value or "")


def normalize_arxiv_id(value: str | None) -> str:
    arxiv_id = normalize_space(value).lower()
    arxiv_id = arxiv_id.removeprefix("arxiv:")
    arxiv_id = arxiv_id.removeprefix("https://arxiv.org/abs/")
    return arxiv_id


def normalize_title(value: str | None) -> str:
    normalized = unicodedata.normalize("NFKC", value or "").lower()
    chars: list[str] = []
    for char in normalized:
        category = unicodedata.category(char)
        if category.startswith("P"):
            chars.append(" ")
        else:
            chars.append(char)
    return normalize_space("".join(chars))


def slugify_tag(value: str) -> str:
    value = normalize_space(value).lower()
    value = re.sub(r"[^a-z0-9\u3040-\u30ff\u3400-\u9fff]+", "-", value)
    return value.strip("-")
