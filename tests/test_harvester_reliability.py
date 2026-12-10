import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "sci-extract"
if str(SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_DIR))

from harvester import fulltext, http, identify, jats, metadata, pdf_text, render  # noqa: E402


def article_xml(doi: str, *, schema: str = "elsevier-xml") -> str:
    paragraphs = "".join(
        f"<ce:para>Persistent luminescence mechanism result {index} "
        + "trap emission excitation material " * 30
        + "</ce:para>"
        for index in range(8)
    )
    if schema == "elsevier-xml":
        return f"""<?xml version="1.0"?>
        <full-text-retrieval-response
          xmlns:ce="http://www.elsevier.com/xml/common/dtd"
          xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/">
          <coredata><prism:doi>{doi}</prism:doi></coredata>
          <ce:sections><ce:section><ce:section-title>Results</ce:section-title>
          {paragraphs}</ce:section></ce:sections>
        </full-text-retrieval-response>"""
    jats_paragraphs = "".join(
        f"<p>Persistent luminescence mechanism result {index} "
        + "trap emission excitation material " * 30
        + "</p>"
        for index in range(8)
    )
    return f"""<article><front><article-meta>
      <article-id pub-id-type="doi">{doi}</article-id>
      </article-meta></front><body><sec><title>Results</title>{jats_paragraphs}</sec></body>
      </article>"""


class FakeResponse:
    def __init__(self, status, *, body=b"", headers=None, url="https://example.test"):
        self.status_code = status
        self.content = body
        self.headers = headers or {}
        self.url = url
        self.ok = 200 <= status < 300
        self.encoding = "utf-8"
        self.text = body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.content)


