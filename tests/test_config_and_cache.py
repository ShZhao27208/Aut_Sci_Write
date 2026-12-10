import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DOWNLOAD_DIR = ROOT / "skills" / "sci-download"


def load_download_config():
    spec = importlib.util.spec_from_file_location("aut_sci_download_config", DOWNLOAD_DIR / "config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfigurationAndCacheTests(unittest.TestCase):
    def test_process_environment_overrides_unified_env_file(self):
        module = load_download_config()
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("IEEE_API_KEY=file-value\n", encoding="utf-8")
            with mock.patch.object(module, "ENV_FILE", env_file), mock.patch.dict(
                os.environ, {"IEEE_API_KEY": "process-value"}, clear=False
            ):
                self.assertEqual("process-value", module.load_config()["ieee_api_key"])

    def test_pdf_cache_requires_signature_and_minimum_size(self):
        module = load_download_config()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            path.write_bytes(b"<html>" + b"x" * 12_000)
            self.assertFalse(module.is_valid_pdf_file(path))
            path.write_bytes(b"%PDF-" + b"x" * 12_000)
            self.assertTrue(module.is_valid_pdf_file(path))

    def test_wsl_environment_proxy_replaces_stale_loopback_proxy(self):
        module = load_download_config()
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            config_file.write_text('{"proxy": "http://127.0.0.1:7897"}', encoding="utf-8")
            with mock.patch.object(module, "CONFIG_FILE", config_file), mock.patch.dict(
                os.environ,
                {"HTTPS_PROXY": "http://192.168.208.1:7897"},
                clear=False,
            ):
                self.assertEqual(
                    "http://192.168.208.1:7897", module.load_config()["proxy"]
                )

    def test_request_errors_do_not_expose_query_credentials(self):
        module = load_download_config()
        error = "failed for https://api.example.test/item?api_key=secret&email=a@b.test"
        cleaned = module.scrub_error(error)
        self.assertEqual("failed for https://api.example.test/item", cleaned)
        self.assertNotIn("secret", cleaned)

    def test_node_initializer_creates_unified_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "AUT_SCI_WRITE_ENV_DIR": tmp}
            result = subprocess.run(
                ["node", str(ROOT / "init-env.js")],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            config = Path(tmp) / ".env"
            self.assertTrue(config.is_file())
            content = config.read_text(encoding="utf-8")
            self.assertIn("WOS_API_KEY=", content)
            self.assertIn("UNPAYWALL_EMAIL=", content)
            self.assertIn("ZOTERO_API_KEY=", content)


if __name__ == "__main__":
    unittest.main()
