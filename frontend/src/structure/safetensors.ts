/**
 * .safetensors의 머리말만 읽어서 층 목록을 만든다. 파일은 [길이 8바이트][JSON][가중치] 순서라
 * 수 GB짜리여도 앞의 몇 KB면 된다. 가중치는 읽지도, 어디로 보내지도 않는다.
 *
 * 연결 정보는 이 형식에 아예 없다. 그래서 엣지가 빈 구조가 나온다.
 */
import type { Structure, StructNode } from "./structure.ts";

type Entry = { dtype: string; shape: number[] };
export type Header = Record<string, Entry>;

const MAX_HEADER = 100_000_000; // safetensors 라이브러리와 같은 상한

export async function readHeader(file: Blob): Promise<Header> {
  const bad = new Error("safetensors 파일이 아니다");
  if (file.size < 10) throw bad;
  const size = Number(new DataView(await file.slice(0, 8).arrayBuffer()).getBigUint64(0, true));
  if (size < 2 || size > MAX_HEADER || size + 8 > file.size) throw bad;
  let raw: unknown;
  try {
    raw = JSON.parse(await file.slice(8, 8 + size).text());
  } catch {
    throw bad;
  }
  const out: Header = {};
  for (const [name, v] of Object.entries((raw ?? {}) as Record<string, Partial<Entry>>))
    if (name !== "__metadata__" && Array.isArray(v?.shape)) out[name] = { dtype: String(v.dtype), shape: v.shape };
  if (Object.keys(out).length === 0) throw bad;
  return out;
}

/** 텐서 이름의 점(.)이 곧 모듈 계층이다. 숫자뿐인 칸은 목록의 몇 번째라는 뜻이라 앞 이름에 붙인다. */
export function fromHeaders(headers: Header[], name: string): Structure {
  const nodes = new Map<string, StructNode>();
  const add = (id: string, parent: string | null, leaf: boolean): StructNode => {
    let n = nodes.get(id);
    if (!n) {
      n = { id, parent, leaf, kind: "module", label: parent ? id.slice(parent.length + 1) : id, params: 0, detail: {} };
      nodes.set(id, n);
    }
    return n;
  };

  const all = Object.entries(Object.assign({}, ...headers) as Header).sort(([a], [b]) =>
    a.localeCompare(b, "en", { numeric: true }), // layers.10이 layers.2 뒤로 가게
  );
  for (const [key, { dtype, shape }] of all) {
    const parts = key.split(".");
    const weight = parts.pop()!;
    if (parts.length === 0) parts.push("(최상위)");
    const count = shape.reduce((a, b) => a * b, 1);
    let parent: string | null = null;
    for (let i = 1; i <= parts.length; i++) {
      // 바로 뒤가 숫자면 목록이다. 상자로 안 만들고 `layers.0`을 한 칸으로 친다
      if (i < parts.length && /^\d+$/.test(parts[i])) continue;
      const n = add(parts.slice(0, i).join("."), parent, true);
      n.params! += count;
      if (parent) nodes.get(parent)!.leaf = false;
      parent = n.id;
    }
    const last = nodes.get(parent!)!;
    last.detail![weight] = `[${shape.join(", ")}] ${dtype}`;
    if (weight === "weight" || !last.desc) last.desc = `${weight} [${shape.join(", ")}]`;
  }
  return {
    format: "moru.structure",
    name,
    note: "가중치 파일이라 층 목록만 있다. 연결선은 모델 이름이나 config.json으로 열면 나온다",
    nodes: [...nodes.values()],
    edges: [],
  };
}