class HarvesterReliabilityTests(unittest.TestCase):
    def test_http_classifies_access_and_schema_failures(self):
        for status, category in ((401, "auth_failed"), (403, "no_access")):
            with self.subTest(status=status), mock.patch.object(
                http._SHARED, "get", return_value=FakeResponse(status)
            ):
                with self.assertRaises(http.FetchError) as raised:
                    http.request("https://example.test", allow_404=False)
                self.assertEqual(category, raised.exception.category)

        response = FakeResponse(
            200,
            body=b"<html>blocked</html>",
            headers={"Content-Type": "text/html"},
        )
        with mock.patch.object(http._SHARED, "get", return_value=response), self.assertRaises(
            http.FetchError
        ) as raised:
            http.get_json("https://example.test", strict=True)
        self.assertEqual("invalid_content_type", raised.exception.category)

    def test_elsevier_metadata_uses_abstract_api_and_meta_abs(self):
        payload = {
            "abstracts-retrieval-response": {
                "coredata": {
                    "prism:doi": "10.1016/test",
                    "dc:title": "Persistent luminescence test",
                    "pii": "S1234567890000012",
                }
            }
        }
        meta = metadata.PaperMetadata(doi="10.1016/test")
        with mock.patch.object(metadata.env, "key", return_value="key"), mock.patch.object(
            metadata.http, "get_json", return_value=payload
        ) as request:
            metadata.fetch_elsevier(meta.doi, meta)
        self.assertIn("/content/abstract/doi/", request.call_args.args[0])
        self.assertEqual({"view": "META_ABS"}, request.call_args.kwargs["params"])
        self.assertEqual("S1234567890000012", meta.pii)

    def test_elsevier_transient_doi_failure_uses_pii_xml(self):
        meta = metadata.PaperMetadata(
            doi="10.1016/test",
            publisher="Elsevier",
            pii="S1234567890000012",
        )
        calls = []

        def fake_get_text(url, **kwargs):
            calls.append((url, kwargs))
            if "/doi/" in url:
                raise http.FetchError("temporary", category="transient_http", status=503)
            return article_xml(meta.doi)

        with mock.patch.object(fulltext.env, "key", return_value="key"), mock.patch.object(
            fulltext.env, "has", return_value=False
        ), mock.patch.object(fulltext.http, "get_text", side_effect=fake_get_text):
            result = fulltext.FullText()
            fulltext._try_elsevier(meta, result)

        self.assertEqual("elsevier_pii", result.source)
        self.assertNotIn("params", calls[0][1])
        self.assertIn("/content/article/pii/", calls[1][0])

    def test_elsevier_xml_failure_prepares_official_pdf(self):
        meta = metadata.PaperMetadata(doi="10.1016/test", publisher="Elsevier")
        with mock.patch.object(fulltext.env, "key", return_value="key"), mock.patch.object(
            fulltext.env, "has", return_value=False
        ), mock.patch.object(
            fulltext.http,
            "get_text",
            side_effect=http.FetchError("unavailable", category="no_access", status=403),
        ):
            result = fulltext.FullText()
            fulltext._try_elsevier(meta, result)
        self.assertEqual("elsevier_pdf", result.pdf_candidates[0].source)
        self.assertEqual("application/pdf", result.pdf_candidates[0].headers["Accept"])
        self.assertEqual({}, result.pdf_candidates[0].params)

    def test_springer_oa_json_extracts_pdf_instead_of_guessing_xml(self):
        doi = "10.1038/test"
        payload = {
            "records": [
                {
                    "doi": doi,
                    "url": [
                        {"format": "html", "value": "https://example.test/article"},
                        {"format": "pdf", "value": "https://example.test/paper.pdf"},
                    ],
                }
            ]
        }
        meta = metadata.PaperMetadata(doi=doi, publisher="Springer Nature")
        with mock.patch.object(fulltext.env, "springer_key", return_value="key"), mock.patch.object(
            fulltext.http, "get_json", return_value=payload
        ):
            result = fulltext.FullText()
            fulltext._try_springer_oa(meta, result)
        self.assertFalse(result.xml_found)
        self.assertEqual("https://example.test/paper.pdf", result.pdf_candidates[0].url)

    def test_pmc_bucket_xml_is_used_before_efetch(self):
        doi = "10.1000/pmc"
        meta = metadata.PaperMetadata(doi=doi, pmcid="PMC123456")
        package = mock.Mock(xml_url="https://bucket.test/article.xml", pdf_url="")
        with mock.patch.object(fulltext.oa_package, "fetch", return_value=package), mock.patch.object(
            fulltext.http, "get_text", return_value=article_xml(doi, schema="jats")
        ):
            result = fulltext.FullText()
            fulltext._try_pmc_bucket(meta, result)
        self.assertEqual("pmc_bucket", result.source)
        self.assertTrue(result.xml_found)

    def test_xml_identity_mismatch_is_rejected(self):
        meta = metadata.PaperMetadata(doi="10.1016/expected")
        result = fulltext.FullText()
        with self.assertRaises(http.FetchError) as raised:
            fulltext._accept_xml(
                meta,
                result,
                source="elsevier_doi",
                schema="elsevier-xml",
                xml=article_xml("10.1016/other"),
            )
        self.assertEqual("identity_mismatch", raised.exception.category)

    def test_legacy_sici_doi_keeps_semicolon_and_angle_brackets(self):
        doi = "10.1002/(SICI)1099-0844(199912)17:4<290::AID-CBF849>3.0.CO;2-P"
        self.assertEqual(doi, identify.normalize_doi(f"https://doi.org/{doi}"))

    def test_render_includes_full_error_messages_and_limited_status(self):
        meta = metadata.PaperMetadata(doi="10.1000/test", title="Test")
        captured = fulltext.FullText(errors={"elsevier": "no_access: HTTP 403"})
        with tempfile.TemporaryDirectory() as tmp:
            raw_path = render.write_raw(Path(tmp) / "raw.md", meta, None, captured, None)
            metadata_path = render.write_metadata(
                Path(tmp) / "metadata.json", meta, None, captured, None
            )
            raw = raw_path.read_text(encoding="utf-8")
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        self.assertIn("elsevier: no_access: HTTP 403", raw)
        self.assertEqual("limited", payload["harvest"]["status"])

    def test_render_removes_stale_standard_xml_and_pdf(self):
        meta = metadata.PaperMetadata(doi="10.1000/test", title="Test")
        captured = fulltext.FullText()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / render.XML_NAME).write_text("old XML", encoding="utf-8")
            (directory / render.PDF_NAME).write_bytes(b"old PDF")
            result = render.render_all(directory, meta, None, captured, None)
            self.assertIsNone(result.xml)
            self.assertFalse((directory / render.XML_NAME).exists())
            self.assertFalse((directory / render.PDF_NAME).exists())

    def test_pdf_document_is_degraded_not_complete(self):
        document = jats.Document(
            schema="pdf-extracted",
            sections=[jats.Section(title="Body", paragraphs=["word " * 250])],
        )
        captured = fulltext.FullText(source="elsevier_pdf", format="pdf-extracted")
        captured.pdf_retrieved = True
        self.assertEqual("degraded", render.harvest_status(document, captured, None))

    def test_partial_pdf_is_never_reported_as_full_text(self):
        document = jats.Document(
            schema="pdf-partial",
            sections=[jats.Section(title="Body", paragraphs=["word " * 250])],
            parse_errors=["PDF is incomplete: downloaded 1 of approximately 19 journal pages"],
        )
        captured = fulltext.FullText(
            source="elsevier_pdf", format="pdf-partial", pdf_partial=True
        )
        captured.pdf_retrieved = True
        self.assertEqual(render.PARTIAL_PDF, render.extraction_status(document, None))
        self.assertEqual("limited", render.harvest_status(document, captured, None))

    def test_expected_page_count_handles_numeric_ranges(self):
        self.assertEqual(4, pdf_text.expected_pages("56-59"))
        self.assertEqual(19, pdf_text.expected_pages("135–153"))
        self.assertIsNone(pdf_text.expected_pages("e12345"))

    def test_review_self_description_in_abstract_selects_review_template(self):
        meta = metadata.PaperMetadata(
            title="Controlling persistent luminescence",
            abstract="This Review provides an overview of trap manipulation.",
        )
        self.assertEqual("review", render.classify_paper_type(meta, None))

    def test_pdf_text_extraction_builds_document(self):
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
        except ImportError:
            self.skipTest("PyMuPDF is not installed")
        doi = "10.1000/pdf-test"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            pdf = fitz.open()
            page = pdf.new_page()
            content = (
                f"DOI: {doi}\n\nIntroduction\n"
                + "Persistent luminescence trap emission material result. " * 80
            )
            page.insert_textbox(fitz.Rect(50, 50, 550, 790), content, fontsize=8)
            pdf.save(path)
            pdf.close()
            document = pdf_text.parse(path, expected_doi=doi)
        self.assertEqual("pdf-extracted", document.schema)
        self.assertTrue(document.has_body(), document.parse_errors)


if __name__ == "__main__":
    unittest.main()
