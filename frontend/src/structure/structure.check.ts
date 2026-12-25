/** node --experimental-strip-types (npm run check). 프레임워크 없음. */
import assert from "node:assert/strict";
import { Index, isStructure, layered, type Structure, type StructNode } from "./structure.ts";

const mod = (id: string, parent: string | null, leaf = true): StructNode => ({
  id, parent, leaf, kind: "module", label: id,
});
const edge = (src: string, dst: string) => ({ src, dst, shape: [1, 4] });

// in -> net{ enc{a -> b, a -> c, b -> c}, dec } -> loss
const g: Structure = {
  format: "moru.structure",
  nodes: [
    mod("net", null, false),
    mod("net.enc", "net", false),
    mod("net.enc.a", "net.enc"),
    mod("net.enc.b", "net.enc"),
    mod("net.enc.c", "net.enc"),
    mod("net.dec", "net"),
    { id: "in", parent: null, kind: "input", label: "in" },
    { id: "loss", parent: null, kind: "output", label: "loss" },
  ],
  edges: [
    edge("in", "net.enc.a"), edge("net.enc.a", "net.enc.b"), edge("net.enc.a", "net.enc.c"),
    edge("net.enc.b", "net.enc.c"), edge("net.enc.c", "net.dec"), edge("net.dec", "loss"),
  ],
};
assert.ok(isStructure(g));
assert.ok(!isStructure({ nodes: [], edges: [] }), "moru 그래프는 구조 파일이 아니다");
assert.ok(!isStructure(null));

const ix = new Index(g);
const pairs = (f: string | null) => ix.view(f).edges.map((e) => `${e.src}->${e.dst}`).sort();

// 맨 위: 안쪽 엣지는 사라지고 상자 사이만 남는다
assert.deepEqual(pairs(null), ["in->net", "net->loss"]);
// 한 칸 아래: 바깥에서 오가는 건 유령 노드가 대신한다
assert.deepEqual(pairs("net"), ["in->net.enc", "net.dec->loss", "net.enc->net.dec"]);
const enc = ix.view("net.enc");
assert.deepEqual(pairs("net.enc"), [
  "in->net.enc.a", "net.enc.a->net.enc.b", "net.enc.a->net.enc.c",
  "net.enc.b->net.enc.c", "net.enc.c->net.dec",
]);
assert.deepEqual(enc.nodes.filter((n) => n.ghost).map((n) => n.node.id).sort(), ["in", "net.dec"]);
// 건너뛰는 엣지(residual)만 skip이다
assert.deepEqual(enc.edges.filter((e) => e.skip).map((e) => `${e.src}->${e.dst}`), ["net.enc.a->net.enc.c"]);
assert.deepEqual(ix.path("net.enc.a"), ["net", "net.enc", "net.enc.a"]);
assert.equal(ix.view(null).nodes.find((n) => n.node.id === "net")?.children, 2);

// 같은 자리에 두 노드가 겹치지 않는다
for (const f of [null, "net", "net.enc"]) {
  const spots = ix.view(f).nodes.map((n) => `${n.x},${n.y}`);
  assert.equal(new Set(spots).size, spots.length, `${f}: 노드가 겹쳤다`);
}

// 사이클이 있어도 멈추고, 층은 0부터 센다
const cyc = layered(["x", "y", "z"], [edge("x", "y"), edge("y", "z"), edge("z", "y")]);
assert.deepEqual([...cyc.rank.values()], [0, 1, 2]);

console.log("structure.check.ts OK");
