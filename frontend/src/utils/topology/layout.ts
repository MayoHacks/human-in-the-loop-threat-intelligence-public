import type { TopologyEdge, TopologyEdgeKind, TopologyModel, TopologyNode } from "./model";

export const NODE_BOX_SIZE = 44;
export const NODE_LABEL_HEIGHT = 30;
export const SLOT_WIDTH = 104;
export const SLOT_HEIGHT = 92;
export const PADDING = 28;
export const ROW_WIDTH = 1180;
export const GROUP_GAP = 32;
export const GROUP_ROW_GAP = 32;
export const ROOT_GROUP_GAP = 30;

const NODE_HALF = NODE_BOX_SIZE / 2;

export interface LayoutOptions {
  expandedGroups: ReadonlySet<string>;
  collapseAbove: number;
}

export interface LayoutNode {
  id: string;
  x: number;
  y: number;
  count?: number;
  status?: string;
}

export interface LayoutBox {
  key: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** `recorded` and `inferred` mirror a model edge exactly. `group` is a layout tie that shows subnet
 * membership (root to a headless group, or a group's spine to a member) and is **not** a connection:
 * the UI must draw it as a quiet box tie, never as a link. */
export type LayoutPathKind = TopologyEdgeKind | "group";

export interface LayoutPath {
  id: string;
  kind: LayoutPathKind;
  d: string;
  from: string;
  to: string;
}

export interface LayeredLayout {
  width: number;
  height: number;
  nodes: LayoutNode[];
  boxes: LayoutBox[];
  paths: LayoutPath[];
}

interface GridEntry {
  id: string;
  count?: number;
  status?: string;
}

interface PreparedGroup {
  key: string;
  label: string;
  head: TopologyNode | null;
  grid: GridEntry[];
  columns: number;
  rows: number;
  width: number;
  height: number;
  x: number;
  y: number;
}

interface Point {
  x: number;
  y: number;
}

function columnsFor(count: number): number {
  if (count === 0) return 0;
  if (count <= 2) return count;
  if (count <= 5) return count === 5 ? 4 : 2;
  if (count > 12) return 8;
  return 4;
}

function groupHeight(hasHead: boolean, rows: number): number {
  let bottom = PADDING;
  if (hasHead) bottom = PADDING + NODE_HALF + NODE_LABEL_HEIGHT;
  if (rows > 0) {
    const gridBottom =
      PADDING +
      NODE_HALF +
      (hasHead ? SLOT_HEIGHT : 0) +
      (rows - 1) * SLOT_HEIGHT +
      NODE_HALF +
      NODE_LABEL_HEIGHT;
    bottom = Math.max(bottom, gridBottom);
  }
  return bottom + PADDING;
}

function prepareGroups(model: TopologyModel, options: LayoutOptions): PreparedGroup[] {
  const nodesById = new Map(model.nodes.map((node) => [node.id, node]));
  return model.groups.map((group) => {
    const head =
      group.headId && group.headId !== model.rootId
        ? nodesById.get(group.headId) ?? null
        : null;
    const members = group.memberIds
      .map((memberId) => nodesById.get(memberId))
      .filter((node): node is TopologyNode => Boolean(node))
      .filter((node) => node.id !== model.rootId && node.id !== head?.id);
    const collapsed = members.length > options.collapseAbove && !options.expandedGroups.has(group.key);
    const grid: GridEntry[] = collapsed
      ? [{ id: `group:${group.key}`, count: members.length, status: "unknown" }]
      : members.map((node) => ({ id: node.id }));
    const columns = columnsFor(grid.length);
    const rows = columns === 0 ? 0 : Math.ceil(grid.length / columns);
    const slotsWide = Math.max(columns, head ? 1 : 0, 1);
    return {
      key: group.key,
      label: group.label,
      head,
      grid,
      columns,
      rows,
      width: slotsWide * SLOT_WIDTH + 2 * PADDING,
      height: groupHeight(Boolean(head), rows),
      x: 0,
      y: 0,
    };
  });
}

function setPosition(positions: Map<string, Point>, id: string, x: number, y: number): void {
  positions.set(id, { x, y });
}

function nodeEdge(from: Point, to: Point): [Point, Point] {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  if (Math.abs(dx) > Math.abs(dy)) {
    const direction = Math.sign(dx) || 1;
    return [
      { x: from.x + direction * NODE_HALF, y: from.y },
      { x: to.x - direction * NODE_HALF, y: to.y },
    ];
  }
  const direction = Math.sign(dy) || 1;
  return [
    { x: from.x, y: from.y + direction * NODE_HALF },
    { x: to.x, y: to.y - direction * NODE_HALF },
  ];
}

function matchingPair(edges: readonly TopologyEdge[], from: string, to: string): TopologyEdge | undefined {
  return edges.find(
    (edge) => (edge.from === from && edge.to === to) || (edge.from === to && edge.to === from),
  );
}

function pathBetweenNodes(
  id: string,
  kind: LayoutPathKind,
  from: string,
  to: string,
  fromPoint: Point,
  toPoint: Point,
): LayoutPath {
  const [start, end] = nodeEdge(fromPoint, toPoint);
  return { id, kind, d: `M ${start.x} ${start.y} L ${end.x} ${end.y}`, from, to };
}

function rootGroupPath(
  root: Point,
  target: Point,
  id: string,
  kind: LayoutPathKind,
  from: string,
  to: string,
): LayoutPath {
  const startY = root.y + NODE_HALF;
  const middleY = (startY + target.y) / 2;
  return {
    id,
    kind,
    d: `M ${root.x} ${startY} V ${middleY} H ${target.x} V ${target.y}`,
    from,
    to,
  };
}

export function layoutLayered(
  model: TopologyModel,
  options?: Partial<LayoutOptions>,
): LayeredLayout {
  const active: LayoutOptions = {
    expandedGroups: options?.expandedGroups ?? new Set<string>(),
    collapseAbove: options?.collapseAbove ?? 12,
  };
  const prepared = prepareGroups(model, active);
  const hasRoot = model.rootId !== null && model.nodes.some((node) => node.id === model.rootId);
  const firstGroupY = hasRoot
    ? PADDING + NODE_BOX_SIZE + NODE_LABEL_HEIGHT + ROOT_GROUP_GAP
    : PADDING;

  let cursorX = PADDING;
  let rowY = firstGroupY;
  let rowHeight = 0;
  let rightEdge = PADDING;
  for (const group of prepared) {
    if (cursorX > PADDING && cursorX + group.width > PADDING + ROW_WIDTH) {
      rowY += rowHeight + GROUP_ROW_GAP;
      cursorX = PADDING;
      rowHeight = 0;
    }
    group.x = cursorX;
    group.y = rowY;
    cursorX += group.width + GROUP_GAP;
    rightEdge = Math.max(rightEdge, group.x + group.width);
    rowHeight = Math.max(rowHeight, group.height);
  }

  const width = Math.max(NODE_BOX_SIZE + 2 * PADDING, rightEdge + PADDING);
  const positions = new Map<string, Point>();
  const aggregateForMember = new Map<string, string>();
  const layoutNodes: LayoutNode[] = [];
  const boxes: LayoutBox[] = prepared.map((group) => ({
    key: group.key,
    label: group.label,
    x: group.x,
    y: group.y,
    w: group.width,
    h: group.height,
  }));

  let bottomEdge = PADDING;
  if (hasRoot) {
    const rootY = PADDING + NODE_HALF;
    setPosition(positions, model.rootId!, width / 2, rootY);
    layoutNodes.push({ id: model.rootId!, x: width / 2, y: rootY });
    bottomEdge = rootY + NODE_HALF + NODE_LABEL_HEIGHT;
  }

  for (const group of prepared) {
    if (group.head) {
      const x = group.x + group.width / 2;
      const y = group.y + PADDING + NODE_HALF;
      setPosition(positions, group.head.id, x, y);
      layoutNodes.push({ id: group.head.id, x, y });
    }

    const gridWidth = group.columns * SLOT_WIDTH;
    const gridLeft = group.x + (group.width - gridWidth) / 2;
    const firstCenterY = group.y + PADDING + NODE_HALF + (group.head ? SLOT_HEIGHT : 0);
    const modelGroup = model.groups.find((item) => item.key === group.key)!;
    const collapsedEntry = group.grid.find((entry) => entry.count !== undefined);
    if (collapsedEntry) {
      for (const memberId of modelGroup.memberIds) {
        if (memberId !== model.rootId && memberId !== group.head?.id) {
          aggregateForMember.set(memberId, collapsedEntry.id);
        }
      }
    }
    for (let index = 0; index < group.grid.length; index += 1) {
      const entry = group.grid[index]!;
      const column = index % group.columns;
      const row = Math.floor(index / group.columns);
      const x = gridLeft + SLOT_WIDTH / 2 + column * SLOT_WIDTH;
      const y = firstCenterY + row * SLOT_HEIGHT;
      setPosition(positions, entry.id, x, y);
      layoutNodes.push({
        id: entry.id,
        x,
        y,
        ...(entry.count !== undefined ? { count: entry.count } : {}),
        ...(entry.status ? { status: entry.status } : {}),
      });
      bottomEdge = Math.max(bottomEdge, y + NODE_HALF + NODE_LABEL_HEIGHT);
    }
    if (group.head) {
      const headPosition = positions.get(group.head.id)!;
      bottomEdge = Math.max(bottomEdge, headPosition.y + NODE_HALF + NODE_LABEL_HEIGHT);
    }
    bottomEdge = Math.max(bottomEdge, group.y + group.height);
  }

  const paths: LayoutPath[] = [];
  const representedEdges = new Set<string>();
  if (hasRoot) {
    const rootPoint = positions.get(model.rootId!)!;
    for (const group of prepared) {
      const groupModel = model.groups.find((item) => item.key === group.key)!;
      const headId = group.head?.id ?? null;
      const matching = headId
        ? matchingPair(model.edges, model.rootId!, headId)
        : undefined;
      const target = headId
        ? { x: positions.get(headId)!.x, y: positions.get(headId)!.y - NODE_HALF }
        : { x: group.x + group.width / 2, y: group.y };
      const path = rootGroupPath(
        rootPoint,
        target,
        matching?.id ?? `layout:root-to-group:${group.key}`,
        matching?.kind ?? "group",
        matching?.from ?? model.rootId!,
        matching?.to ?? headId ?? groupModel.key,
      );
      paths.push(path);
      if (matching) representedEdges.add(matching.id);
    }
  }

  for (const group of prepared) {
    const anchorId = group.head?.id ?? null;
    const anchorPoint = anchorId
      ? { x: positions.get(anchorId)!.x, y: positions.get(anchorId)!.y + NODE_HALF }
      : { x: group.x + group.width / 2, y: group.y };
    const groupModel = model.groups.find((item) => item.key === group.key)!;
    for (const entry of group.grid) {
      const point = positions.get(entry.id)!;
      const targetTop = point.y - NODE_HALF;
      const busY = targetTop - 14;
      const memberIds = entry.count === undefined
        ? [entry.id]
        : groupModel.memberIds.filter((id) => aggregateForMember.get(id) === entry.id);
      const matching = anchorId
        ? model.edges.filter(
            (edge) =>
              memberIds.some(
                (memberId) =>
                  (edge.from === anchorId && edge.to === memberId) ||
                  (edge.from === memberId && edge.to === anchorId),
              ),
          )
        : [];
      const connections = matching.length > 0 ? matching : [undefined];
      for (const edge of connections) {
        paths.push({
          id: edge?.id ?? `layout:group-member:${group.key}:${entry.id}`,
          kind: edge?.kind ?? "group",
          d: `M ${anchorPoint.x} ${anchorPoint.y} V ${busY} H ${point.x} V ${targetTop}`,
          from: edge?.from ?? anchorId ?? groupModel.key,
          to: edge?.to ?? entry.id,
        });
        if (edge) representedEdges.add(edge.id);
      }
    }
  }

  const visibleAddress = (address: string): string => aggregateForMember.get(address) ?? address;
  for (const edge of model.edges) {
    if (representedEdges.has(edge.id)) continue;
    const fromId = visibleAddress(edge.from);
    const toId = visibleAddress(edge.to);
    if (fromId === toId) continue;
    const fromPoint = positions.get(fromId);
    const toPoint = positions.get(toId);
    if (!fromPoint || !toPoint) continue;
    paths.push(pathBetweenNodes(edge.id, edge.kind, edge.from, edge.to, fromPoint, toPoint));
  }

  const height = Math.max(2 * PADDING, bottomEdge + PADDING);
  return { width, height, nodes: layoutNodes, boxes, paths };
}
