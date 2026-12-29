import unittest
import stage_inputs as s


class PackageCoverage(unittest.TestCase):
    def test_actual_manifest_paths(self):
        for p in [
            "node_modules/vue/package.json",
            "node_modules/@scope/lib/package.json",
            "node_modules/vue/node_modules/x/package.json",
        ]:
            self.assertTrue(s.package_manifest(p.split("/")))
        for p in [
            "node_modules/vue/samples/package.json",
            "node_modules/.cache/package.json",
            "build/package.json",
        ]:
            self.assertFalse(s.package_manifest(p.split("/")))

    def test_actual_versions_must_be_in_scan(self):
        recorded = {
            "a": {"kind": "npm", "name": "@scope/lib", "version": "1.2.3"},
            "c": {"kind": "golang", "name": "stdlib", "version": "v1.27.5"},
        }
        raw = {
            "Results": [
                {
                    "Packages": [
                        {"Identifier": {"PURL": "pkg:npm/%40scope/lib@1.2.3"}},
                        {"Identifier": {"PURL": "pkg:golang/stdlib@v1.27.5"}},
                    ]
                }
            ]
        }
        self.assertEqual(s.check(raw, recorded)["requiredPackages"], 2)
        raw["Results"][0]["Packages"].pop()
        with self.assertRaises(ValueError):
            s.check(raw, recorded)

    def test_copied_byte_inventory(self):
        a = {"x.js": ["file", 2, "a"]}
        b = {**a, "licenses/project.txt": ["file", 3, "b"]}
        self.assertEqual(s.verify_copy(a, b, True)["matchedFiles"], 1)
        for changed in ({}, {"x.js": ["file", 2, "b"]}, b):
            with self.assertRaises(ValueError):
                s.verify_copy(a, changed)
