import { chromium } from "@playwright/test";
import { mkdir, mkdtemp } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export async function capturePages(group, takeScreenshots) {
  const target = process.env.PLAYWRIGHT_BASE_URL;
  const url = URL.canParse(target) ? new URL(target) : null;
  if (
    !url ||
    !["http:", "https:"].includes(url.protocol) ||
    url.href !== url.origin + "/" ||
    (url.port === "18086" &&
      ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname))
  )
    throw new Error(
      "Set PLAYWRIGHT_BASE_URL to the HTTP(S) origin of an isolated store, without credentials, query or fragment. Do not use the default local store on port 18086.",
    );

  const root = fileURLToPath(
    new URL("../../.taste-skill/screenshots/", import.meta.url),
  );
  await mkdir(root, { recursive: true });
  const destination = await mkdtemp(join(root, group + "-"));
  const browser = await chromium.launch({
    channel: process.platform === "win32" ? "msedge" : undefined,
  });
  try {
    const page = await browser.newPage({
      baseURL: url.origin,
      reducedMotion: "reduce",
      timezoneId: "Asia/Shanghai",
      locale: "zh-CN",
      viewport: { width: 1440, height: 1000 },
    });
    await takeScreenshots(page, destination);
  } finally {
    await browser.close();
  }
  console.log("Saved screenshots to", destination);
}
