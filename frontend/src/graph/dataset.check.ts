import assert from "node:assert/strict";
import { attachDataset } from "./dataset.ts";
import { loadGraph, toGraph, graphTemporal, useGraphStore } from "./graphStore.ts";
import { inferShapes } from "./shapes.ts";

loadGraph({ nodes: [
  { id: "in", type: "input", shape: [1, 28, 28] },
  { id: "out", type: "linear", out_features: 2 },
], edges: [{ src: "in", dst: "out" }] });
const before = toGraph();
attachDataset({ id: "dataset", type: "dataset", path: "C:/test.csv", kind: "csv", shape: [4], classes: 2 });
assert.equal(toGraph().nodes[0].type, "linear");
assert.equal(toGraph().nodes.find((n) => n.id === "in")?.type, "dataset");
assert.deepEqual(toGraph().edges, before.edges);
assert.deepEqual(inferShapes(useGraphStore.getState()).shapes.get("in"), [4]);
graphTemporal().undo();
assert.deepEqual(toGraph(), before);
graphTemporal().redo();
assert.equal(toGraph().nodes.find((n) => n.id === "in")?.type, "dataset");
console.log("dataset undo/redo checks passed");
