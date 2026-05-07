from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from html import unescape
from typing import Any

import requests

from literature_bot.models import PaperCandidate, utc_now_iso
from literature_bot.normalize import normalize_doi, normalize_space

logger = logging.getLogger(__name__)


class PubMedCollector:
    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def __init__(
        self,
        *,
        search_query: str,
        email: str = "",
        api_key: str = "",
        session: requests.Session | None = None,
        retries: int = 3,
        timeout: int = 30,
    ) -> None:
        self.search_query = search_query
        self.email = email
        self.api_key = api_key
        self.session = session or requests.Session()
        self.retries = retries
        self.timeout = timeout

    def collect(
        self,
        *,
        lookback_days: int,
        max_results: int,
        since: date | None = None,
    ) -> list[PaperCandidate]:
        today = date.today()
        mindate = since or (today - timedelta(days=lookback_days))
        pmids = self._esearch(mindate=mindate, maxdate=today, max_results=max_results)
        if not pmids:
            return []
        return self._efetch(pmids)

    def _esearch(
        self,
        *,
        mindate: date,
        maxdate: date,
        max_results: int,
    ) -> list[str]:
        params = self._base_params()
        params.update(
            {
                "db": "pubmed",
                "term": self.search_query,
                "retmode": "json",
                "retmax": str(max_results),
                "sort": "pub date",
                "datetype": "pdat",
                "mindate": mindate.strftime("%Y/%m/%d"),
                "maxdate": maxdate.strftime("%Y/%m/%d"),
            }
        )
        response = self._request("GET", f"{self.BASE_URL}/esearch.fcgi", params=params)
        payload = response.json()
        return [str(pmid) for pmid in payload.get("esearchresult", {}).get("idlist", [])]

    def _efetch(self, pmids: list[str]) -> list[PaperCandidate]:
        params = self._base_params()
        params.update(
            {
                "db": "pubmed",
                "id": ",".join(pmids),
                "retmode": "xml",
            }
        )
        response = self._request("GET", f"{self.BASE_URL}/efetch.fcgi", params=params)
        root = ET.fromstring(response.text)
        papers: list[PaperCandidate] = []
        for article in root.findall(".//PubmedArticle"):
            paper = _parse_pubmed_article(article)
            if paper:
                papers.append(paper)
        return papers

    def _base_params(self) -> dict[str, str]:
        params = {"tool": "literature_bot"}
        if self.email:
            params["email"] = self.email
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    timeout=self.timeout,
                    headers={"User-Agent": "literature-bot/0.1"},
                )
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise requests.HTTPError(
                        f"Retryable PubMed error {response.status_code}",
                        response=response,
                    )
                response.raise_for_status()
                return response
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if attempt >= self.retries:
                    break
                wait = min(2**attempt, 10)
                logger.warning("PubMed request failed; retrying in %ss: %s", wait, exc)
                time.sleep(wait)
        raise RuntimeError(f"PubMed request failed after retries: {last_error}")


def _parse_pubmed_article(article: ET.Element) -> PaperCandidate | None:
    pmid = _text(article.find(".//MedlineCitation/PMID"))
    if not pmid:
        return None
    title = _itertext(article.find(".//ArticleTitle"))
    abstract = _abstract_text(article)
    journal = _itertext(article.find(".//Journal/Title"))
    published_date = _published_date(article)
    year = _year_from_date(published_date)
    doi = _doi(article)
    authors = _authors(article)
    return PaperCandidate(
        input_id=f"pubmed:{pmid}",
        source="pubmed",
        title=normalize_space(unescape(title)),
        authors=authors,
        abstract=normalize_space(unescape(abstract)),
        journal=normalize_space(unescape(journal)),
        year=year,
        published_date=published_date,
        doi=normalize_doi(doi),
        pmid=pmid,
        arxiv_id="",
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        retrieved_at=utc_now_iso(),
    )


def _abstract_text(article: ET.Element) -> str:
    parts: list[str] = []
    for element in article.findall(".//Abstract/AbstractText"):
        label = element.attrib.get("Label") or element.attrib.get("NlmCategory") or ""
        text = _itertext(element)
        if not text:
            continue
        if label:
            parts.append(f"{label}: {text}")
        else:
            parts.append(text)
    return " ".join(parts)


def _doi(article: ET.Element) -> str:
    for element in article.findall(".//ArticleIdList/ArticleId"):
        if element.attrib.get("IdType", "").lower() == "doi":
            return _text(element)
    for element in article.findall(".//ELocationID"):
        if element.attrib.get("EIdType", "").lower() == "doi":
            return _text(element)
    return ""


def _authors(article: ET.Element) -> list[str]:
    authors: list[str] = []
    for author in article.findall(".//AuthorList/Author"):
        collective = _text(author.find("CollectiveName"))
        if collective:
            authors.append(collective)
            continue
        last = _text(author.find("LastName"))
        fore = _text(author.find("ForeName")) or _text(author.find("Initials"))
        name = normalize_space(f"{fore} {last}")
        if name:
            authors.append(name)
    return authors


def _published_date(article: ET.Element) -> str:
    for path in (
        ".//Article/ArticleDate",
        ".//JournalIssue/PubDate",
        ".//PubmedData/History/PubMedPubDate[@PubStatus='pubmed']",
    ):
        element = article.find(path)
        if element is None:
            continue
        year = _text(element.find("Year"))
        if not year:
            continue
        month = _month_to_number(_text(element.find("Month")))
        day = _text(element.find("Day")) or "01"
        return f"{year}-{month}-{day.zfill(2)}"
    return ""


def _year_from_date(value: str) -> int | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).year
    except ValueError:
        try:
            return int(value[:4])
        except ValueError:
            return None


def _month_to_number(value: str) -> str:
    if not value:
        return "01"
    value = value.strip()
    if value.isdigit():
        return value.zfill(2)
    months = {
        "jan": "01",
        "feb": "02",
        "mar": "03",
        "apr": "04",
        "may": "05",
        "jun": "06",
        "jul": "07",
        "aug": "08",
        "sep": "09",
        "oct": "10",
        "nov": "11",
        "dec": "12",
    }
    return months.get(value[:3].lower(), "01")


def _itertext(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return normalize_space("".join(element.itertext()))


def _text(element: ET.Element | None) -> str:
    if element is None or element.text is None:
        return ""
    return normalize_space(element.text)
