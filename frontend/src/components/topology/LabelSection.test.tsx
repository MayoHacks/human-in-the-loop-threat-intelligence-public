import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { expect, test, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { LabelActionRequest, NetworkDeviceLabel } from "../../api/networkLabels";
import { makeDeviceLabel } from "../../utils/topology/fixtures";
import { LabelSection } from "./LabelSection";

const IMPORT = "a".repeat(64);
const ASSET = "asset-1";
const NAME = "Hallway printer";
const base = { import_id: IMPORT, asset_id: ASSET };
const view = (overrides?: Partial<NetworkDeviceLabel>) => makeDeviceLabel(ASSET, overrides);

function setup(label: NetworkDeviceLabel | null) {
  const onAction = vi.fn<(request: LabelActionRequest) => Promise<NetworkDeviceLabel>>();
  const element = (current: NetworkDeviceLabel | null) =>
    <LabelSection importId={IMPORT} assetId={ASSET} label={current} available onAction={onAction} />;
  const result = render(element(label));
  return { ...result, onAction, refresh: (current: NetworkDeviceLabel | null) => result.rerender(element(current)) };
}

test("a new name preserves raw text and counts Unicode code points", async () => {
  const user = userEvent.setup();
  const { onAction, container } = setup(null);
  const input = screen.getByRole("textbox", { name: "Your name for this device" });
  const draft = " " + "x".repeat(78) + "🧪";
  await user.click(input);
  await user.paste(draft);
  expect(screen.getByText("80 of 80 characters")).toBeInTheDocument();
  onAction.mockRejectedValue(new ApiError({ code: "label_invalid", status: 422, message: "A name can't start or end with a space." }));
  await user.tab();
  expect(screen.getByRole("button", { name: "Save name" })).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(onAction).toHaveBeenCalledExactlyOnceWith({ ...base, action: "set", name: draft, based_on: 0 });
  expect(await screen.findByText("A name can't start or end with a space.")).toHaveAttribute("role", "status");
  expect(input).toHaveValue(draft);
  expect(await axe(container)).toHaveNoViolations();
});

test("Enter saves the name instead of adding a newline", async () => {
  const user = userEvent.setup();
  const { onAction } = setup(null);
  const input = screen.getByRole("textbox", { name: "Your name for this device" });
  onAction.mockReturnValue(new Promise(() => undefined));
  await user.type(input, "Hallway printer{Enter}");
  expect(input).toHaveValue("Hallway printer");
  expect(onAction).toHaveBeenCalledTimes(1);
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "set", name: "Hallway printer", based_on: 0 });
});

test("shows the current label, date, and history and lets the owner change or clear it", async () => {
  const user = userEvent.setup();
  const { onAction, refresh } = setup(view());
  expect(screen.getByText(NAME, { selector: ".topo-label-current bdi" })).toBeInTheDocument();
  expect(screen.getByText(/^set on /)).toBeInTheDocument();
  await user.click(screen.getByText("Show history"));
  expect(screen.getByText("#1 Set name")).toBeVisible();
  expect(screen.getByText("Clear the name; the history keeps it.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Change name" }));
  const input = screen.getByRole("textbox");
  expect(input).toHaveFocus();
  await user.clear(input);
  await user.type(input, "Spare camera");
  onAction.mockResolvedValue(view({ name: "Spare camera", sequence: 2 }));
  await user.click(screen.getByRole("button", { name: "Save name" }));
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "set", name: "Spare camera", based_on: 1 });
  refresh(view({ name: "Spare camera", sequence: 2 }));
  expect(screen.getByRole("button", { name: "Change name" })).toHaveFocus();
  const cleared = view({ name: null, sequence: 3, set_at: null,
    history: [...view().history, { sequence: 3, action: "clear", name: "Spare camera", at: "2026-12-19T13:00:00Z" }] });
  onAction.mockResolvedValue(cleared);
  await user.click(screen.getByRole("button", { name: "Clear name" }));
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "clear", based_on: 2 });
  refresh(cleared);
  expect(screen.getByText("No name")).toBeVisible();
  expect(screen.getByText("#3 Cleared name")).toBeVisible();
});

