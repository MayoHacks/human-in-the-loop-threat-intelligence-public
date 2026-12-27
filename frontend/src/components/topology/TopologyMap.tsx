import { type KeyboardEvent, useMemo, useRef } from "react";

import {
  type DeviceRow,
  deviceName,
  statusLabel,
  typeLabel,
  worstStatus,
} from "../../utils/topology/assessment";
import {
  NODE_BOX_SIZE,
  SLOT_WIDTH,
  type LayoutNode,
  type LayoutPath,
  layoutLayered,
} from "../../utils/topology/layout";
import type { TopologyModel } from "../../utils/topology/model";
import { clipToCells } from "../../utils/topology/labels";
import { MarkShape, TypeGlyph } from "./Glyphs";

const HALF = NODE_BOX_SIZE / 2;
const MAX_LABEL = 14;
const LABEL_BOX = SLOT_WIDTH - 8;

function clip(text: string): string {
  return text.length > MAX_LABEL ? `${text.slice(0, MAX_LABEL - 1)}…` : text;
}

interface TopologyMapProps {
  model: TopologyModel;
  rows: readonly DeviceRow[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Nodes that match the current search and filters; the others are dimmed, never hidden. */
  matchIds: ReadonlySet<string>;
  filtering: boolean;
  expandedGroups: ReadonlySet<string>;
  onToggleGroup: (key: string) => void;
  showInferred: boolean;
}

function pathClass(path: LayoutPath, hot: boolean): string {
  if (path.kind === "group") return "topo-tie";
  const base = path.kind === "inferred" ? "topo-link topo-link--inferred" : "topo-link";
  return hot ? `${base} is-hot` : base;
}

/** Moves focus to the nearest node in the arrow's direction (a spatial neighbour, so the keyboard
 * path follows what is drawn). */
function neighbour(
  nodes: readonly LayoutNode[],
  from: LayoutNode,
  key: string,
): LayoutNode | undefined {
  const vectors: Record<string, [number, number]> = {
    ArrowRight: [1, 0],
    ArrowLeft: [-1, 0],
    ArrowDown: [0, 1],
    ArrowUp: [0, -1],
  };
  const vector = vectors[key];
  if (vector === undefined) return undefined;
  let best: LayoutNode | undefined;
  let bestScore = Number.POSITIVE_INFINITY;
  for (const candidate of nodes) {
    if (candidate.id === from.id) continue;
    const dx = candidate.x - from.x;
    const dy = candidate.y - from.y;
    const along = dx * vector[0] + dy * vector[1];
    if (along <= 0) continue;
    const across = Math.abs(dx * vector[1]) + Math.abs(dy * vector[0]);
    const score = along + across * 2;
    if (score < bestScore) {
      bestScore = score;
      best = candidate;
    }
  }
  return best;
}

export function TopologyMap({
  model,
  rows,
  selectedId,
  onSelect,
  matchIds,
  filtering,
  expandedGroups,
  onToggleGroup,
  showInferred,
}: TopologyMapProps) {
  const layout = useMemo(
    () => layoutLayered(model, { expandedGroups }),
    [model, expandedGroups],
  );
  const rowById = useMemo(() => new Map(rows.map((row) => [row.node.id, row])), [rows]);
  const groupByAggregate = useMemo(
    () => new Map(model.groups.map((group) => [`group:${group.key}`, group])),
    [model.groups],
  );
  const svgRef = useRef<SVGSVGElement>(null);

  const focusNode = (id: string) => {
    const nodes = svgRef.current?.querySelectorAll<SVGGElement>("[data-node-id]") ?? [];
    Array.from(nodes)
      .find((element) => element.getAttribute("data-node-id") === id)
      ?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<SVGGElement>, node: LayoutNode, activate: () => void) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      activate();
      return;
    }
    const next = neighbour(layout.nodes, node, event.key);
    if (next !== undefined) {
      event.preventDefault();
      focusNode(next.id);
    }
  };

  const paths = layout.paths.filter((path) => showInferred || path.kind !== "inferred");

  return (
    <div className="topo-scroll" tabIndex={-1}>
      <svg
        ref={svgRef}
        className="topo-svg"
        width={layout.width}
        height={layout.height}
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        role="group"
        aria-label={`Network map, layered by subnet, ${model.nodes.length} devices. Use the arrow keys to move between devices and Enter to open one.`}
      >
        {layout.boxes.map((box) => (
          <g key={box.key} className="topo-box" aria-hidden="true">
            <rect x={box.x} y={box.y} width={box.w} height={box.h} rx="4" />
            <text x={box.x + 10} y={box.y + 16}>
              {box.label}
            </text>
          </g>
        ))}
        {paths.map((path) => (
          <path
            key={`${path.id}:${path.to}`}
            className={pathClass(path, selectedId !== null && (path.from === selectedId || path.to === selectedId))}
            d={path.d}
            aria-hidden="true"
          />
        ))}
        {layout.nodes.map((node) => {
          const aggregate = groupByAggregate.get(node.id);
          if (aggregate !== undefined) {
            // The root and a separately drawn head are not part of the collapsed node.
            const members = aggregate.memberIds
              .filter((id) => id !== model.rootId && id !== aggregate.headId)
              .map((id) => rowById.get(id))
              .filter((row): row is DeviceRow => row !== undefined);
            const status = worstStatus(members.map((row) => row.node.status));
            const dim = filtering && !members.some((row) => matchIds.has(row.node.id));
            const label = `${aggregate.label}: ${node.count ?? members.length} devices, worst status ${statusLabel(status)}. Activate to show them.`;
            return (
              <g
                key={node.id}
                className={`topo-node topo-node--group${dim ? " is-dim" : ""}`}
                data-node-id={node.id}
                transform={`translate(${node.x} ${node.y})`}
                role="button"
                tabIndex={0}
                aria-label={label}
                onClick={() => onToggleGroup(aggregate.key)}
                onKeyDown={(event) => onKeyDown(event, node, () => onToggleGroup(aggregate.key))}
              >
                <g className="topo-node__spawn">
                  <rect className="topo-node__body" x={-HALF} y={-HALF} width={NODE_BOX_SIZE} height={NODE_BOX_SIZE} rx="6" />
                  <text className="topo-node__count" y="6" textAnchor="middle">
                    {node.count ?? members.length}
                  </text>
                  <g className={`topo-mark topo-mark--${status}`} transform={`translate(${HALF - 2} ${-HALF + 2})`}>
                    <MarkShape status={status} />
                  </g>
                  <text className="topo-node__name" y={HALF + 14} textAnchor="middle">
                    devices
                  </text>
                  <text className="topo-node__status" y={HALF + 28} textAnchor="middle">
                    {statusLabel(status)}
                  </text>
                </g>
              </g>
            );
          }
          const row = rowById.get(node.id);
          if (row === undefined) return null;
          const name = deviceName(row);
          const userLabel = row.node.userLabel;
          const dim = filtering && !matchIds.has(node.id);
          const label = `${userLabel ? `your label, ${userLabel}, ` : ""}${name}${userLabel && name !== row.node.address ? `, ${row.node.address}` : ""}, ${typeLabel(row.node.type)} (inferred), status ${statusLabel(row.node.status)}${
            row.node.observedOnly ? ", seen only in a traceroute" : ""
          }`;
          return (
            <g
              key={node.id}
              className={`topo-node${selectedId === node.id ? " is-selected" : ""}${dim ? " is-dim" : ""}`}
              data-node-id={node.id}
              transform={`translate(${node.x} ${node.y})`}
              role="button"
              tabIndex={0}
              aria-pressed={selectedId === node.id}
              aria-label={label}
              onClick={() => onSelect(node.id)}
              onKeyDown={(event) => onKeyDown(event, node, () => onSelect(node.id))}
            >
              <g className="topo-node__spawn">
                <rect className="topo-node__body" x={-HALF} y={-HALF} width={NODE_BOX_SIZE} height={NODE_BOX_SIZE} rx="6" />
                <g className="topo-node__icon" transform="translate(-12 -12)">
                  <TypeGlyph type={row.node.type} />
                </g>
                <g className={`topo-mark topo-mark--${row.node.status}`} transform={`translate(${HALF - 2} ${-HALF + 2})`}>
                  <MarkShape status={row.node.status} />
                </g>
                {userLabel && (
                  <g className="topo-label-tag" transform={`translate(${-HALF + 2} ${-HALF + 2})`} aria-hidden="true">
                    <circle r="8" />
                    <path d="M-3.5 -3.5 H0.5 L4 0 L0.5 3.5 H-3.5 Z" />
                  </g>
                )}
                {userLabel ? (
                  <>
                    <svg x={-LABEL_BOX / 2} y={HALF + 2} width={LABEL_BOX} height={18} overflow="hidden">
                      <text className="topo-node__name topo-node__name--yours" x={LABEL_BOX / 2} y={12} textAnchor="middle">
                        {clipToCells(userLabel, MAX_LABEL)}
                      </text>
                    </svg>
                    <text className="topo-node__status" y={HALF + 28} textAnchor="middle">
                      {statusLabel(row.node.status)}
                    </text>
                  </>
                ) : (
                  <>
                    <text className="topo-node__name" y={HALF + 14} textAnchor="middle">
                      {clip(name)}
                    </text>
                    <text className="topo-node__status" y={HALF + 28} textAnchor="middle">
                      {statusLabel(row.node.status)}
                    </text>
                  </>
                )}
              </g>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
