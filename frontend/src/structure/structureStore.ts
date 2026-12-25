import { create } from "zustand";
import { HTTP } from "../run/runStore.ts";
import { fromHeaders, readHeader } from "./safetensors.ts";
import { Index, isStructure } from "./structure.ts";

/**
 * 구조 보기 상태. **zundo를 걸지 않는다** — 구경하는 화면이라 되돌릴 게 없다.
 * graphStore와도 따로다. 여기서 뭘 해도 캔버스의 그래프는 그대로다.
 */

export type Row = { step: number } & Record<string, number>;

export type Progress = {
  run: string;
  /** training | stalled | complete | stopped | failed */
  status: string;
  start_step?: number | null;
  stop_step?: number | null;
  last: Row | null;
};

type StructureStore = {
  open: boolean;
  index: Index | null;
  /** 지금 들어가 있는 상자. null = 맨 위. */
  focus: string | null;
  selected: string | null;
  progress: Progress | null;
  /** sidecar가 준 모델인가. 파일로 연 구조에는 진행 상황이 없다. */
  live: boolean;
  /** 허깅페이스 모델의 구조를 뽑는 중. 첫 번째는 10초쯤 걸린다. */
  busy: boolean;
  error: string | null;
};

export const useStructureStore = create<StructureStore>(() => ({
  open: location.hash === "#structure",
  index: null,
  focus: null,
  selected: null,
  progress: null,
  live: false,
  busy: false,
  error: null,
}));

const set = useStructureStore.setState;

export const setOpen = (open: boolean) => {
  history.replaceState(null, "", open ? "#structure" : location.pathname);
  set({ open });
};
export const enter = (focus: string | null, selected: string | null = null) => set({ focus, selected });
export const select = (selected: string | null) => set({ selected });

/** `열기`로 고른 구조 파일. sidecar 없이도 볼 수 있다. */
export function showStructure(g: unknown): void {
  if (!isStructure(g)) throw new Error("구조 파일이 아니다");
  resetPoints();
  set({ index: new Index(g), focus: null, selected: null, live: false, progress: null, error: null });
  setOpen(true);
}

/** transformers의 config.json인가. `열기`가 그래프와 가르는 데 쓴다. */
export const isHubConfig = (g: unknown): g is Record<string, unknown> =>
  typeof (g as { model_type?: unknown } | null)?.model_type === "string";

/** 허깅페이스 모델. 이름이면 sidecar가 설정을 받아 오고, 설정이면 그대로 쓴다. */
export async function openHub(req: { name?: string; config?: Record<string, unknown> }): Promise<void> {
  if (useStructureStore.getState().busy) return;
  set({ busy: true, error: null });
  setOpen(true);
  try {
    const res = await fetch(`${HTTP}/structure/hub`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    });
    const body: unknown = await res.json();
    if (res.ok) showStructure(body);
    else {
      const { detail } = body as { detail?: unknown };
      set({ error: typeof detail === "string" ? detail : "모델을 못 열었다" });
    }
  } catch {
    set({ error: "sidecar에 못 붙었다" });
  } finally {
    set({ busy: false });
  }
}

/** config.json, 구조 파일, 또는 .safetensors 여러 개(나뉜 가중치). */
export async function openModelFiles(files: File[]): Promise<void> {
  if (files.length === 0) return;
  try {
    if (files.every((f) => f.name.endsWith(".safetensors"))) {
      const name = files.length === 1 ? files[0].name : `${files[0].name} 외 ${files.length - 1}개`;
      return showStructure(fromHeaders(await Promise.all(files.map(readHeader)), name));
    }
    if (files.length > 1) throw new Error("여러 개는 .safetensors만 같이 열 수 있다");
    if (!files[0].name.endsWith(".json")) throw new Error("config.json이나 .safetensors를 열 것");
    const parsed: unknown = JSON.parse(await files[0].text());
    if (isStructure(parsed)) return showStructure(parsed);
    if (!isHubConfig(parsed)) throw new Error("model_type이 없다. transformers의 config.json이 아니다");
    await openHub({ config: parsed });
  } catch (err) {
    set({ error: err instanceof Error ? err.message : String(err) });
  }
}

/** 열어둔 모델을 닫고 sidecar가 가리키는 모델로 돌아간다. */
export function backToLive(): void {
  resetPoints();
  set({ index: null, focus: null, selected: null, progress: null, error: null });
  void loadLive().then(poll);
}

/** sidecar가 가리키는 모델을 읽는다. 이미 파일로 열어둔 게 있으면 안 건드린다. */
export async function loadLive(): Promise<void> {
  // 읽는 사이에 다른 모델을 열었을 수 있다. 그건 덮지 않는다.
  const taken = () => useStructureStore.getState().index !== null || useStructureStore.getState().busy;
  if (taken()) return;
  try {
    const res = await fetch(`${HTTP}/structure`);
    const body: unknown = await res.json();
    if (taken()) return;
    // 지정이 없는 건 오류가 아니다. 첫 화면이 여는 방법을 알려준다.
    if (!res.ok) return;
    if (isStructure(body)) set({ index: new Index(body), live: true, error: null });
  } catch {
    set({ error: "sidecar에 못 붙었다" });
  }
}

// ── 곡선 ──────────────────────────────────────────────────────────────
// runStore와 같은 이유로 React 밖에 둔다. 스토어에는 마지막 값만 들어간다.

export const points: [number[], number[]] = [[], []];
let rev = 0;
export const pointsRevision = () => rev;

function resetPoints(): void {
  for (const a of points) a.length = 0;
  rev++;
}

/** 2초마다. 10스텝에 한 줄이 쌓이는 속도라 WS를 새로 팔 이유가 없다. */
export async function poll(): Promise<void> {
  const { live, progress } = useStructureStore.getState();
  if (!live) return;
  try {
    const res = await fetch(`${HTTP}/structure/progress?after=${points[0].at(-1) ?? -1}`);
    if (!res.ok) return;
    const next = (await res.json()) as (Progress & { points: Row[] }) | null;
    if (!next || !useStructureStore.getState().live) return;
    if (progress && progress.run !== next.run) {
      resetPoints(); // 새 런이 시작됐다. 다음 폴링이 처음부터 가져온다
      return set({ progress: null });
    }
    for (const r of next.points) {
      // 폴링 둘이 겹치면 같은 구간이 두 번 온다. x가 되돌아가면 uPlot이 깨진다
      if (r.step <= (points[0].at(-1) ?? -1)) continue;
      points[0].push(r.step);
      points[1].push(r.loss_mel ?? r.loss);
    }
    if (next.points.length) rev++;
    const { run, status, start_step, stop_step, last } = next;
    set({ progress: { run, status, start_step, stop_step, last }, error: null });
  } catch {
    set({ error: "sidecar 끊김. 마지막으로 받은 값을 보여준다" });
  }
}
