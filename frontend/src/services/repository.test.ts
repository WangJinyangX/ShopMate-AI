import { afterEach, expect, it, vi } from "vitest";
import {
  refreshState,
  getSession,
  getStorageIssue,
  request,
  getDatabase,
  setRouteScope,
} from "./repository";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setRouteScope("/", {});
});
it("keeps a slow explicit refresh current across focus events", async () => {
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  let resolve!: (response: Response) => void;
  const pending = new Promise<Response>((done) => {
    resolve = done;
  });
  const fetch = vi.fn().mockReturnValueOnce(pending);
  vi.stubGlobal("fetch", fetch);
  const snapshot = refreshState("user");
  window.dispatchEvent(new Event("focus"));
  expect(fetch).toHaveBeenCalledTimes(1);
  const user = { id: "slow", name: "顾客", role: "user" };
  resolve(
    new Response(
      JSON.stringify({ db: getDatabase(), sessions: { user, admin: null } }),
    ),
  );
  await snapshot;
  expect(getSession("user")).toEqual(user);
  fetch.mockResolvedValueOnce(
    new Response(
      JSON.stringify({
        db: getDatabase(),
        sessions: { user: null, admin: null },
      }),
    ),
  );
  window.dispatchEvent(new Event("focus"));
  await vi.waitFor(() => expect(getSession("user")).toBeNull());
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("takes identity from the server and ignores old browser sessions", async () => {
  sessionStorage.setItem(
    "shopmate-ai:session:admin",
    JSON.stringify({ id: "admin", role: "admin" }),
  );
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          db: getDatabase(),
          sessions: { user: null, admin: null },
        }),
      ),
    ),
  );
  await refreshState();
  expect(getSession("admin")).toBeNull();
});
it("fails closed on server outages and shows a recoverable connection error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockRejectedValue(new TypeError("network failed")),
  );
  await expect(refreshState()).rejects.toThrow("无法连接服务");
  expect(getSession("user")).toBeNull();
  expect(getStorageIssue()).toContain("无法连接服务");
});
it("uses same-origin credentials and CSRF request header for mutations", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValue(new Response(JSON.stringify({ ok: true })));
  vi.stubGlobal("fetch", fetch);
  await request("/api/auth/logout", { role: "user" });
  expect(fetch).toHaveBeenCalledWith(
    "/api/auth/logout",
    expect.objectContaining({
      credentials: "same-origin",
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-ShopMate-Request": "1",
      },
    }),
  );
});

it.each([
  "/admin/inventory",
  "/admin/coupons",
  "/admin/reviews",
  "/admin/operations",
])(
  "retains verified identity without forbidden collection reads on %s",
  async (path) => {
    setRouteScope(
      path,
      path === "/admin/operations" ? { tab: "promotions" } : {},
    );
    const session = {
      id: "restricted-finance",
      name: "财务",
      role: "admin",
      permissions: ["finance"],
    };
    const fetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          db: getDatabase(),
          sessions: { user: null, admin: session },
        }),
      ),
    );
    vi.stubGlobal("fetch", fetch);
    await refreshState("admin");
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/bootstrap?role=admin",
    ]);
    expect(getSession("admin")).toEqual(session);
    expect(getStorageIssue()).toBe("");
  },
);
