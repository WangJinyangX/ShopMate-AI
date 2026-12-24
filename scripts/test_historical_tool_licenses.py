import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import historical_tool_licenses as licenses


class HistoricalToolsTests(unittest.TestCase):
    def test_exact_known_metadata_and_notice_only(self):
        body = b"verified upstream notice"
        package = json.dumps({"name": "example", "version": "1.2.3"}).encode()
        known = {
            "example": (
                "1.2.3",
                hashlib.sha256(package).hexdigest(),
                (
                    (
                        "upstream-NOTICE",
                        "https://example.test/NOTICE",
                        hashlib.sha256(body).hexdigest(),
                    ),
                ),
                "Original attribution",
            )
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(
            licenses, "KNOWN", known
        ):
            root = Path(directory)
            archive = root / "history.tar.gz"

            def fixture(data):
                with tarfile.open(archive, "w:gz") as tar:
                    member = tarfile.TarInfo("layer/tool/package.json")
                    member.size = len(data)
                    tar.addfile(member, io.BytesIO(data))

            def download(url, target):
                self.assertEqual(url, "https://example.test/NOTICE")
                target.write_bytes(body)

            fixture(package)
            actual = licenses.supplement(archive, root / "good", download)
            self.assertEqual(
                actual[0]["files"][0]["sha256"], hashlib.sha256(body).hexdigest()
            )
            fixture(b'{"name":"example"}')
            with self.assertRaises(ValueError):
                licenses.supplement(archive, root / "missing-version", download)
            fixture(json.dumps({"name": "example", "version": "1.2.4"}).encode())
            with self.assertRaises(ValueError):
                licenses.supplement(archive, root / "wrong-version", download)
            fixture(package + b" ")
            with self.assertRaises(ValueError):
                licenses.supplement(archive, root / "wrong-metadata", download)
            fixture(package)
            with self.assertRaises(ValueError):
                licenses.supplement(
                    archive, root / "wrong-notice", lambda _, p: p.write_bytes(b"bad")
                )
            fixture(b'{"name":"unrelated","version":"9"}')
            self.assertEqual(
                licenses.supplement(archive, root / "unrelated", download), []
            )


if __name__ == "__main__":
    unittest.main()
