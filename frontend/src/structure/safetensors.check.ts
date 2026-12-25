/** node --experimental-strip-types (npm run check). 프레임워크 없음. */
import assert from "node:assert/strict";
import { fromHeaders, readHeader } from "./safetensors.ts";
import { Index } from "./structure.ts";

const pack = (header: unknown, body = 16): Blob => {
  const json = new TextEncoder().encode(JSON.stringify(header));
  const size = new DataView(new ArrayBuffer(8));
  size.setBigUint64(0, BigInt(json.length), true);
  return new Blob([size.buffer, json, new Uint8Array(body)]);
};
const w = (...shape: number[]) => ({ dtype: "F32", shape, data_offsets: [0, 4] });

const header = await readHeader(pack({
  __metadata__: { format: "pt" },
  "model.layers.10.mlp.weight": w(4, 8),
  "model.layers.2.mlp.weight": w(4, 8),
  "model.layers.2.mlp.bias": w(4),
  "model.embed.weight": w(100, 8),
  "lm_head.weight": w(100, 8),
}));
assert.ok(!("__metadata__" in header));
const g = fromHeaders([header, { "extra.weight": { dtype: "F16", shape: [2] } }], "m");
const ix = new Index(g);
const label = (p: string | null) => ix.children.get(p)?.map((n) => n.label);
assert.deepEqual(label(null), ["extra", "lm_head", "model"], "나뉜 파일은 합쳐진다");
assert.deepEqual(label("model"), ["embed", "layers.2", "layers.10"], "숫자는 숫자 순서로, 목록은 상자 없이");
assert.equal(ix.byId.get("model.layers.2")!.params, 36, "자식의 합이다");
assert.equal(ix.byId.get("model")!.params, 36 + 32 + 800);
assert.equal(ix.byId.get("model.layers.2")!.leaf, false);
assert.equal(ix.byId.get("model.layers.2.mlp")!.detail!.bias, "[4] F32");
assert.equal(ix.view("model").nodes.length, 3);

// 길이 칸이 거짓말을 해도 파일 전체를 읽으려 들지 않는다
for (const bad of [new Blob(["{}"]), new Blob([new Uint8Array(64).fill(255)]), pack({}), pack("x")])
  await assert.rejects(readHeader(bad), /safetensors/);

console.log("safetensors.check.ts OK");
