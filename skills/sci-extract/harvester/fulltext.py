"""Publisher-aware full-text retrieval with verified XML and PDF fallbacks."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse

from . import env, http, jats, oa_package
from .identify import normalize_doi
from .metadata import PaperMetadata

PMC_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
EUROPEPMC_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
ELSEVIER_ARTICLE_DOI = "https://api.elsevier.com/content/article/doi"
ELSEVIER_ARTICLE_PII = "https://api.elsevier.com/content/article/pii"
SPRINGER_OA_API = "https://api.springernature.com/openaccess/json"

MAX_XML_BYTES = 30 * 1024 * 1024
MIN_BODY_WORDS = 200


@dataclass(frozen=True)
class PdfCandidate:
    url: str
    source: str
    headers: dict[str, str] = field(default_factory=dict)
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class FullText:
    """Raw full text and audited fallbacks before document rendering."""

    source: str = ""
    format: str = ""
    xml: str = ""
    is_native_xml: bool = False
    pdf_url: str = ""
    pdf_candidates: list[PdfCandidate] = field(default_factory=list)
    pdf_retrieved: bool = False
    pdf_partial: bool = False
    attempts: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def found(self) -> bool:
        return bool(self.xml or self.pdf_retrieved)

    @property
    def xml_found(self) -> bool:
        return bool(self.xml)

    def note(self, source: str, outcome: str) -> None:
        self.attempts.append(f"{source}: {outcome}")

    def error(self, source: str, exc: Exception) -> None:
        if isinstance(exc, http.FetchError):
            self.errors[source] = http.scrub(exc.diagnostic())
        else:
            self.errors[source] = f"{type(exc).__name__}: {http.scrub(str(exc))}"
        self.note(source, "error")

    def add_pdf(
        self,
        url: str,
        source: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> None:
        if not url:
            return
        candidate = PdfCandidate(url, source, dict(headers or {}), dict(params or {}))
        if candidate not in self.pdf_candidates:
            self.pdf_candidates.append(candidate)
        if not self.pdf_url:
            self.pdf_url = url

    def mark_pdf_retrieved(
        self, candidate: PdfCandidate, *, partial: bool = False
    ) -> None:
        self.source = candidate.source
        self.format = "pdf-partial" if partial else "pdf-extracted"
        self.is_native_xml = False
        self.pdf_url = candidate.url
        self.pdf_retrieved = True
        self.pdf_partial = partial
        outcome = "partial PDF downloaded and converted to text" if partial else "PDF downloaded and converted to text"
        self.note(candidate.source, outcome)


def retrieve(meta: PaperMetadata, *, verbose: bool = False) -> FullText:
    """Run XML providers in fidelity order, then prepare all legal PDF routes."""
    result = FullText()
    providers: list[tuple[str, Callable[[PaperMetadata, FullText], None]]] = [
        ("pmc_bucket", _try_pmc_bucket),
        ("pmc", _try_pmc),
        ("europepmc", _try_europepmc),
        ("crossref_xml", _try_crossref_xml),
    ]
    if _is_elsevier(meta):
        providers.append(("elsevier", _try_elsevier))
    if _is_springer(meta):
        providers.append(("springer_oa", _try_springer_oa))

    for name, provider in providers:
        if result.xml_found:
            break
        try:
            provider(meta, result)
        except Exception as exc:  # noqa: BLE001 - provider payloads vary
            result.error(name, exc)
        if verbose:
            detail = result.attempts[-1] if result.attempts else "skipped"
            print(f"  [fulltext/{name}] {detail}", flush=True)

    _add_general_pdf_candidates(meta, result)
    return result


def _accept_xml(
    meta: PaperMetadata,
    result: FullText,
    *,
    source: str,
    schema: str,
    xml: str,
) -> bool:
    encoded = xml.encode("utf-8", errors="replace")
    if not encoded or len(encoded) > MAX_XML_BYTES:
        result.note(source, "empty or oversized XML")
        return False
    observed_doi = _xml_doi(xml)
    if observed_doi and meta.doi and observed_doi.lower() != meta.doi.lower():
        raise http.FetchError(
            f"XML DOI {observed_doi} does not match requested DOI {meta.doi}",
            category="identity_mismatch",
        )
    document = jats.parse(xml, schema)
    if document.parse_errors and not document.sections:
        raise http.FetchError(
            "; ".join(document.parse_errors), category="xml_parse_failed"
        )
    words = document.body_word_count()
    if words < MIN_BODY_WORDS:
        result.note(source, f"response has only {words} body words")
        return False
    result.source = source
    result.format = schema
    result.xml = xml
    result.is_native_xml = True
    result.note(source, f"verified XML, {words} body words")
    return True


def _try_pmc_bucket(meta: PaperMetadata, result: FullText) -> None:
    if not meta.pmcid:
        result.note("pmc_bucket", "no PMCID")
        return
    package = oa_package.fetch(meta.pmcid)
    if not package.xml_url:
        result.note("pmc_bucket", "no OA package XML")
        return
    xml = http.get_text(
        package.xml_url,
        content_types=("xml", "text/plain"),
        strict=True,
        allow_404=False,
    )
    if xml:
        _accept_xml(meta, result, source="pmc_bucket", schema="jats", xml=xml)
    if package.pdf_url:
        result.add_pdf(package.pdf_url, "pmc_bucket_pdf")


def _try_pmc(meta: PaperMetadata, result: FullText) -> None:
    if not meta.pmcid:
        result.note("pmc", "no PMCID")
        return
    params = {
        "db": "pmc",
        "id": meta.pmcid.removeprefix("PMC"),
        "retmode": "xml",
        "tool": "sci-extract",
    }
    if env.has("NCBI_API_KEY"):
        params["api_key"] = env.key("NCBI_API_KEY")
    if env.has("NCBI_EMAIL"):
        params["email"] = env.key("NCBI_EMAIL")
    xml = http.get_text(PMC_EFETCH, params=params, allow_404=False)
    if not xml or "does not allow downloading of the full text" in xml:
        result.note("pmc", "full text withheld")
        return
    _accept_xml(meta, result, source="pmc", schema="jats", xml=xml)


def _try_europepmc(meta: PaperMetadata, result: FullText) -> None:
    pmcid = meta.pmcid or _europepmc_lookup(meta)
    if not pmcid:
        result.note("europepmc", "no eligible PMCID")
        return
    xml = http.get_text(
        f"{EUROPEPMC_BASE}/{pmcid}/fullTextXML",
        content_types=("xml",),
        strict=True,
        allow_404=False,
    )
    if not xml:
        result.note("europepmc", "no full text")
        return
    if _accept_xml(meta, result, source="europepmc", schema="jats", xml=xml):
        meta.pmcid = meta.pmcid or pmcid


def _europepmc_lookup(meta: PaperMetadata) -> str:
    if not meta.doi:
        return ""
    payload = http.get_json(
        f"{EUROPEPMC_BASE}/search",
        params={
            "query": f"DOI:{meta.doi}",
            "format": "json",
            "resultType": "core",
            "pageSize": "1",
        },
        required_keys=("resultList",),
        strict=True,
        allow_404=False,
    )
    records = ((payload or {}).get("resultList") or {}).get("result") or []
    for record in records:
        if normalize_doi(record.get("doi") or "").lower() != meta.doi.lower():
            continue
        if record.get("isOpenAccess") == "Y" or record.get("inEPMC") == "Y":
            return str(record.get("pmcid") or "")
    return ""


def _try_crossref_xml(meta: PaperMetadata, result: FullText) -> None:
    links = [
        link
        for link in meta.fulltext_links
        if "xml" in (link.get("content_type") or "").lower()
    ]
    if not links:
        result.note("crossref_xml", "no public XML links")
        return
    for link in links:
        try:
            xml = http.get_text(
                link["url"],
                content_types=("xml",),
                strict=True,
                allow_404=False,
            )
            if xml and _accept_xml(
                meta, result, source="crossref_xml", schema="jats", xml=xml
            ):
                return
        except http.FetchError as exc:
            result.errors[f"crossref_xml:{link['url']}"] = exc.diagnostic()
    result.note("crossref_xml", "no usable XML response")


def _elsevier_headers(accept: str) -> dict[str, str]:
    api_key = env.key("ELSEVIER_API_KEY")
    if not api_key:
        raise http.FetchError(
            "ELSEVIER_API_KEY is not configured", category="not_configured"
        )
    headers = {"X-ELS-APIKey": api_key, "Accept": accept}
    if env.has("ELSEVIER_INSTTOKEN"):
        headers["X-ELS-Insttoken"] = env.key("ELSEVIER_INSTTOKEN")
    return headers


def _try_elsevier(meta: PaperMetadata, result: FullText) -> None:
    headers = _elsevier_headers("text/xml")
    doi_url = f"{ELSEVIER_ARTICLE_DOI}/{quote(meta.doi, safe='')}"
    candidates = [("elsevier_doi", doi_url)]
    candidates.extend(
        ("elsevier_pii", f"{ELSEVIER_ARTICLE_PII}/{quote(pii, safe='')}")
        for pii in _elsevier_pii_candidates(meta)
    )
    for source, url in candidates:
        try:
            xml = http.get_text(
                url,
                headers=headers,
                content_types=("xml",),
                strict=True,
                allow_404=False,
            )
            if xml and _accept_xml(
                meta, result, source=source, schema="elsevier-xml", xml=xml
            ):
                return
        except http.FetchError as exc:
            result.errors[source] = exc.diagnostic()
            result.note(source, exc.category)
    result.add_pdf(
        doi_url,
        "elsevier_pdf",
        headers=_elsevier_headers("application/pdf"),
    )


def _try_springer_oa(meta: PaperMetadata, result: FullText) -> None:
    api_key = env.springer_key()
    if not api_key:
        result.note("springer_oa", "not configured")
        return
    payload = http.get_json(
        SPRINGER_OA_API,
        params={"q": f"doi:{meta.doi}", "api_key": api_key, "p": "1"},
        required_keys=("records",),
        strict=True,
        allow_404=False,
    )
    records = (payload or {}).get("records") or []
    record = next(
        (
            item
            for item in records
            if normalize_doi(item.get("doi") or "").lower() == meta.doi.lower()
        ),
        None,
    )
    if not record:
        result.note("springer_oa", "DOI not in OA response")
        return
    for entry in record.get("url") or []:
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        url = str(entry["value"])
        kind = str(entry.get("format") or "").lower()
        if "xml" in kind:
            xml = http.get_text(
                url,
                content_types=("xml",),
                strict=True,
                allow_404=False,
            )
            if xml and _accept_xml(
                meta, result, source="springer_oa", schema="jats", xml=xml
            ):
                return
        if "pdf" in kind or url.lower().endswith(".pdf"):
            result.add_pdf(url, "springer_oa_pdf")
    if not any(candidate.source == "springer_oa_pdf" for candidate in result.pdf_candidates):
        result.add_pdf(
            f"https://link.springer.com/content/pdf/{quote(meta.doi, safe='')}.pdf",
            "springer_pdf",
        )
    result.note("springer_oa", "no native XML; PDF fallback prepared")


def _add_general_pdf_candidates(meta: PaperMetadata, result: FullText) -> None:
    for link in meta.fulltext_links:
        url = link.get("url") or ""
        content_type = (link.get("content_type") or "").lower()
        if "pdf" in content_type or url.lower().split("?", 1)[0].endswith(".pdf"):
            result.add_pdf(url, f"{link.get('source') or 'metadata'}_pdf")
    if meta.oa_pdf_url:
        result.add_pdf(meta.oa_pdf_url, "open_access_pdf")
    if meta.pmcid:
        package = oa_package.fetch(meta.pmcid)
        if package.pdf_url:
            result.add_pdf(package.pdf_url, "pmc_bucket_pdf")
        result.add_pdf(
            f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={meta.pmcid}&blobtype=pdf",
            "europepmc_pdf",
        )
    if meta.arxiv_id:
        result.add_pdf(f"https://arxiv.org/pdf/{meta.arxiv_id}", "arxiv_pdf")


def resolve_pdf_candidates(fulltext: FullText) -> list[PdfCandidate]:
    return list(fulltext.pdf_candidates)


def resolve_pdf_urls(meta: PaperMetadata) -> list[str]:
    """Compatibility wrapper retained for callers outside the harvester."""
    result = FullText()
    _add_general_pdf_candidates(meta, result)
    return [candidate.url for candidate in result.pdf_candidates]


def _xml_doi(xml: str) -> str:
    try:
        root = ET.fromstring(_strip_doctype(xml))
    except ET.ParseError:
        return ""
    for node in root.iter():
        local = node.tag.rsplit("}", 1)[-1].lower() if isinstance(node.tag, str) else ""
        kind = (node.get("pub-id-type") or node.get("id-type") or "").lower()
        if local in {"doi", "prism:doi"} or (local == "article-id" and kind == "doi"):
            value = normalize_doi("".join(node.itertext()))
            if value:
                return value
    return ""


def _strip_doctype(xml: str) -> str:
    return re.sub(
        r"<!DOCTYPE[^>[]*(\[[^]]*])?[^>]*>", "", xml, count=1, flags=re.DOTALL
    ).lstrip("\ufeff \n\r\t")


def _elsevier_pii_candidates(meta: PaperMetadata) -> list[str]:
    values = [meta.pii]
    values.extend(_pii_from_url(url) for url in meta.urls.values())
    values.extend(_pii_from_url(link.get("url") or "") for link in meta.fulltext_links)
    seen: set[str] = set()
    return [value for value in values if value and not (value in seen or seen.add(value))]


def _pii_from_url(url: str) -> str:
    path = urlparse(url).path
    match = re.search(r"/pii/([^/?#]+)", path, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _is_elsevier(meta: PaperMetadata) -> bool:
    return meta.doi.lower().startswith("10.1016/") or "elsevier" in (
        meta.publisher or ""
    ).lower()


def _is_springer(meta: PaperMetadata) -> bool:
    publisher = (meta.publisher or "").lower()
    return meta.doi.lower().startswith(("10.1007/", "10.1038/")) or any(
        name in publisher for name in ("springer", "nature", "biomed central")
    )
