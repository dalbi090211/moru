/**
 * 밖에서 만든 모델의 구조 (backend/structure.py가 뽑은 JSON). **읽기 전용이다** —
 * graphStore와 섞지 않는다. 편집 대상이 아니므로 command도 undo도 없다.
 *
 * 노드가 수백 개라 한 번에 안 그린다. 상자 하나(focus)의 바로 아래 자식만 보여주고,
 * 잎 사이의 엣지를 그 높이로 끌어올린다. C++로 치면 네임스페이스를 접어서 보는 것.
 */

export type StructNode = {
  id: string;
  kind: "module" | "input" | "output";
  parent: string | null;
  label: string;
  desc?: string;
  cls?: string;
  leaf?: boolean;
  params?: number;
  trainable?: boolean;
  calls?: number;
  detail?: Record<string, unknown>;
  in_shape?: number[] | null;
  out_shape?: number[] | null;
  /** 손실 노드가 실시간으로 보여줄 metrics.jsonl 키. */
  metric?: string | null;
  /**
   * 이 상자의 k번째 출력이 안쪽 어디서 나왔나. 상자 안을 볼 때 바깥으로 나가는 선이 된다.
   * 출처가 또 상자면 `id#번호`다.
   */
  outs?: string[][];
};

/** port: src가 상자일 때 몇 번째 출력인가. */
export type StructEdge = { src: string; dst: string; shape: number[] | null; port?: number };

export type Structure = {
  format: "moru.structure";
  name?: string;
  checkpoint_step?: number;
  /** 이 구조를 어떻게 얻었나. 화면 위에 그대로 나온다. */
  note?: string;
  nodes: StructNode[];
  edges: StructEdge[];
};

export type ViewNode = { node: StructNode; children: number; ghost: boolean; x: number; y: number };
export type ViewEdge = { src: string; dst: string; shape: number[] | null; skip: boolean };
export type View = { nodes: ViewNode[]; edges: ViewEdge[]; ranks: number };

export const GAP_X = 290;
export const GAP_Y = 128;

export const isStructure = (g: unknown): g is Structure =>
  (g as Structure | null)?.format === "moru.structure" && Array.isArray((g as Structure).nodes);

export class Index {
  readonly graph: Structure;
  readonly byId: Map<string, StructNode>;
  readonly children = new Map<string | null, StructNode[]>();

  constructor(graph: Structure) {
    this.graph = graph;
    this.byId = new Map(graph.nodes.map((n) => [n.id, n]));
    for (const n of graph.nodes) {
      const list = this.children.get(n.parent) ?? [];
      list.push(n);
      this.children.set(n.parent, list);
    }
  }

  /** 뿌리부터 자기까지. 화면 위 경로 표시도 이걸 쓴다. */
  path(id: string | null): string[] {
    const out: string[] = [];
    for (let cur = id; cur; cur = this.byId.get(cur)?.parent ?? null) out.unshift(cur);
    return out;
  }

  /**
   * focus 높이에서 `id`를 대신하는 노드. 안쪽이면 focus의 자식, 바깥이면
   * focus의 조상 중 하나의 자식(= 유령 노드)이다. focus 자신이면 null.
   */
  private rep(id: string, focus: string[]): { id: string; ghost: boolean } | null {
    const path = this.path(id);
    let k = 0;
    while (k < focus.length && path[k] === focus[k]) k++;
    return k < path.length ? { id: path[k], ghost: k < focus.length } : null;
  }

  /**
   * 엣지의 출발점. 우리가 들어와 있는 상자가 출발점이면 그 출력을 만든 안쪽 노드로 바꾼다.
   * 같은 모듈을 두 번 부르면 자기 자신이 다시 나올 수 있어서 `seen`으로 막는다.
   */
  private starts(ref: string, focus: string[], seen = new Set<string>()): string[] {
    const [src, port] = ref.split("#");
    if (!focus.includes(src)) return [src];
    if (seen.has(ref)) return [];
    seen.add(ref);
    return (this.byId.get(src)?.outs?.[Number(port ?? 0)] ?? []).flatMap((s) => this.starts(s, focus, seen));
  }

