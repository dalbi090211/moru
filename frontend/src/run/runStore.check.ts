import assert from "node:assert/strict";
import { applyEvent, modelKey, revision, series, useRunStore } from "./runStore.ts";

/** node --experimental-strip-types src/run/runStore.check.ts */

const [xs, loss, acc] = series;
const ev = (o: object) => applyEvent({ run_id: "r1", ...o } as never);

ev({ type: "start", device: "cpu", epochs: 2, steps_per_epoch: 3 });
assert.equal(useRunStore.getState().run?.id, "r1");
assert.equal(useRunStore.getState().run?.status, "running");
assert.equal(xs.length, 0, "start는 이전 런의 곡선을 지운다");

ev({ type: "metric", step: 1, epoch: 1, loss: 2.0 });
ev({ type: "metric", step: 2, epoch: 1, loss: 1.5 });
assert.deepEqual(xs, [1, 2]);
assert.deepEqual(loss, [2.0, 1.5]);
assert.deepEqual(acc, [null, null]);

// metric은 스토어를 건드리지 않는다 (초당 수십 개 — 여기가 뚫리면 캔버스가 멈춘다)
assert.equal(useRunStore.getState().run?.last, null);

// acc는 에폭 끝에 직전 loss와 같은 step으로 온다. 새 점을 만들면 x가 겹쳐 uPlot이 깨진다.
const before = revision();
ev({ type: "metric", step: 2, epoch: 1, acc: 0.9 });
assert.deepEqual(xs, [1, 2], "acc가 x축에 점을 더 만들면 안 된다");
assert.deepEqual(acc, [null, 0.9]);
assert.ok(revision() > before, "바뀌었으면 차트가 알아야 한다");

// 이어지는 스텝은 정상적으로 붙는다
ev({ type: "metric", step: 3, epoch: 2, loss: 1.2 });
assert.deepEqual(xs, [1, 2, 3]);
assert.deepEqual(acc, [null, 0.9, null]);

ev({ type: "status", status: "error", error: "boom" });
assert.equal(useRunStore.getState().run?.status, "error");
assert.equal(useRunStore.getState().run?.error, "boom");

// 재연결: 스냅샷 하나로 갈아끼운다. 놓친 구간은 서버가 다시 안 보낸다.
applyEvent({
  type: "snapshot",
  run: {
    id: "r2",
    status: "running",
    error: null,
    info: { device: "cuda" },
    last: { step: 500, epoch: 2, loss: 0.3 },
    graph: null,
  },
});
assert.equal(useRunStore.getState().run?.id, "r2");
assert.deepEqual(xs, [500], "스냅샷은 마지막 한 점만 심는다");
assert.deepEqual(loss, [0.3]);

applyEvent({ type: "snapshot", run: null });
assert.equal(useRunStore.getState().run, null);
assert.equal(xs.length, 0);

// ── 편집 표류 ─────────────────────────────────────────────────────────
// 학습 중 편집은 막지 않는다. 대신 캔버스가 현재 런에서 벗어났는지를 이 키로 본다.
const g = {
  nodes: [
    { id: "input", type: "input", shape: [1, 28, 28], ui: { x: 0, y: 0 } },
    { id: "fc1", type: "linear", out_features: 10, ui: { x: 0, y: 130 } },
  ],
  edges: [{ src: "input", dst: "fc1" }],
} as never as Parameters<typeof modelKey>[0];

const moved = structuredClone(g);
moved.nodes[1].ui = { x: 999, y: -40 };
assert.equal(modelKey(moved), modelKey(g), "노드를 끌어 옮긴 건 모델이 달라진 게 아니다");

const edited = structuredClone(g);
(edited.nodes[1] as { out_features: number }).out_features = 64;
assert.notEqual(modelKey(edited), modelKey(g), "파라미터를 고쳤으면 런과 다르다");

const unwired = structuredClone(g);
unwired.edges = [];
assert.notEqual(modelKey(unwired), modelKey(g), "엣지를 끊었으면 런과 다르다");

console.log("runStore.check.ts OK");
