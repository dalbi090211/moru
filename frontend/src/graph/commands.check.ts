/** node --experimental-strip-types (npm run check). 프레임워크 없음. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { produce } from "immer";
import { applyCommand, CommandError, newNode, type Command, type GraphState } from "./commands.ts";
import { NODE_SPECS, parseParam, type ParamSpec } from "../nodes/specs.ts";
import { loadGraph, toGraph, useGraphStore } from "./graphStore.ts";
import { syncRFNodes } from "./rf.ts";
import { autoLayout, placeNew } from "./layout.ts";

const node = (id: string, type: string, extra: object = {}) =>
  ({ id, type, ...extra }) as GraphState["nodes"][number];

const IN = node("in", "input", { shape: [1, 28, 28] });
const FC = node("fc", "linear", { out_features: 128 });
const RELU = node("relu", "relu");

const run = (g: GraphState, ...cmds: Command[]): GraphState =>
  produce(g, (d) => {
    for (const c of cmds) applyCommand(d, c);
  });

const empty: GraphState = { nodes: [], edges: [] };
const chain = run(
  empty,
  { op: "add_node", node: IN },
  { op: "add_node", node: RELU },
  { op: "connect", src: "in", dst: "relu" },
);
assert.deepEqual(chain.edges, [{ src: "in", dst: "relu" }]);
assert.equal(empty.nodes.length, 0, "원본이 변하면 안 된다");

const rejects = (fragment: string, ...cmds: Command[]) => {
  assert.throws(
    () => run(chain, ...cmds),
    (e: Error) => e instanceof CommandError && e.message.includes(fragment),
    `거부됐어야 한다: ${fragment}`,
  );
};

rejects("이미 있는 노드 id", { op: "add_node", node: IN });
rejects("없는 노드", { op: "connect", src: "in", dst: "없음" });
rejects("자기 자신", { op: "connect", src: "in", dst: "in" });
rejects("이미 입력이 있다", { op: "add_node", node: FC }, { op: "connect", src: "fc", dst: "relu" });
rejects("사이클", { op: "connect", src: "relu", dst: "in" });
rejects("없는 파라미터", { op: "set_param", id: "relu", key: "out_features", value: 4 });

// ── 멱등: 이미 원하는 상태면 통과, 구조가 틀린 것만 거부 ──────────────
// AI는 의도를 중복 서술한다 (insert_nodes가 이미 이은 걸 또 connect). 거기서 트랜잭션이
// 깨지면 멀쩡한 후보가 통째로 버려진다. 거부해야 할 것은 그대로 거부한다.

// 같은 엣지를 또 이으라는 건 no-op이다 — 엣지가 겹쳐 생기지도 않는다
const reconnected = run(chain, { op: "connect", src: "in", dst: "relu" });
assert.deepEqual(reconnected.edges, [{ src: "in", dst: "relu" }], "같은 엣지 재연결은 no-op이다");

// 그런데 dst에 '다른' 입력이 있으면 여전히 거부다 (멱등이 다중입력을 열어주면 안 된다)
rejects("이미 입력이 있다", { op: "add_node", node: FC }, { op: "connect", src: "fc", dst: "relu" });

// 없는 엣지를 끊으라는 것도 no-op이다
assert.deepEqual(
  run(chain, { op: "disconnect", src: "relu", dst: "in" }).edges,
  [{ src: "in", dst: "relu" }],
  "없는 엣지 disconnect는 그래프를 안 건드린다",
);

// 실제로 걸렸던 모양: insert_nodes 뒤에 모델이 중복 배선을 덧붙여도 살아남는다
const redundant = run(
  chain,
  { op: "insert_nodes", after: "in", nodes: [FC] },
  { op: "disconnect", src: "in", dst: "relu" }, // insert_nodes가 이미 끊었다
  { op: "connect", src: "in", dst: "fc" }, // 이미 이어졌다
  { op: "connect", src: "fc", dst: "relu" }, // 이미 이어졌다
);
assert.deepEqual(redundant.edges, [
  { src: "in", dst: "fc" },
  { src: "fc", dst: "relu" },
]);

// 멱등이 다른 거부를 풀어주지 않는다
rejects(
  "사이클",
  { op: "connect", src: "in", dst: "relu" }, // 중복 서술 — 여기선 통과한다
  { op: "connect", src: "relu", dst: "in" }, // 사이클은 그래도 막힌다
);
rejects("없는 노드", { op: "disconnect", src: "in", dst: "없음" });
rejects("모르는 노드 타입", { op: "add_node", node: node("bn", "batchnorm") }); // NODE_SPECS에 없다

// insert_nodes: in -> relu 사이에 linear가 끼어든다
const inserted = run(chain, { op: "insert_nodes", after: "in", nodes: [FC] });
assert.deepEqual(inserted.edges, [
  { src: "in", dst: "fc" },
  { src: "fc", dst: "relu" },
]);
// 꼬리가 없으면 그냥 이어붙인다
assert.deepEqual(run(inserted, { op: "insert_nodes", after: "relu", nodes: [node("fc2", "linear", { out_features: 10 })] }).edges.at(-1), {
  src: "relu",
  dst: "fc2",
});

// delete는 딸린 엣지까지 지운다
const deleted = run(inserted, { op: "delete", ids: ["fc"] });
assert.deepEqual(deleted.nodes.map((n) => n.id), ["in", "relu"]);
assert.deepEqual(deleted.edges, []);

// set_param / move_node
const moved = run(chain, { op: "move_node", id: "in", x: 10, y: 20 });
assert.deepEqual(moved.nodes[0].ui, { x: 10, y: 20 });
const repar = run(inserted, { op: "set_param", id: "fc", key: "out_features", value: 64 });
assert.equal((repar.nodes.find((n) => n.id === "fc") as { out_features: number }).out_features, 64);

// 트랜잭션: 하나라도 실패하면 전부 안 들어간다
assert.throws(() =>
  run(chain, { op: "add_node", node: FC }, { op: "connect", src: "fc", dst: "없음" }),
);
assert.equal(chain.nodes.length, 2);

// ── 스토어 + zundo: 묶어서 보낸 command는 Ctrl+Z 한 번에 되돌아간다 ──
const { apply } = useGraphStore.getState();
const temporal = useGraphStore.temporal.getState;

apply({ op: "add_node", node: IN });
apply(
  { op: "add_node", node: FC },
  { op: "connect", src: "in", dst: "fc" },
  { op: "add_node", node: RELU },
  { op: "connect", src: "fc", dst: "relu" },
);
assert.equal(useGraphStore.getState().nodes.length, 3);
assert.equal(temporal().pastStates.length, 2, "set 한 번 = 히스토리 한 칸");

temporal().undo();
assert.deepEqual(useGraphStore.getState().nodes.map((n) => n.id), ["in"], "3개가 한 번에 사라져야 한다");
temporal().redo();
assert.equal(useGraphStore.getState().edges.length, 2);

// ── 파일 로드/저장: 실제 예제 그래프가 UI 스토어에 들어가는가 ──
const cnn = JSON.parse(
  readFileSync(new URL("../../../examples/mnist_cnn.graph.json", import.meta.url), "utf8"),
);
loadGraph(cnn);
assert.deepEqual(
  toGraph().nodes.map((n) => n.id),
  ["input", "conv1", "relu1", "pool1", "flatten", "fc1"],
);
assert.equal(toGraph().edges?.length, 5);
assert.equal(toGraph().train?.batch_size, 64, "UI가 안 건드리는 train 설정도 그대로 나가야 한다");
assert.deepEqual(
  JSON.parse(JSON.stringify(toGraph())),
  cnn,
  "열고 바로 저장하면 원본 그대로 (예제에 ui 좌표가 다 있어야 통과한다)",
);

// 캔버스에서 옮긴 좌표가 저장에 실리는가 — move_node -> 스토어 ui -> toGraph
useGraphStore.getState().apply({ op: "move_node", id: "conv1", x: 42, y: 99 });
assert.deepEqual(
  toGraph().nodes.find((n) => n.id === "conv1")?.ui,
  { x: 42, y: 99 },
  "드래그한 자리가 저장 안 되면 파일 열 때마다 레이아웃이 날아간다",
);
temporal().undo();

// ── 자동 배치: ui 없는 노드만, 위상 순서대로 ──
const laidOut = autoLayout({
  nodes: [
    node("a", "relu"),
    node("b", "relu", { ui: { x: 999, y: 999 } }),
    node("c", "relu"),
    node("d", "relu"),
  ],
  // a -> c -> d, b는 c와 같은 깊이에 걸어서 옆칸으로 밀리는지 본다
  edges: [
    { src: "a", dst: "c" },
    { src: "c", dst: "d" },
  ],
});
assert.deepEqual(
  laidOut.map((n) => n.ui),
  [
    { x: 0, y: 0 },
    { x: 999, y: 999 },
    { x: 0, y: 130 },
    { x: 0, y: 260 },
  ],
  "저장된 좌표는 그대로 두고 나머지만 깊이별로 놓는다",
);
// 뿌리가 둘이면 같은 깊이 = 가로로 나란히 (전부 한 점에 뭉치면 안 된다)
assert.deepEqual(
  autoLayout({ nodes: [node("x", "relu"), node("y", "relu")], edges: [] }).map((n) => n.ui),
  [
    { x: 0, y: 0 },
    { x: 220, y: 0 },
  ],
);

temporal().undo();
assert.equal(useGraphStore.getState().nodes.length, 3, "로드도 undo 한 칸");
temporal().redo();

// 실패한 로드는 스토어를 건드리지 않는다
const before = useGraphStore.getState().nodes.length;
assert.throws(() => loadGraph({ nodes: [node("bn", "batchnorm")] }), CommandError);
assert.equal(useGraphStore.getState().nodes.length, before);

// ── 변환 계층: RF가 붙여둔 실측값을 물려주는가 ──
// 안 물려주면 RF가 노드를 visibility:hidden으로 그리고 다시 잰다 = 드래그 중 깜빡임.
const IN2 = node("in", "input", { shape: [1, 28, 28], ui: { x: 5, y: 6 } });
const measured = { width: 160, height: 44 };
const live = syncRFNodes([], { nodes: [IN], edges: [] }).map((n) => ({ ...n, measured, selected: true }));
const [synced] = syncRFNodes(live, { nodes: [IN2], edges: [] });
assert.deepEqual(synced.measured, measured, "실측값을 잃으면 노드가 숨는다");
assert.equal(synced.selected, true, "선택 상태도 캔버스 쪽 것이다");
assert.deepEqual(synced.position, { x: 5, y: 6 }, "위치는 스토어가 이긴다");
const data = synced.data as { params: object; shape?: number[] };
assert.deepEqual(data.params, { shape: [1, 28, 28] }, "파라미터만 감싼다 (ui/id/type 제외)");
assert.deepEqual(data.shape, [1, 28, 28], "추론한 출력 shape도 같이 실린다");
assert.deepEqual(syncRFNodes(live, empty), [], "스토어에서 사라진 노드는 캔버스에서도 사라진다");

// ── 새 노드: spec 기본값 + 안 겹치는 id ──
const fresh = newNode(empty, "conv2d", { x: 1, y: 2 });
assert.deepEqual(fresh, {
  id: "conv2d1",
  type: "conv2d",
  ui: { x: 1, y: 2 },
  out_channels: 16,
  kernel_size: 3,
  stride: 1,
  padding: 0,
});
const withConv = run(empty, { op: "add_node", node: fresh });
assert.equal(newNode(withConv, "conv2d", { x: 0, y: 0 }).id, "conv2d2", "id가 겹치면 안 된다");
// spec에 있는 모든 노드가 add_node를 통과해야 한다 (라이브러리 목록이 spec에서 나오므로)
for (const kind of Object.keys(NODE_SPECS))
  run(empty, { op: "add_node", node: newNode(empty, kind as "relu", { x: 0, y: 0 }) });

// ── Inspector 입력 파싱 ──
const int = { kind: "int", label: "out_features", default: 128, min: 1 } as const;
const stride = { kind: "int", label: "stride", default: null, min: 1 } as const;
const shapeSpec: ParamSpec = { kind: "shape", label: "shape", default: [1, 28, 28] };
assert.equal(parseParam(int, " 64 "), 64);
assert.equal(parseParam(int, "0"), undefined, "min 아래는 버린다");
assert.equal(parseParam(int, "1.5"), undefined, "정수만");
assert.equal(parseParam(int, "abc"), undefined);
assert.equal(parseParam(int, ""), undefined, "필수 파라미터는 비울 수 없다");
assert.equal(parseParam(stride, ""), null, "기본값 있는 건 비우면 null (= kernel_size)");
assert.deepEqual(parseParam(shapeSpec, "3, 32,32"), [3, 32, 32]);
assert.equal(parseParam(shapeSpec, "3, 0"), undefined, "0 차원은 없다");
assert.equal(parseParam(shapeSpec, ""), undefined);

// ── 새 노드 자동 배치 ──
// AI의 insert_nodes는 ui가 없는 노드를 만든다. 그대로 두면 전부 (0,0)에 겹친다.
const placedAt = (nodes: GraphState["nodes"], edges: GraphState["edges"]) => {
  const g: GraphState = structuredClone({ nodes, edges });
  placeNew(g);
  return Object.fromEntries(g.nodes.map((n) => [n.id, n.ui && [n.ui.x, n.ui.y]]));
};

const placedChain = [
  node("a", "input", { shape: [1, 28, 28], ui: { x: 0, y: 0 } }),
  node("b", "flatten", { ui: { x: 0, y: 130 } }),
  node("c", "linear", { out_features: 10, ui: { x: 0, y: 260 } }),
];
const wired = [
  { src: "a", dst: "b" },
  { src: "b", dst: "c" },
];

// 좌표가 다 있으면 아무것도 안 건드린다
assert.deepEqual(placedAt(placedChain, wired), { a: [0, 0], b: [0, 130], c: [0, 260] });

// 중간 삽입: a -> n1 -> n2 -> b -> c. n들이 사이에 끼고 아래가 밀려난다
assert.deepEqual(
  placedAt(
    [placedChain[0], node("n1", "relu"), node("n2", "relu"), placedChain[1], placedChain[2]],
    [
      { src: "a", dst: "n1" },
      { src: "n1", dst: "n2" },
      { src: "n2", dst: "b" },
      { src: "b", dst: "c" },
    ],
  ),
  { a: [0, 0], n1: [0, 130], n2: [0, 260], b: [0, 390], c: [0, 520] },
  "삽입된 만큼 아래쪽이 내려가야 한다",
);

// 끝에 붙이면 밀 게 없다
assert.deepEqual(
  placedAt([...placedChain, node("d", "relu")], [...wired, { src: "c", dst: "d" }]),
  { a: [0, 0], b: [0, 130], c: [0, 260], d: [0, 390] },
);

// 아래가 이미 충분히 떨어져 있으면 안 민다 (멀쩡한 배치를 흔들지 않는다)
assert.deepEqual(
  placedAt(
    [placedChain[0], node("n1", "relu"), node("far", "flatten", { ui: { x: 0, y: 900 } })],
    [
      { src: "a", dst: "n1" },
      { src: "n1", dst: "far" },
    ],
  ),
  { a: [0, 0], n1: [0, 130], far: [0, 900] },
);

// 실제 경로: run()을 타도 자리가 잡힌다 (graphStore.apply가 placeNew를 부른다)
useGraphStore.setState({ nodes: structuredClone(placedChain) as never, edges: [...wired] });
useGraphStore.getState().run({
  op: "insert_nodes",
  after: "a",
  nodes: [node("ins", "relu") as never],
});
assert.deepEqual(
  Object.fromEntries(useGraphStore.getState().nodes.map((n) => [n.id, n.ui && [n.ui.x, n.ui.y]])),
  { a: [0, 0], ins: [0, 130], b: [0, 260], c: [0, 390] },
  "command 경로에도 배치가 걸려야 한다",
);

console.log("commands.check.ts OK");
