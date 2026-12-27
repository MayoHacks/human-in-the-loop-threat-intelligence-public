import { beforeEach, expect, test, vi } from "vitest";
import { apiFetch } from "./client";
import { applyNetworkLabel, getNetworkLabels } from "./networkLabels";

vi.mock("./client", () => ({ apiFetch: vi.fn() }));
const base = { import_id: "a".repeat(64), asset_id: "asset-1", based_on: 7 };
beforeEach(() => { vi.mocked(apiFetch).mockReset(); });

test("reads the import's labels with no body or identifying key", async () => {
  const controller = new AbortController();
  await getNetworkLabels("a/b", controller.signal);
  expect(apiFetch).toHaveBeenCalledExactlyOnceWith("/api/v1/network/imports/a%2Fb/labels", {
    method: "GET", signal: controller.signal,
  });
});

test.each([
  [{ action: "set", name: "Hallway printer" }, "Hallway printer", false],
  [{ action: "lock" }, null, false],
  [{ action: "clear" }, null, false],
  [{ action: "link" }, null, false],
  [{ action: "unlock", confirm_unlock: true }, null, true],
] as const)("writes only the approved fields for %j", async (command, name, confirmation) => {
  await applyNetworkLabel({ ...base, ...command });
  expect(apiFetch).toHaveBeenCalledTimes(1);
  const [path, options] = vi.mocked(apiFetch).mock.calls[0]!;
  expect(path).toBe("/api/v1/network/labels");
  expect(options?.method).toBe("POST");
  expect(options?.headers).toEqual({ "Content-Type": "application/json" });
  expect(JSON.parse(String(options?.body))).toEqual({ ...base, action: command.action, name, confirm_unlock: confirmation });
});
