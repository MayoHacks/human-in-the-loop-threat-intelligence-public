import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { useState } from "react";
import { expect, test, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { ScanDetectResponse } from "../../api/networkScan";
import { ScanConfirmDialog } from "./ScanConfirmDialog";
const detected: ScanDetectResponse = { nmap_available: true, nmap_version: "synthetic", unavailable_reason: null,
  targets: ["192.0.2.0/24", "198.51.100.0/24"], uses_configured_ranges: false,
  profiles: [{ name: "quick", top_ports: 100, overall_timeout_minutes: 10 }, { name: "standard", top_ports: 1000, overall_timeout_minutes: 90 }] };

function Harness({ start }: { start: Parameters<typeof ScanConfirmDialog>[0]["onStart"] }) {
  const [open, setOpen] = useState(false);
  return <><button onClick={() => setOpen(true)}>Scan my network</button>
    {open && <ScanConfirmDialog detected={detected} onStart={start} onClose={() => setOpen(false)} />}</>;
}

test("each opening has an unchecked attestation; Cancel and Escape send nothing and restore focus", async () => {
  const user = userEvent.setup();
  const start = vi.fn().mockResolvedValue(undefined);
  render(<Harness start={start} />);
  const trigger = screen.getByRole("button", { name: "Scan my network" });
  await user.click(trigger);
  expect(screen.getByRole("dialog")).toHaveFocus();
  expect(screen.getByRole("button", { name: "Start scan" })).toBeDisabled();
  await user.click(screen.getByRole("checkbox"));
  expect(screen.getByRole("button", { name: "Start scan" })).toBeEnabled();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(trigger).toHaveFocus();
  await user.click(trigger);
  expect(screen.getByRole("checkbox")).not.toBeChecked();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  expect(start).not.toHaveBeenCalled();
});

test("default Quick, chosen network or narrowed target, and literal attestation are submitted", async () => {
  const user = userEvent.setup();
  const start = vi.fn().mockResolvedValue(undefined);
  render(<ScanConfirmDialog detected={detected} onStart={start} onClose={vi.fn()} />);
  expect(screen.getByRole("radio", { name: /^Quick/ })).toBeChecked();
  await user.selectOptions(screen.getByRole("combobox"), "198.51.100.0/24");
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Start scan" }));
  expect(start).toHaveBeenLastCalledWith({ profile: "quick", target: "198.51.100.0/24", attested: true });
  await user.click(screen.getByRole("radio", { name: /^Standard/ }));
  await user.type(screen.getByRole("textbox"), "198.51.100.0/28");
  await user.click(screen.getByRole("button", { name: "Start scan" }));
  expect(start).toHaveBeenLastCalledWith({ profile: "standard", target: "198.51.100.0/28", attested: true });
});

test("Tab stays inside, warnings and dynamic limits are present, and axe passes", async () => {
  const user = userEvent.setup();
  const { container } = render(<ScanConfirmDialog detected={{ ...detected, profiles: [{ name: "quick", top_ports: 100, overall_timeout_minutes: 11 }, detected.profiles[1]!] }} onStart={vi.fn()} onClose={vi.fn()} />);
  await user.keyboard("{Shift>}{Tab}{/Shift}");
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("combobox")).toHaveFocus();
  expect(screen.getByText(/stops after 11 minutes/)).toBeInTheDocument();
  expect(screen.getByText(/stops after 90 minutes/)).toBeInTheDocument();
  expect(screen.getByText(/old printers and cameras/)).toHaveTextContent(/every device/);
  expect(screen.getByText(/DNS resolver/)).toBeInTheDocument();
  expect(screen.getByText(/Nothing is saved if it stops early/)).toBeInTheDocument();
  expect(await axe(container)).toHaveNoViolations();
});

test("422 refusal shows the contract's fixed text and permits a deliberate correction", async () => {
  const user = userEvent.setup();
  const start = vi.fn().mockRejectedValue(new ApiError({ status: 422, code: "target_outside_allowed_range", message: "<img src=x>" }));
  const { container } = render(<ScanConfirmDialog detected={detected} onStart={start} onClose={vi.fn()} />);
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Start scan" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That network is not one this computer is attached to.");
  expect(container.querySelector("img")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Start scan" })).toBeEnabled());
  expect(start).toHaveBeenCalledTimes(1);
});
