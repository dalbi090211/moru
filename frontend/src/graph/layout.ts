import type { GraphNode, GraphState, NodeId } from "./commands.ts";
import type { NodeUI } from "../types.gen.ts";

/** 노드 한 칸. BaseNode 실제 크기보다 넉넉하게 잡는다. */
const GAP_Y = 130;
const GAP_X = 220;

/**
 * ui 좌표가 없는 노드를 위상 순서대로 세로로 놓는다. 좌표가 이미 있으면 건드리지 않는다.
 * 로드할 때 한 번 돌고 결과가 스토어에 ui로 박힌다 — 그래야 저장할 때 같이 나간다.
 *
 * ponytail: 깊이 = 세로 한 칸, 같은 깊이 = 가로 한 칸. Inception처럼 브랜치가
 * 굵어져서 겹치기 시작하면 그때 dagre를 붙인다.
 */
const succOf = (g: GraphState, id: NodeId) => g.edges.find((e) => e.src === id)?.dst;
const predOf = (g: GraphState, id: NodeId) => g.edges.find((e) => e.dst === id)?.src;

/**
 * 체인을 따라 내려가며 겹치는 노드를 밀어낸다. 이미 충분히 아래면 거기서 멈춘다 —
 * 삽입 지점 아래만 움직이고 나머지는 그대로 둔다.
 */
function pushDown(
  g: GraphState,
  uiOf: (id: NodeId) => NodeUI | undefined,
  moved: Map<NodeId, NodeUI>,
  fromId: NodeId,
): void {
  const seen = new Set<NodeId>([fromId]);
  let cur = fromId;
  for (;;) {
    const nextId = succOf(g, cur);
    if (nextId === undefined || seen.has(nextId)) break; // 사이클 방어
    seen.add(nextId);
    const here = uiOf(cur);
    const next = uiOf(nextId);
    if (!here || !next) break;
    const minY = here.y + GAP_Y;
    if (next.y >= minY) break; // 여기부터는 안 겹친다
    moved.set(nextId, { ...next, y: minY });
    cur = nextId;
  }
}

/**
 * **command가 만든 새 노드에 자리를 준다.** draft를 제자리에서 고친다.
 *
 * AI가 `insert_nodes`로 넣은 노드에는 ui가 없다. 그대로 두면 전부 (0,0)에 겹쳐서
 * 캔버스가 뭉친다 — `loadGraph`만 `autoLayout`을 돌아서 command 경로엔 구멍이 있었다.
 *
 * 규칙은 두 개다:
 * 1. **좌표가 이미 있으면 안 건드린다.** 사람이 끌어다 놓은 자리를 뺏지 않는다.
 * 2. 새 노드는 상류에서 가장 가까운 '놓인' 노드 바로 아래에 놓고, 그 아래 체인을 밀어낸다.
 *    중간 삽입이 앞뒤 사이에 끼어들고 나머지가 내려가는 모양이 된다.
 */
export function placeNew(g: GraphState): void {
  if (g.nodes.every((n) => n.ui)) return;

  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  // 노드 객체를 제자리에서 고치지 않는다 — applyCommand가 draft에 밀어넣은 객체는
  // 바깥에서 온 얼린 객체일 수 있다. 여기서 모아뒀다가 마지막에 통째로 갈아끼운다.
  const moved = new Map<NodeId, NodeUI>();
  const uiOf = (id: NodeId): NodeUI | undefined => moved.get(id) ?? byId.get(id)?.ui ?? undefined;

  const fresh: NodeId[] = [];
  for (const node of g.nodes) {
    if (node.ui) continue;
    // 상류로 올라가며 좌표 있는 노드를 찾는다. 올라간 칸 수가 곧 내려갈 칸 수다.
    let anchorId = predOf(g, node.id);
    let steps = 1;
    const seen = new Set<NodeId>([node.id]);
    while (anchorId !== undefined && !seen.has(anchorId) && !uiOf(anchorId)) {
      seen.add(anchorId);
      anchorId = predOf(g, anchorId);
      steps++;
    }
    const anchor = anchorId === undefined ? undefined : uiOf(anchorId);
    if (!anchor) continue; // 기준이 없다 — 아래 autoLayout이 받는다
    moved.set(node.id, { x: anchor.x, y: anchor.y + steps * GAP_Y });
    fresh.push(node.id);
  }

  for (const id of fresh) pushDown(g, uiOf, moved, id);

  if (moved.size)
    g.nodes = g.nodes.map((n) => (moved.has(n.id) ? { ...n, ui: moved.get(n.id) } : n));

  // 상류에 기준이 없던 노드(엣지 없이 추가된 것 등)는 기존 깊이 배치에 맡긴다.
  if (g.nodes.some((n) => !n.ui)) g.nodes = autoLayout(g);
}

export function autoLayout(g: GraphState): GraphNode[] {
  const pred = new Map<NodeId, NodeId>();
  for (const e of g.edges) pred.set(e.dst, e.src);

  const depth = new Map<NodeId, number>();
  const depthOf = (id: NodeId, seen: Set<NodeId>): number => {
    const memo = depth.get(id);
    if (memo !== undefined) return memo;
    const up = pred.get(id);
    // 사이클은 command가 막지만, 여기서 돌면 UI 스레드가 멈춘다
    const d = up === undefined || seen.has(id) ? 0 : depthOf(up, seen.add(id)) + 1;
    depth.set(id, d);
    return d;
  };

  const used = new Map<number, number>(); // 깊이별로 몇 칸 썼는지
  return g.nodes.map((n) => {
    if (n.ui) return n;
    const d = depthOf(n.id, new Set());
    const col = used.get(d) ?? 0;
    used.set(d, col + 1);
    return { ...n, ui: { x: col * GAP_X, y: d * GAP_Y } };
  });
}
