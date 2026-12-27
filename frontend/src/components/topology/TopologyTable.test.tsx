import { render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import {
  buildDeviceRows,
  enrichModel,
  matchesFilters,
  NO_FILTERS,
} from "../../utils/topology/assessment";
import { fourHostAssessment, fourHostDetail } from "../../utils/topology/fixtures";
import { buildTopologyModel } from "../../utils/topology/model";
import { TopologyMap } from "./TopologyMap";
import { TopologyTable } from "./TopologyTable";

const MAKER = "Example Devices";
const MAKER_COLUMN = "Made by (reported by Nmap)";

function topologyWithMaker(maker = MAKER) {
  const detail = fourHostDetail();
  const known = detail.assets[0]!;
  const withoutMaker = detail.assets[1]!;
  const unknown = detail.assets[2]!;
  detail.assets[0] = { ...known, mac_address: "02:00:00:00:00:10", mac_vendor: maker };
  detail.assets[2] = { ...unknown, mac_address: "02:00:00:00:00:30", mac_vendor: maker };
  const assessment = fourHostAssessment(detail);
  const model = enrichModel(buildTopologyModel(detail), assessment);
  const rows = buildDeviceRows(model, detail, assessment);
  return { model, rows, known, unknown, withoutMaker };
}

function tableRow(name: string) {
  return within(screen.getByRole("button", { name: `Open details for ${name}` }).closest("tr")!);
}

test("shows the reported maker in its column and as a clue for an unknown type", () => {
  const { rows, known, unknown, withoutMaker } = topologyWithMaker();
  render(<TopologyTable rows={rows} selectedId={null} onSelect={vi.fn()} />);

  expect(screen.getByRole("columnheader", { name: MAKER_COLUMN })).toBeInTheDocument();
  const knownRow = tableRow(known.hostnames[0]!);
  expect(knownRow.getByRole("cell", { name: "Server" })).toBeInTheDocument();
  const makerCell = knownRow.getByRole("cell", { name: MAKER });
  expect(makerCell).toHaveAttribute("data-label", MAKER_COLUMN);
  expect(makerCell.querySelector("bdi")).toHaveTextContent(MAKER);
  const unknownRow = tableRow(unknown.hostnames[0]!);
  const clue = unknownRow.getByRole("cell", { name: `Unknown device, made by ${MAKER}` });
  expect(within(clue).getByTitle("as reported by Nmap").querySelector("bdi")).toHaveTextContent(
    MAKER,
  );
  expect(tableRow(withoutMaker.hostnames[0]!).getByRole("cell", { name: "none reported" }))
    .toHaveAttribute("data-label", MAKER_COLUMN);
});

test("clips both table appearances of a long maker without splitting a code point", () => {
  const prefix = MAKER.padEnd(58, "x");
  const { rows, unknown } = topologyWithMaker(`${prefix}🧪tail`);
  render(<TopologyTable rows={rows} selectedId={null} onSelect={vi.fn()} />);

  const clipped = `${prefix}🧪…`;
  const unknownRow = tableRow(unknown.hostnames[0]!);
  expect(unknownRow.getByRole("cell", { name: `Unknown device, made by ${clipped}` })).toBeInTheDocument();
  expect(unknownRow.getByRole("cell", { name: clipped })).toBeInTheDocument();
});

test("maker-only search dims nonmatching map nodes without putting the maker in map markup", () => {
  const maker = "Example Co";
  const { model, rows } = topologyWithMaker(maker);
  const filters = { ...NO_FILTERS, search: maker };
  const matching = rows.filter((row) => matchesFilters(row, filters));
  const matchIds = new Set(matching.map((row) => row.node.id));
  const unmatched = rows.filter((row) => !matchIds.has(row.node.id));
  expect(matching).toHaveLength(2);
  expect(unmatched.length).toBeGreaterThan(0);
  render(
    <TopologyMap
      model={model}
      rows={rows}
      selectedId={null}
      onSelect={vi.fn()}
      matchIds={matchIds}
      filtering
      expandedGroups={new Set()}
      onToggleGroup={vi.fn()}
      showInferred
    />,
  );

  const map = screen.getByRole("group", { name: /^Network map/ });
  const nodes = new Map(
    Array.from(map.querySelectorAll("[data-node-id]"), (node) => [
      node.getAttribute("data-node-id"),
      node,
    ]),
  );
  for (const { node } of matching) {
    expect(nodes.get(node.id)).toBeInTheDocument();
    expect(nodes.get(node.id)).not.toHaveClass("is-dim");
  }
  for (const { node } of unmatched) {
    expect(nodes.get(node.id)).toHaveClass("is-dim");
  }
  expect(map.outerHTML).not.toContain(maker);
});
