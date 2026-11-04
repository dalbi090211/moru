import type { Command, Edge, Graph } from "../types.gen.ts";
import { NODE_SPECS, defaultParams, type NodeKind, type NodeSpec } from "../nodes/specs.ts";
import type { NodeUI } from "../types.gen.ts";

export type { Command };

/**
 * 그래프 편집은 예외 없이 여기를 거친다.
 * 사람의 GUI 조작과 AI의 편집이 같은 경로를 타야 검증/undo/히스토리가 공짜로 붙는다.
 *
 * applyCommand는 immer draft를 제자리에서 고친다. 도중에 throw하면 immer가
 * 통째로 버리므로 여러 command를 묶어도 전부 적용되거나 전부 안 되거나다.
 */

export type GraphNode = Graph["nodes"][number];
export type NodeId = string;
export type GraphState = { nodes: GraphNode[]; edges: Edge[] };

/**
 * `Command`는 `backend/commands.py`에서 생성된다 (위에서 re-export).
 * 여기서 손으로 다시 쓰지 않는다 — AI가 같은 스키마를 출력 포맷으로 받아야 해서
 * 양쪽이 어긋나면 AI 편집이 조용히 깨진다. op를 추가하려면 pydantic 쪽을 고치고
 * `npm run gen:types`를 돌리면, 아래 applyCommand의 switch에서 컴파일 에러가 난다.
 */

export class CommandError extends Error {}

/**
 * spec 기본값으로 새 노드 하나. id는 안 겹치는 걸로 고른다.
 * add_node에 태울 payload를 만들 뿐, 스토어를 건드리지 않는다.
 */
export function newNode(g: GraphState, kind: NodeKind, ui: NodeUI): GraphNode {
  let i = 1;
  while (g.nodes.some((n) => n.id === `${kind}${i}`)) i++;
  // spec 기본값 = pydantic 기본값. 캐스팅은 여기 한 곳뿐이다.
  return { id: `${kind}${i}`, type: kind, ui, ...defaultParams(kind) } as GraphNode;
}

const find = (g: GraphState, id: NodeId): GraphNode => {
  const n = g.nodes.find((n) => n.id === id);
  if (!n) throw new CommandError(`없는 노드: '${id}'`);
  return n;
};

/** src에서 엣지를 따라가 dst에 닿는가. connect가 사이클을 만드는지 볼 때 쓴다. */
function reaches(g: GraphState, from: NodeId, to: NodeId): boolean {
  const seen = new Set<NodeId>();
  const stack = [from];
  while (stack.length) {
    const cur = stack.pop()!;
    if (cur === to) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    for (const e of g.edges) if (e.src === cur) stack.push(e.dst);
  }
  return false;
}

/**
 * connect가 거부되는 이유. 없으면 null.
 * isValidConnection이 같은 규칙을 써야 해서 밖으로 뺐다 (shapes.ts의 connectionError).
 *
 * **이미 원하는 상태면 거부가 아니다** — 같은 엣지를 또 이으라는 건 no-op이다.
 * dst에 '다른' 입력이 있을 때만 막는다. AI가 의도를 중복 서술해도 트랜잭션이 안 깨진다.
 */
const hasEdge = (g: GraphState, src: NodeId, dst: NodeId) =>
  g.edges.some((e) => e.src === src && e.dst === dst);

export function connectError(g: GraphState, src: NodeId, dst: NodeId): string | null {
  for (const id of [src, dst]) if (!g.nodes.some((n) => n.id === id)) return `없는 노드: '${id}'`;
  if (src === dst) return `'${src}'를 자기 자신에 연결할 수 없다.`;
  // 이 엣지가 이미 있으면 원하는 상태다 — 아래 다중입력 검사에 자기 자신이 걸리기 전에 빠진다.
  if (hasEdge(g, src, dst)) return null;
  if (g.edges.some((e) => e.dst === dst))
    return `'${dst}'에는 이미 입력이 있다. 다입력 노드는 아직 없다.`;
  if (reaches(g, dst, src)) return `'${src}' -> '${dst}'는 사이클을 만든다.`;
  return null;
}

function connect(g: GraphState, src: NodeId, dst: NodeId): void {
  const err = connectError(g, src, dst);
  if (err) throw new CommandError(err);
  if (hasEdge(g, src, dst)) return; // 멱등: 중복 엣지를 만들지 않는다
  g.edges.push({ src, dst });
}

function disconnect(g: GraphState, src: NodeId, dst: NodeId): void {
  for (const id of [src, dst]) find(g, id); // 없는 노드는 멱등이 아니라 오타다. 거부한다.
  const i = g.edges.findIndex((e) => e.src === src && e.dst === dst);
  if (i < 0) return; // 멱등: 이미 끊겨 있으면 원하는 상태다
  g.edges.splice(i, 1);
}

function addNode(g: GraphState, node: GraphNode): void {
  if (g.nodes.some((n) => n.id === node.id))
    throw new CommandError(`이미 있는 노드 id: '${node.id}'`);
  if (!(node.type in NODE_SPECS)) throw new CommandError(`모르는 노드 타입: '${node.type}'`);
  g.nodes.push(node);
}

export function applyCommand(g: GraphState, cmd: Command): void {
  switch (cmd.op) {
    case "add_node":
      return addNode(g, cmd.node);

    case "insert_nodes": {
      // after 노드 뒤에 체인을 끼워 넣는다. AI가 "여기 conv 2개 넣어줘" 할 때 쓰는 것.
      if (cmd.nodes.length === 0) throw new CommandError("insert_nodes: 노드가 비었다.");
      find(g, cmd.after);
      const tail = g.edges.find((e) => e.src === cmd.after)?.dst;
      if (tail !== undefined) disconnect(g, cmd.after, tail);
      for (const n of cmd.nodes) addNode(g, n);
      const chain = [cmd.after, ...cmd.nodes.map((n) => n.id)];
      if (tail !== undefined) chain.push(tail);
      for (let i = 0; i + 1 < chain.length; i++) connect(g, chain[i], chain[i + 1]);
      return;
    }

    case "connect":
      return connect(g, cmd.src, cmd.dst);

    case "disconnect":
      return disconnect(g, cmd.src, cmd.dst);

    case "set_param": {
      const node = find(g, cmd.id);
      const spec: NodeSpec = NODE_SPECS[node.type as NodeKind];
      if (!(cmd.key in spec.params))
        throw new CommandError(`'${node.type}'에 없는 파라미터: '${cmd.key}'`);
      if (spec.params[cmd.key].readOnly)
        throw new CommandError("데이터셋 정보는 파일을 다시 드롭해서 갱신한다.");
      (node as unknown as Record<string, unknown>)[cmd.key] = cmd.value;
      return;
    }

    case "move_node": {
      find(g, cmd.id).ui = { x: cmd.x, y: cmd.y };
      return;
    }

    case "delete": {
      for (const id of cmd.ids) find(g, id);
      const gone = new Set(cmd.ids);
      g.nodes = g.nodes.filter((n) => !gone.has(n.id));
      g.edges = g.edges.filter((e) => !gone.has(e.src) && !gone.has(e.dst));
      return;
    }
  }
}