test("locking is explicit, and unlocking needs confirmation with Keep locked focused initially", async () => {
  const user = userEvent.setup();
  const { onAction, refresh, container } = setup(view());
  const locked = view({ locked: true, sequence: 2, locked_at: "2026-12-19T13:00:00Z" });
  onAction.mockResolvedValue(locked);
  await user.click(screen.getByRole("button", { name: "Lock name" }));
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "lock", based_on: 1 });
  refresh(locked);
  expect(screen.queryByRole("button", { name: "Clear name" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Change name" })).toBeNull();
  expect(screen.getByText(/^locked on /)).toBeVisible();
  const unlock = screen.getByRole("button", { name: "Unlock to change…" });
  await user.click(unlock);
  expect(screen.getByRole("button", { name: "Keep locked" })).toHaveFocus();
  expect(await axe(container)).toHaveNoViolations();
  await user.keyboard("{Enter}");
  expect(screen.getByRole("button", { name: "Unlock to change…" })).toHaveFocus();
  expect(onAction).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: "Unlock to change…" }));
  await user.tab({ shift: true });
  expect(screen.getByRole("button", { name: "Unlock" })).toHaveFocus();
  onAction.mockResolvedValue(view({ sequence: 3 }));
  await user.keyboard("{Enter}");
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "unlock", based_on: 2, confirm_unlock: true });
});

test("allows an explicit link while locked and identifies an address-based name", async () => {
  const user = userEvent.setup();
  const { onAction } = setup(view({ locked: true, identified_by: "address", link_available: true, sequence: 2 }));
  expect(screen.getByText("This name follows the address, not the device.")).toBeVisible();
  onAction.mockResolvedValue(view({ locked: true, sequence: 3 }));
  await user.click(screen.getByRole("button", { name: "Link this name to the hardware address" }));
  expect(onAction).toHaveBeenCalledExactlyOnceWith({ ...base, action: "link", based_on: 2 });
});

test.each(["label_stale", "label_locked"] as const)("a refused change (%s) retains text, announces the refusal and keeps focus", async (code) => {
  const user = userEvent.setup();
  const { onAction, refresh } = setup(view());
  await user.click(screen.getByRole("button", { name: "Change name" }));
  const input = screen.getByRole("textbox");
  await user.clear(input);
  await user.type(input, "My spare");
  const newer = view({ name: "Spare camera", sequence: 5, locked: code === "label_locked" });
  onAction.mockRejectedValue(new ApiError({ status: 409, code, message: "fixed", details: { current: newer } }));
  const save = screen.getByRole("button", { name: "Save name" });
  await user.click(save);
  refresh(newer);
  expect(input).toHaveValue("My spare");
  expect(save).toHaveFocus();
  expect(screen.getByRole("status")).toHaveTextContent(code === "label_stale" ? "Showing the current name." : "This name is locked.");
  expect(screen.getByText("Spare camera", { selector: ".topo-label-current bdi" })).toBeVisible();
  if (code === "label_stale") {
    await user.click(save);
    expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "set", name: "My spare", based_on: 5 });
  } else {
    expect(save).toHaveAttribute("aria-disabled", "true");
  }
});

test("an unexpected server failure keeps a raw multiline draft and shows fixed text", async () => {
  const user = userEvent.setup();
  const { onAction } = setup(null);
  const input = screen.getByRole("textbox");
  const draft = "Hallway\nprinter";
  await user.click(input);
  await user.paste(draft);
  onAction.mockRejectedValue(new ApiError({ status: 503, code: "unknown", message: "Example private diagnostic" }));
  await user.click(screen.getByRole("button", { name: "Save name" }));
  expect(onAction).toHaveBeenLastCalledWith({ ...base, action: "set", name: draft, based_on: 0 });
  expect(input).toHaveValue(draft);
  expect(screen.getByRole("status")).toHaveTextContent("The name could not be saved.");
  expect(screen.queryByText("Example private diagnostic")).toBeNull();
});

test("stale lock moves focus to the surviving unlock control if Lock name disappears", async () => {
  const user = userEvent.setup();
  const { onAction, refresh } = setup(view());
  const locked = view({ locked: true, sequence: 3 });
  onAction.mockImplementation(async () => {
    refresh(locked);
    throw new ApiError({ status: 409, code: "label_stale", message: "fixed", details: { current: locked } });
  });
  await user.click(screen.getByRole("button", { name: "Lock name" }));
  expect(screen.getByRole("button", { name: "Unlock to change…" })).toHaveFocus();
});