  view(focus: string | null): View {
    const trail = this.path(focus);
    const inside = this.children.get(focus) ?? [];
    const shown = new Map(inside.map((n) => [n.id, { node: n, ghost: false }]));
    const edges = new Map<string, Omit<ViewEdge, "skip">>();

    const from = new Map<string, string[]>(); // 같은 상자를 엣지마다 다시 풀지 않는다
    const flat = this.graph.edges.flatMap((e) => {
      const ref = e.port === undefined ? e.src : `${e.src}#${e.port}`;
      if (!from.has(ref)) from.set(ref, this.starts(ref, trail));
      return from.get(ref)!.map((src) => ({ ...e, src }));
    });
    for (const e of flat) {
      const [a, b] = [this.rep(e.src, trail), this.rep(e.dst, trail)];
      if (!a || !b || a.id === b.id || (a.ghost && b.ghost)) continue;
      for (const r of [a, b]) {
        const node = this.byId.get(r.id);
        if (node && !shown.has(r.id)) shown.set(r.id, { node, ghost: r.ghost });
      }
      const key = `${a.id}->${b.id}`;
      if (!edges.has(key)) edges.set(key, { src: a.id, dst: b.id, shape: e.shape });
    }

    const ids = [...shown.keys()];
    const list = [...edges.values()];
    // 연결을 모르는 구조(가중치 파일)는 한 줄로 세우면 화면을 벗어난다. 격자로 깐다.
    const { rank, order, ranks } = list.length ? layered(ids, list) : grid(ids);
    return {
      ranks,
      nodes: [...shown.values()].map(({ node, ghost }) => ({
        node,
        ghost,
        children: node.leaf ? 0 : (this.children.get(node.id)?.length ?? 0),
        x: rank.get(node.id)! * GAP_X,
        y: order.get(node.id)! * GAP_Y,
      })),
      edges: list.map((e) => ({ ...e, skip: rank.get(e.dst)! - rank.get(e.src)! !== 1 })),
    };
  }
}

/**
 * 왼쪽에서 오른쪽으로 층을 나눈다. 층 = 가장 긴 경로, 층 안의 순서 = 이웃의 평균 위치.
 * 같은 모듈을 두 번 부르면 사이클이 나올 수 있어서 되돌아가는 엣지는 층 계산에서 뺀다.
 */
export function layered(ids: string[], edges: { src: string; dst: string }[]) {
  const out = new Map<string, string[]>(ids.map((id) => [id, []]));
  const into = new Map<string, string[]>(ids.map((id) => [id, []]));
  for (const e of edges) {
    out.get(e.src)!.push(e.dst);
    into.get(e.dst)!.push(e.src);
  }

  const state = new Map<string, "open" | "done">();
  const topo: string[] = [];
  const back = new Set<string>();
  const visit = (id: string): void => {
    state.set(id, "open");
    for (const next of out.get(id)!) {
      if (state.get(next) === "open") back.add(`${id}->${next}`);
      else if (!state.has(next)) visit(next);
    }
    state.set(id, "done");
    topo.unshift(id);
  };
  // 입력이 없는 것부터. 순서가 어긋나면 멀쩡한 엣지를 되돌아가는 걸로 본다.
  for (const id of ids) if (into.get(id)!.length === 0 && !state.has(id)) visit(id);
  for (const id of ids) if (!state.has(id)) visit(id);

  const rank = new Map<string, number>(ids.map((id) => [id, 0]));
  for (const id of topo)
    for (const next of out.get(id)!)
      if (!back.has(`${id}->${next}`)) rank.set(next, Math.max(rank.get(next)!, rank.get(id)! + 1));
  // 입력은 쓰이는 곳 바로 앞에 붙인다. 안 그러면 화자 임베딩 같은 게 왼쪽 끝에 몰린다.
  for (const id of ids) {
    const next = out.get(id)!.filter((n) => !back.has(`${id}->${n}`));
    if (into.get(id)!.length === 0 && next.length)
      rank.set(id, Math.min(...next.map((n) => rank.get(n)!)) - 1);
  }

  const ranks = Math.max(0, ...rank.values()) + 1;
  const layers: string[][] = Array.from({ length: ranks }, () => []);
  for (const id of ids) layers[rank.get(id)!].push(id);

  const order = new Map<string, number>();
  const place = (layer: string[]) =>
    layer.forEach((id, i) => order.set(id, i - (layer.length - 1) / 2));
  layers.forEach(place);
  const mean = (near: string[], fallback: number) =>
    near.length ? near.reduce((sum, n) => sum + order.get(n)!, 0) / near.length : fallback;
  for (let sweep = 0; sweep < 6; sweep++) {
    const near = sweep % 2 === 0 ? into : out;
    for (const layer of sweep % 2 === 0 ? layers : [...layers].reverse()) {
      const key = new Map(layer.map((id) => [id, mean(near.get(id)!, order.get(id)!)]));
      layer.sort((a, b) => key.get(a)! - key.get(b)!);
      place(layer);
    }
  }
  return { rank, order, ranks };
}

/** 읽는 순서대로 왼쪽에서 오른쪽, 위에서 아래. */
function grid(ids: string[]) {
  const cols = Math.max(1, Math.min(6, Math.ceil(Math.sqrt(ids.length))));
  return {
    rank: new Map(ids.map((id, i) => [id, i % cols])),
    order: new Map(ids.map((id, i) => [id, Math.floor(i / cols)])),
    ranks: cols,
  };
}

export const human = (n: number): string =>
  n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}K` : String(n);
