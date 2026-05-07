from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


@dataclass(slots=True)
class PubMedConfig:
    search_query: str
    lookback_days: int = 30


@dataclass(slots=True)
class ZoteroConfig:
    library_type: str
    library_id: str
    collection_key: str


@dataclass(slots=True)
class AnnotationConfig:
    minimum_relevance_score: int = 3
    max_results: int = 25
    codex_backend: str = "mock"
    codex_model: str = "gpt-5.3-codex"


@dataclass(slots=True)
class EnvironmentConfig:
    zotero_api_key: str = ""
    ncbi_email: str = ""
    ncbi_api_key: str = ""
    openai_api_key: str = ""
    codex_backend: str = ""
    codex_model: str = ""
    codex_bin: str = ""


@dataclass(slots=True)
class AppConfig:
    pubmed: PubMedConfig
    zotero: ZoteroConfig
    annotation: AnnotationConfig
    environment: EnvironmentConfig
    dry_run: bool = True
    data_dir: Path = Path("data")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "state.sqlite"


def load_config(
    config_path: str | Path,
    *,
    dry_run_override: bool | None = None,
    max_results_override: int | None = None,
) -> AppConfig:
    load_dotenv()
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    pubmed_raw = raw.get("pubmed") or {}
    zotero_raw = raw.get("zotero") or {}
    annotation_raw = raw.get("annotation") or {}

    pubmed = PubMedConfig(
        search_query=_require_str(pubmed_raw, "search_query", "pubmed.search_query"),
        lookback_days=int(pubmed_raw.get("lookback_days", 30)),
    )
    zotero = ZoteroConfig(
        library_type=_require_str(zotero_raw, "library_type", "zotero.library_type"),
        library_id=str(_require_str(zotero_raw, "library_id", "zotero.library_id")),
        collection_key=_require_str(zotero_raw, "collection_key", "zotero.collection_key"),
    )
    environment = EnvironmentConfig(
        zotero_api_key=os.getenv("ZOTERO_API_KEY", ""),
        ncbi_email=os.getenv("NCBI_EMAIL", ""),
        ncbi_api_key=os.getenv("NCBI_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        codex_backend=os.getenv("CODEX_BACKEND", ""),
        codex_model=os.getenv("CODEX_MODEL", ""),
        codex_bin=os.getenv("CODEX_BIN", ""),
    )
    annotation = AnnotationConfig(
        minimum_relevance_score=int(annotation_raw.get("minimum_relevance_score", 3)),
        max_results=int(annotation_raw.get("max_results", 25)),
        codex_backend=environment.codex_backend
        or str(annotation_raw.get("codex_backend", "mock")),
        codex_model=environment.codex_model
        or str(annotation_raw.get("codex_model", "gpt-5.3-codex")),
    )
    if max_results_override is not None:
        annotation.max_results = max_results_override

    dry_run = bool(raw.get("dry_run", True))
    if dry_run_override is not None:
        dry_run = dry_run_override

    data_dir = Path(raw.get("data_dir", "data"))
    return AppConfig(
        pubmed=pubmed,
        zotero=zotero,
        annotation=annotation,
        environment=environment,
        dry_run=dry_run,
        data_dir=data_dir,
    )


def ensure_data_dirs(data_dir: Path) -> None:
    for name in ("candidates", "annotations", "reports"):
        (data_dir / name).mkdir(parents=True, exist_ok=True)


def _require_str(raw: dict[str, Any], key: str, label: str) -> str:
    value = raw.get(key)
    if value is None or str(value).strip() == "":
        raise ValueError(f"Missing required config value: {label}")
    return str(value)
