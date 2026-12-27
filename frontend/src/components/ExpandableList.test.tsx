import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ExpandableList } from "./ExpandableList";

const items = Array.from({ length: 30 }, (_, index) => `entry-${index + 1}`);

function renderList(name = "sample", entries: readonly string[] = items) {
  return render(
    <ExpandableList name={name} noun="scans" items={entries}>
      {(shown) => (
        <ul>
          {shown.map((entry) => (
            <li key={entry}>{entry}</li>
          ))}
        </ul>
      )}
    </ExpandableList>,
  );
}

const shownEntries = () => screen.queryAllByRole("listitem").map((item) => item.textContent);
const toggle = () => screen.getByRole("button", { name: "Previous scans (29)" });
const select = () => screen.getByRole("combobox", { name: "Previous scans shown" });

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

test("shows only the newest until the history is opened, then five older ones", async () => {
  const user = userEvent.setup();
  const { container } = renderList();
  expect(shownEntries()).toEqual(["entry-1"]);
  expect(toggle()).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  expect(await axe(container)).toHaveNoViolations();

  await user.click(toggle());
  expect(toggle()).toHaveAttribute("aria-expanded", "true");
  expect(shownEntries()).toEqual(items.slice(0, 6));
  expect(screen.getByRole("status")).toHaveTextContent("Showing 5 of 29");
  expect(await axe(container)).toHaveNoViolations();

  await user.click(toggle());
  expect(shownEntries()).toEqual(["entry-1"]);
});

test("the chosen number and the open history are remembered", async () => {
  const user = userEvent.setup();
  renderList();
  await user.click(toggle());
  await user.selectOptions(select(), "25");
  expect(shownEntries()).toHaveLength(26);
  await user.selectOptions(select(), "all");
  expect(shownEntries()).toHaveLength(30);
  cleanup();
  renderList();
  expect(select()).toHaveValue("all");
  expect(shownEntries()).toHaveLength(30);
  cleanup();
  renderList("other");
  expect(shownEntries()).toHaveLength(1);
});

test("there is no history button without older entries", () => {
  renderList("sample", ["entry-1"]);
  expect(shownEntries()).toEqual(["entry-1"]);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

test.each(["not json", "null", '"text"', '{"open":"yes","count":7}'])(
  "a stored value of %s falls back to the defaults",
  (stored) => {
    window.localStorage.setItem("list-view:sample", stored);
    renderList();
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    expect(shownEntries()).toHaveLength(1);
  },
);

test("works when storage cannot be read or written", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  const user = userEvent.setup();
  renderList();
  await user.click(toggle());
  await user.selectOptions(select(), "10");
  expect(shownEntries()).toHaveLength(11);
});
