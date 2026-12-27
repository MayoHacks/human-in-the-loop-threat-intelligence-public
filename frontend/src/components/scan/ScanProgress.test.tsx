import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router";
import { expect, test, vi } from "vitest";
import type { ScanJob } from "../../api/networkScan";
import { ScanProgress } from "./ScanProgress";
const job: ScanJob = { scan_id: "synthetic", state: "running", profile: "quick", elapsed_seconds: 41.2,
  task: "scanning_ports", task_percent: 42.5, remaining_seconds: 30, hosts_found: 7, import_id: null, cancel_requested: false };
function view(value: ScanJob, extra = {}) { return <MemoryRouter><ScanProgress job={value} onCancel={vi.fn()} {...extra} /></MemoryRouter>; }

test("overall progress is indeterminate, the percentage is only the current step, and Cancel is deliberate", async () => {
  const cancel = vi.fn();
  const user = userEvent.setup();
  const { container } = render(view(job, { onCancel: cancel }));
  expect(screen.getByRole("progressbar")).not.toHaveAttribute("value");
  expect(screen.getByText("Current step: 43%")).toBeInTheDocument();
  expect(screen.getByText("Elapsed: 41 seconds")).toBeInTheDocument();
  expect(screen.getByText("Devices found: 7")).toBeInTheDocument();
  expect(screen.getByText("Checking ports")).toBeInTheDocument();
  expect(cancel).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Cancel scan" }));
  expect(cancel).toHaveBeenCalledTimes(1);
  expect(await axe(container)).toHaveNoViolations();
});
test.each(["importing", "assessing"] as const)("%s replaces Cancel with already being saved", (state) => {
  render(view({ ...job, state, task: null, task_percent: null, hosts_found: null }));
  expect(screen.getByText("Already being saved")).toBeInTheDocument();
  expect(screen.getByText(state === "importing" ? "Saving the result" : "Assessing")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(screen.queryByText(/Current step/)).not.toBeInTheDocument();
});
test("a cancellation already requested is disabled, and a conflict hides Cancel", () => {
  const { rerender } = render(view({ ...job, cancel_requested: true }));
  expect(screen.getByRole("button", { name: "Cancellation requested" })).toBeDisabled();
  rerender(view(job, { alreadySaving: true }));
  expect(screen.getByText("Already being saved")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
test.each(["done", "imported_not_assessed", "failed", "cancelled", "timed_out"] as const)("final outcome %s says what was saved", (state) => {
  const saved = state === "done" || state === "imported_not_assessed";
  render(view({ ...job, state, import_id: saved ? "a".repeat(64) : null }));
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  if (saved) {
    expect(screen.getByRole("link", { name: "Open the map" })).toHaveAttribute("href", `/network/${"a".repeat(64)}`);
    expect(screen.getByRole("status")).toHaveTextContent(state === "done" ? "Scan finished." : "You can run the assessment later.");
  } else {
    expect(screen.getByRole("status")).toHaveTextContent("The scan did not finish and nothing was saved.");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  }
});
test.each([
  ["discovering_hosts", "Looking for devices"], ["resolving_names", "Looking up names"],
  ["detecting_services", "Identifying services"], ["tracing_routes", "Tracing routes"],
] as const)("task %s uses its fixed label", (task, text) => {
  render(view({ ...job, task }));
  expect(screen.getByText(text)).toBeInTheDocument();
});
test.each(["importing", "assessing"] as const)("%s hides the stale step and percentage left from scanning", (state) => {
  render(view({ ...job, state, task: "scanning_ports", task_percent: 0, hosts_found: 16 }));
  expect(screen.queryByText(/Current step/)).not.toBeInTheDocument();
  expect(screen.queryByText("Checking ports")).not.toBeInTheDocument();
  expect(screen.getByText("Devices found: 16")).toBeInTheDocument();
  expect(screen.getByText("Already being saved")).toBeInTheDocument();
});
test("a failed scan says which step failed, in fixed words, with Nmap's exit code when there is one", () => {
  render(view({ ...job, state: "failed", failure: "nmap_exit_error", exit_code: 1 }));
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("The scan did not finish and nothing was saved.");
  expect(status).toHaveTextContent("Nmap reported an error (exit code 1).");
  expect(status).toHaveTextContent("virtual one");
});
test.each([
  ["nmap_start_failed", "Nmap could not be started."],
  ["no_result_file", "Nmap finished but wrote no result."],
  ["import_failed", "its result could not be saved"],
  ["stop_failed", "could not be stopped cleanly"],
  ["internal_error", "stopped unexpectedly"],
] as const)("failure %s has its own fixed wording", (failure, text) => {
  render(view({ ...job, state: "failed", failure }));
  expect(screen.getByRole("status")).toHaveTextContent(text);
});
test("a failure that this page does not know shows only the generic line, never server text", () => {
  render(view({ ...job, state: "failed", failure: "<img src=x>" as never }));
  expect(screen.getByRole("status")).toHaveTextContent("The scan did not finish and nothing was saved.");
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByRole("status")).not.toHaveTextContent("<img");
});
test("the failure reason is shown only for a failed scan", () => {
  render(view({ ...job, state: "cancelled", failure: "nmap_exit_error", exit_code: 1 }));
  expect(screen.getByRole("status")).not.toHaveTextContent("Nmap reported an error");
});

