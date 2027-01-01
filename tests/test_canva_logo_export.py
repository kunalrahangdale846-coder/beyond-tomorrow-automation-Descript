import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

import scripts.export_canva_brand_logo as exporter


class FakeResponse:
    def __init__(self, payload=None, *, content=b"", status_code=200):
        self._payload = payload or {}
        self.content = content
        self.status_code = status_code
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._payload

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, png_bytes, formats_payload=None):
        self.png_bytes = png_bytes
        self.formats_payload = formats_payload or {"formats": {"png": {"page_numbers": [1]}}}
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url.endswith("/export-formats"):
            return FakeResponse(self.formats_payload)
        if url.endswith("/api/export"):
            return FakeResponse({"job": {"id": "export-job-12345678", "status": "in_progress"}}, status_code=202)
        if "/api/export/" in url:
            return FakeResponse({"job": {"id": "export-job-12345678", "status": "success", "urls": ["https://export-download.canva.com/file.png"]}})
        raise AssertionError(f"Unexpected Worker call: {method} {url}")

    def get(self, url, **kwargs):
        self.calls.append(("DOWNLOAD", url, kwargs))
        return FakeResponse(content=self.png_bytes)


def sample_png():
    image = Image.new("RGB", (1280, 720), (8, 20, 40))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((77, 77, 215, 215), radius=10, fill="white")
    draw.ellipse((91, 91, 201, 201), fill=(25, 60, 130))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class CanvaLogoExportTests(unittest.TestCase):
    def test_exports_reference_design_sequentially_and_crops_logo(self):
        with tempfile.TemporaryDirectory() as directory:
            session = FakeSession(sample_png())
            report = exporter.export_canva_logo(
                worker_url="https://worker.example.workers.dev",
                worker_secret="test-shared-secret",
                output_dir=Path(directory),
                session=session,
                sleep=lambda _: None,
            )
            self.assertTrue(report["success"])
            self.assertEqual(report["design_id"], "DAHfCkimwZA")
            self.assertEqual(report["logo_dimensions"], [122, 122])
            self.assertTrue((Path(directory) / "canva_beyond_tomorrow_logo.png").is_file())
            self.assertTrue((Path(directory) / "canva_logo_export_report.json").is_file())
            worker_calls = [call for call in session.calls if call[0] != "DOWNLOAD"]
            self.assertEqual([call[0] for call in worker_calls], ["GET", "POST", "GET"])
            self.assertEqual(worker_calls[1][2]["json"]["format"]["export_quality"], "regular")
            self.assertEqual(worker_calls[1][2]["json"]["format"]["pages"], [1])
            self.assertNotIn("pages", worker_calls[1][2]["json"])

    def test_rejects_download_url_outside_canva_domain(self):
        with self.assertRaisesRegex(RuntimeError, "outside the trusted"):
            exporter._extract_download_url({"urls": ["https://example.com/file.png"]})

    def test_requires_png_format_on_first_page_before_export(self):
        with tempfile.TemporaryDirectory() as directory:
            session = FakeSession(
                sample_png(),
                formats_payload={"formats": {"png": {"page_numbers": [2]}}},
            )
            with self.assertRaisesRegex(RuntimeError, "first page"):
                exporter.export_canva_logo(
                    worker_url="https://worker.example.workers.dev",
                    worker_secret="test-shared-secret",
                    output_dir=Path(directory),
                    session=session,
                    sleep=lambda _: None,
                )
            self.assertEqual(
                [call[0] for call in session.calls if call[0] != "DOWNLOAD"],
                ["GET"],
            )

    def test_rejects_design_without_png_export_support(self):
        with tempfile.TemporaryDirectory() as directory:
            session = FakeSession(sample_png(), formats_payload={"formats": {"jpg": {}}})
            with self.assertRaisesRegex(RuntimeError, "does not report PNG"):
                exporter.export_canva_logo(
                    worker_url="https://worker.example.workers.dev",
                    worker_secret="test-shared-secret",
                    output_dir=Path(directory),
                    session=session,
                    sleep=lambda _: None,
                )
            self.assertEqual(
                [call[0] for call in session.calls if call[0] != "DOWNLOAD"],
                ["GET"],
            )

    def test_requires_https_worker_url(self):
        with self.assertRaisesRegex(RuntimeError, "HTTPS"):
            exporter.export_canva_logo(worker_url="http://worker.example", worker_secret="x")


if __name__ == "__main__":
    unittest.main()
