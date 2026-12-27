import hashlib
import importlib.util
import io
import os
import tempfile
import threading
import unittest
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location(
    "container_sources", Path(__file__).with_name("collect-container-sources.py")
)
sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sources)


class ContainerSourceTests(unittest.TestCase):
    def test_recipe_keeps_distinct_package_licenses_across_layers(self):
        origins = {}
        base = dict(o="musl", c="a" * 40, P="musl", V="1-r0", L="MIT")
        tools = dict(base, P="musl-utils", L="MIT AND BSD-2-Clause")
        for package in (
            tools,
            base,
            tools,
            dict(base, V="1-r1"),
            dict(base, c="b" * 40),
        ):
            sources.record_package(origins, package)
        self.assertEqual(
            sources.package_index(origins[("musl", "a" * 40)]),
            [
                dict(name="musl", version="1-r0", license="MIT"),
                dict(name="musl", version="1-r1", license="MIT"),
                dict(name="musl-utils", version="1-r0", license="MIT AND BSD-2-Clause"),
            ],
        )
        self.assertEqual(
            sources.package_index(origins[("musl", "b" * 40)]),
            [dict(name="musl", version="1-r0", license="MIT")],
        )
        with self.assertRaisesRegex(ValueError, "Conflicting Alpine package license"):
            sources.record_package(origins, dict(base, L="GPL-3.0-only"))

    @patch("time.sleep")
    def test_source_overload_is_bounded_and_never_bypasses_validation(self, sleep):
        url = "https://example.org/source.tar"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "source.tar"
            for code, attempts in ((503, 3), (404, 1)):
                sleep.reset_mock()
                with patch(
                    "urllib.request.urlopen",
                    side_effect=HTTPError(url, code, "error", {}, None),
                ) as request:
                    with self.assertRaises(HTTPError):
                        sources.download(url, target)
                    self.assertEqual(request.call_count, attempts)
                    self.assertEqual(sleep.call_count, attempts - 1)
                    self.assertFalse(target.exists())
            response = io.BytesIO(b"source")
            response.headers = {"Content-Length": "6"}
            with patch(
                "urllib.request.urlopen",
                side_effect=[
                    HTTPError(url, 503, "busy", {}, None),
                    HTTPError(url, 503, "busy", {}, None),
                    response,
                ],
            ):
                receipt = sources.download(url, target)
                self.assertEqual(
                    receipt["sha256"], hashlib.sha256(b"source").hexdigest()
                )
            response = io.BytesIO(b"source")
            response.headers = {"Content-Length": "7"}
            with patch(
                "urllib.request.urlopen",
                side_effect=[HTTPError(url, 503, "busy", {}, None), response],
            ):
                with self.assertRaisesRegex(ValueError, "Incomplete source download"):
                    sources.download(url, target)

    @patch.dict(os.environ, {"SHOPMATE_PATCH_TOKEN": "test-only"})
    def test_collects_pull_request_patch_through_the_github_api(self):
        original = "https://patch-diff.githubusercontent.com/raw/google/libultrahdr/pull/383.patch"
        payload = b"From test Mon Sep 17 00:00:00 2001\n"
        api = "https://api.github.com/repos/google/libultrahdr/pulls/383"
        with tempfile.TemporaryDirectory() as directory:
            for media_type in ("application/json", "application/vnd.github.v3.patch"):
                with self.subTest(media_type=media_type):
                    response = io.BytesIO(payload)
                    response.headers = Message()
                    response.headers["Content-Type"] = media_type
                    target = Path(directory) / "383.patch"
                    with patch.object(
                        sources.urllib.request, "urlopen", return_value=response
                    ) as urlopen:
                        if media_type == "application/json":
                            with self.assertRaises(ValueError):
                                sources.download(original, target)
                            self.assertFalse(target.exists())
                        else:
                            receipt = sources.download(original, target)
                            self.assertEqual(target.read_bytes(), payload)
                            self.assertEqual(receipt["url"], original)
                            self.assertEqual(receipt["resolvedUrl"], api)
                        request = urlopen.call_args.args[0]
                        self.assertEqual(request.full_url, api)
                        self.assertEqual(
                            request.get_header("Authorization"), "Bearer test-only"
                        )
                        self.assertNotIn("Authorization", request.headers)
                        self.assertEqual(
                            request.get_header("Accept"),
                            "application/vnd.github.v3.patch",
                        )

    @patch.dict(os.environ, {"SHOPMATE_PATCH_TOKEN": "test-only"})
    def test_authenticates_only_the_pinned_tree_request_without_redirects(self):
        with tempfile.TemporaryDirectory() as directory:
            for url, expected in (
                (sources.TREE_URL, "Bearer test-only"),
                (sources.TREE_URL + "&other=1", None),
            ):
                response = io.BytesIO(b"{}")
                response.headers = Message()
                with patch("urllib.request.urlopen", return_value=response) as request:
                    sources.download(url, Path(directory) / "tree")
                sent = request.call_args.args[0]
                self.assertEqual(sent.get_header("Authorization"), expected)
                self.assertNotIn("Authorization", sent.headers)

    @patch.dict(os.environ, {"SHOPMATE_PATCH_TOKEN": "test-only"})
    def test_pinned_licenses_and_sharp_inputs_use_raw_contents(self):
        sharp = "https://raw.githubusercontent.com/lovell/sharp-libvips/v1.2.3/build/posix.sh"
        with tempfile.TemporaryDirectory() as directory:
            for url in [
                *sources.NOTICE_URLS,
                sharp,
                sharp + "?other=1",
                sharp.replace("v1.2.3", "main"),
            ]:
                response = io.BytesIO(b"raw file")
                response.headers = Message()
                with patch("urllib.request.urlopen", return_value=response) as request:
                    path = Path(directory) / "source"
                    receipt = sources.download(url, path)
                sent = request.call_args.args[0]
                self.assertEqual(receipt["url"], url)
                self.assertEqual(path.read_bytes(), b"raw file")
                self.assertNotIn("Authorization", sent.headers)
                if url in sources.NOTICE_URLS or url == sharp:
                    owner, repo, ref, filename = url.split("/", 6)[3:]
                    expected = f"https://api.github.com/repos/{owner}/{repo}/contents/{filename}?ref={ref}"
                    self.assertEqual(sent.full_url, expected)
                    self.assertEqual(receipt["resolvedUrl"], expected)
                    self.assertEqual(
                        sent.get_header("Accept"), "application/vnd.github.raw+json"
                    )
                    self.assertEqual(
                        sent.get_header("Authorization"), "Bearer test-only"
                    )
                else:
                    self.assertEqual(sent.full_url, url)
                    self.assertIsNone(sent.get_header("Authorization"))

    @patch.dict(os.environ, {"SHOPMATE_PATCH_TOKEN": "test-only"})
    def test_normal_download_has_no_github_authorization(self):
        response = io.BytesIO(b"public")
        response.headers = Message()
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                sources.urllib.request, "urlopen", return_value=response
            ) as urlopen:
                sources.download("https://example.org/source", Path(directory) / "src")
            self.assertFalse(urlopen.call_args.args[0].has_header("Authorization"))

    def test_reads_installed_package_identity_without_file_metadata(self):
        packages = sources.apk_packages(
            "P:busybox\nV:1.37.0-r31\nL:GPL-2.0-only\no:busybox\nc:abc123\n"
            "F:bin\nR:sh\n\nP:nginx\nV:1.30.6-r1\nL:BSD\no:nginx\n"
        )
        self.assertEqual(len(packages), 2)
        self.assertEqual(packages[0]["c"], "abc123")
        self.assertNotIn("F", packages[0])
        self.assertNotIn("c", packages[1])

    def test_downloads_real_http_bytes_and_rejects_unavailable_sources(self):
        payload = b"source-and-license\n" * 100000

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/source.tar":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                target = Path(directory) / "component/source.tar"
                base = f"http://127.0.0.1:{server.server_port}"
                receipt = sources.download(base + "/source.tar", target)
                self.assertEqual(target.read_bytes(), payload)
                self.assertEqual(receipt["sha256"], hashlib.sha256(payload).hexdigest())
                with self.assertRaises(HTTPError) as failure:
                    sources.download(base + "/missing", Path(directory) / "missing")
                failure.exception.close()
                self.assertFalse((Path(directory) / "missing").exists())
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

    def test_source_response_length_must_match(self):
        response = io.BytesIO(b"truncated")
        response.headers = Message()
        response.headers["Content-Length"] = "100"
        with tempfile.TemporaryDirectory() as directory:
            with patch("urllib.request.urlopen", return_value=response):
                with self.assertRaises(ValueError):
                    sources.download(
                        "https://example.test/source.tar", Path(directory) / "source"
                    )

    def test_official_source_checksum_must_be_unique_and_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory) / "SHASUMS256.txt"
            filename = "node-v24.22.3.tar.xz"
            digest = "a" * 64
            valid = f"{digest}  {filename}\n"
            ledger.write_text(valid)
            sources.verify_release_checksum(ledger, filename, digest)
            for invalid in (
                valid + valid,
                "b" * 64 + "  " + filename,
                valid.replace(filename, "other.tar.xz"),
            ):
                ledger.write_text(invalid)
                with self.assertRaises(ValueError):
                    sources.verify_release_checksum(ledger, filename, digest)


if __name__ == "__main__":
    unittest.main()
