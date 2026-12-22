import { join } from "node:path";
import { capturePages } from "./capture-session.mjs";

if (!process.env.ADMIN_PASSWORD)
  throw new Error("Set ADMIN_PASSWORD before capturing authenticated pages");

await capturePages("storefront", async (page, destination) => {
  async function capture(path, name, fullPage = true, quality) {
    await page.goto(path);
    await page.locator("h1").first().waitFor();
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(500); // Finish Element Plus's initial tag transition before photographing it.
    await page.screenshot(
      quality
        ? { path: join(destination, name + ".jpg"), quality, fullPage }
        : { path: join(destination, name + ".png"), fullPage },
    );
  }
  await capture("/", "storefront-desktop", true, 88);
  await page.screenshot({
    path: join(destination, "storefront-desktop-fold.jpg"),
    quality: 85,
    fullPage: false,
  });
  await page.setViewportSize({ width: 768, height: 1024 });
  await capture("/", "storefront-tablet", true, 88);
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("/", "storefront-mobile", true, 88);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture("/products/p01", "product");
  await page.goto("/admin/login");
  await page
    .getByLabel("账号", { exact: true })
    .fill(process.env.ADMIN_USERNAME || "admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.ADMIN_PASSWORD);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL("**/admin");
  // Viewport capture avoids Edge's fixed-sidebar full-page repaint artifact.
  await capture("/admin", "admin-desktop", false);
  await capture("/admin/products", "admin-products", false);
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("/admin", "admin-mobile");
});
