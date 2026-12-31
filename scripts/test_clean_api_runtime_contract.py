"""Check the supported source boundary; real runtime identity is tested separately."""

from pathlib import Path
import unittest
from stage_inputs import COPIES


class CleanApiRuntimeContract(unittest.TestCase):
    def test_exact_runtime_boundary(self):
        recipe = (
            Path(__file__).resolve().parents[1] / "backend" / "Dockerfile"
        ).read_text(encoding="utf8")
        before, after = recipe.split(
            "FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf",
            1,
        )
        self.assertIn("FROM node:24.24.0-alpine3.24@", before)
        self.assertIn("npm ci --omit=dev", before)
        self.assertNotIn("/usr/local/lib/node_modules", after)
        self.assertNotIn("/opt/yarn-", after)
        for filename in ("node", "docker-entrypoint.sh"):
            path = "/usr/local/bin/" + filename
            self.assertIn(f"COPY --from=dependencies {path} {path}", after)
            self.assertIn(("api", path, path), COPIES)
        self.assertIn(
            "COPY --from=dependencies /usr/local/LICENSE /usr/local/LICENSE", after
        )
        self.assertIn(("api", "/usr/local/LICENSE", "/usr/local/LICENSE"), COPIES)
        self.assertEqual(len(COPIES), 14)
        self.assertIn("libatomic=15.2.0-r5 libgcc=15.2.0-r5 libstdc++=15.2.0-r5", after)
        self.assertIn(
            "addgroup -g 1000 node && adduser -u 1000 -G node -s /bin/sh -D node", after
        )
        self.assertIn('ENTRYPOINT ["docker-entrypoint.sh"]', after)
        self.assertIn("USER node", after)
        self.assertIn('CMD ["node", "--import", "tsx", "src/index.ts"]', after)


if __name__ == "__main__":
    unittest.main()
