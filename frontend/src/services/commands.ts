import type { Role } from "../domain/types";
import {
  request,
  synchronizeConfirmedMutation,
  requireFreshState,
  unknownMutation,
  RequestError,
  getSession,
  getSyncStatus,
} from "./repository";

const commandStorageKey = "shopmate:pending-commands";
const inFlightCommands = new Set<string>();
interface PendingCommand {
  fingerprint: string;
  requestId: string;
  method: string;
  role: Role;
  actorId: string;
}
function readPendingCommands(): PendingCommand[] {
  let current: unknown;
  try {
    current = JSON.parse(sessionStorage.getItem(commandStorageKey) ?? "[]");
  } catch {
    throw new Error(
      "无法读取请求恢复记录，请先恢复浏览器会话存储并核对已提交记录",
    );
  }
  if (
    !Array.isArray(current) ||
    current.some(
      (entry) =>
        !entry ||
        ![
          entry.fingerprint,
          entry.requestId,
          entry.method,
          entry.actorId,
        ].every((value) => typeof value === "string" && value.length > 0) ||
        !["user", "admin"].includes(entry.role),
    )
  )
    throw new Error("请求恢复记录损坏，请核对已提交记录");
  return current;
}
function removePendingCommands(matches: (entry: PendingCommand) => boolean) {
  // Other commands may have started since this request was sent.
  const current = readPendingCommands();
  sessionStorage.setItem(
    commandStorageKey,
    JSON.stringify(current.filter((entry) => !matches(entry))),
  );
}
export function clearOrderCommand(
  actorId: string | undefined,
  requestId: string,
) {
  removePendingCommands(
    (entry) =>
      entry.role === "user" &&
      entry.actorId === actorId &&
      entry.method === "createOrder" &&
      entry.requestId === requestId,
  );
}
export function getPendingCommands() {
  const pending = readPendingCommands();
  const role = getSyncStatus().role,
    actorId = getSession(role)?.id;
  return pending.filter(
    (entry) => entry.role === role && entry.actorId === actorId,
  );
}
export function getPendingCommandState() {
  try {
    return { commands: getPendingCommands(), error: "" };
  } catch (cause) {
    return {
      commands: [],
      error: cause instanceof Error ? cause.message : "无法读取请求恢复记录",
    };
  }
}
export async function resolvePendingCommand(command: PendingCommand) {
  const result = await request<{ found: boolean }>(
    `/api/requests/${encodeURIComponent(command.requestId)}?method=${encodeURIComponent(command.method)}&role=${command.role}`,
  );
  if (result.found) {
    removePendingCommands((entry) => entry.fingerprint === command.fingerprint);
    await synchronizeConfirmedMutation();
  }
  return result.found;
}

export async function commerceAction<T = void>(
  method: string,
  ...args: unknown[]
): Promise<T> {
  return action<T>(method, args);
}
export async function action<T>(
  method: string,
  args: unknown[],
  validate?: (value: T) => boolean,
): Promise<T> {
  requireFreshState();
  args = JSON.parse(JSON.stringify(args)) as unknown[];
  const role = getSyncStatus().role;
  const actorId = getSession(role)?.id ?? "anonymous";
  const assertIdentity = () => {
    if (
      getSyncStatus().role !== role ||
      (getSession(role)?.id ?? "anonymous") !== actorId
    )
      throw new Error("登录身份已变化，请重新核对后操作");
  };
  const encoder = new TextEncoder();
  let fingerprintBytes = await crypto.subtle.digest(
    "SHA-256",
    encoder.encode(JSON.stringify([role, actorId, method, args])),
  );
  assertIdentity();
  const staffPassword = (args[0] as { password?: unknown } | undefined)
    ?.password;
  if (
    method === "saveStaff" &&
    typeof staffPassword === "string" &&
    staffPassword.length
  ) {
    // A persisted fast digest would allow inexpensive offline password guesses.
    // Keep the intermediate SHA in memory and persist only the slow derivation.
    const key = await crypto.subtle.importKey(
      "raw",
      fingerprintBytes,
      "PBKDF2",
      false,
      ["deriveBits"],
    );
    fingerprintBytes = await crypto.subtle.deriveBits(
      {
        name: "PBKDF2",
        hash: "SHA-256",
        iterations: 600_000,
        salt: encoder.encode(
          JSON.stringify([
            "shopmate:pending-command:v2",
            role,
            actorId,
            method,
          ]),
        ),
      },
      key,
      256,
    );
  }
  const fingerprint = Array.from(new Uint8Array(fingerprintBytes), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  assertIdentity();
  const pending = readPendingCommands();
  const previous = pending.find((entry) => entry.fingerprint === fingerprint);
  const otherPending = pending.find(
    (entry) =>
      entry.role === role &&
      entry.actorId === actorId &&
      entry.method === method &&
      entry.fingerprint !== fingerprint &&
      !inFlightCommands.has(entry.fingerprint),
  );
  if (otherPending) {
    const completed = await resolvePendingCommand(otherPending);
    throw new Error(
      completed
        ? "上次操作已完成，请核对最新记录后再提交新操作"
        : "原请求结果尚未确认，不能更改参数再次提交；请先核对上次提交或使用原参数重试",
    );
  }
  const businessRequestId =
    method === "adjustStock"
      ? (args[5] as { requestId?: string } | undefined)?.requestId
      : method === "createOrder"
        ? (args[0] as { requestId?: string } | undefined)?.requestId
        : undefined;
  const marker = previous ?? {
    fingerprint,
    requestId: businessRequestId ?? crypto.randomUUID(),
    method,
    role,
    actorId,
  };
  const clear = () =>
    removePendingCommands((entry) => entry.fingerprint === marker.fingerprint);
  if (!previous) {
    pending.push(marker);
    sessionStorage.setItem(commandStorageKey, JSON.stringify(pending));
  }
  let response: { result: T };
  inFlightCommands.add(fingerprint);
  try {
    const resolved = previous
      ? await request<{ found: boolean; result?: T }>(
          `/api/requests/${encodeURIComponent(marker.requestId)}?method=${encodeURIComponent(method)}&role=${role}`,
        )
      : undefined;
    assertIdentity();
    response = resolved?.found
      ? { result: resolved.result as T }
      : await request<{ result: T }>(`/api/actions/${method}`, {
          args,
          requestId: marker.requestId,
        });
  } catch (error) {
    if (error instanceof RequestError && error.outcome === "rejected") clear();
    throw error;
  } finally {
    inFlightCommands.delete(fingerprint);
  }
  if (
    !response ||
    !Object.hasOwn(response, "result") ||
    (validate && !validate(response.result))
  )
    throw unknownMutation();
  clear();
  await synchronizeConfirmedMutation();
  return response.result;
}
