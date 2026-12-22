import { join } from "node:path";
import { capturePages } from "./capture-session.mjs";

await capturePages("auth", async (page, destination) => {
  for (const [path, name, width, height] of [
    ["/login", "login-desktop", 1440, 900],
    ["/admin/login", "admin-login-desktop", 1440, 900],
    ["/register", "register-mobile", 390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto(path);
    await page.locator(".auth-submit").waitFor();
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: join(destination, name + ".png"),
      fullPage: true,
    });
  }
});
