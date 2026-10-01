import { create } from "zustand";
import { toGraph, useGraphStore } from "../graph/graphStore.ts";
import type { Graph } from "../types.gen.ts";

/**
 * 학습 런. **zundo를 걸지 않는다** — 여기가 히스토리에 섞이면 Ctrl+Z에 학습이 되감긴다.
 *
 * 런은 서버가 소유한다. WS는 구독 채널일 뿐이라 새로고침하거나 앱을 닫았다 와도
 * 학습은 계속 돈다. 다시 붙으면 스냅샷을 한 번 받고, 놓친 구간은 서버가 다시 안 보낸다.
 */

export const HTTP = "http://127.0.0.1:8765";
const WS = "ws://127.0.0.1:8765/ws";

export type RunStatus = "running" | "done" | "stopped" | "error";

export type Metric = { step: number; epoch: number; loss?: number; acc?: number };

export type RunInfo = {
  device?: string;
  epochs?: number;
  steps_per_epoch?: number;
  params?: number;
};

export type RunSnapshot = {
  id: string;
  status: RunStatus;
  error: string | null;
  info: RunInfo;
  last: Metric | null;
  /** 이 런이 돌고 있는 그래프. 캔버스가 그 뒤로 편집됐는지 보려고 서버가 돌려준다. */
  graph: Graph | null;
};

type RunStore = {
  /** sidecar에 붙어 있는가. 끊기면 1초 뒤 다시 붙는다. */
  connected: boolean;
  /** 서버가 들고 있는 런. 시작/끝날 때만 바뀐다 — metric은 여기 안 들어온다. */
  run: RunSnapshot | null;
  /** 시작/중단 요청이 거부된 이유 (그래프 오류, 이미 돌고 있음 등). */
  error: string | null;
};

export const useRunStore = create<RunStore>(() => ({
  connected: false,
  run: null,
  error: null,
}));

// ── 차트 데이터 ───────────────────────────────────────────────────────
// React 상태가 아니다 (CLAUDE.md 7번). 초당 수십 개가 들어오므로 zustand에 넣으면
// 캔버스가 멈춘다. 여기 쌓기만 하고 rAF가 uPlot에 직접 넣는다.

/** uPlot이 그대로 먹는 모양: [step, loss, acc]. */
export const series: [number[], (number | null)[], (number | null)[]] = [[], [], []];

let rev = 0;
/** 마지막으로 바뀐 시점. 차트는 rAF에서 이 값만 보고 달라졌을 때만 다시 그린다. */
export const revision = () => rev;

function push(m: Metric): void {
  const [xs, loss, acc] = series;
  // acc는 에폭 끝에 직전 loss와 **같은 step**으로 온다. x가 겹치면 uPlot이 깨지므로
  // 새 점을 만들지 않고 그 자리에 얹는다.
  if (m.acc !== undefined && xs.at(-1) === m.step) {
    acc[acc.length - 1] = m.acc;
  } else {
    xs.push(m.step);
    loss.push(m.loss ?? null);
    acc.push(m.acc ?? null);
  }
  rev++;
}

function reset(): void {
  for (const a of series) a.length = 0;
  rev++;
}

// ── 구독 ──────────────────────────────────────────────────────────────

/** 이벤트가 POST 응답보다 먼저 와도 되게, run_id를 보고 없으면 만들어 채운다. */
function patch(runId: string, f: (r: RunSnapshot) => RunSnapshot): void {
  useRunStore.setState((s) => ({
    run: f(
      s.run?.id === runId
        ? s.run
        : { id: runId, status: "running", error: null, info: {}, last: null, graph: null },
    ),
  }));
}

/** 서버가 WS로 보내는 것 전부. backend/train.py와 runs.py가 만든다. */
type ServerEvent =
  | { type: "snapshot"; run: RunSnapshot | null }
  | ({ type: "start"; run_id: string } & RunInfo)
  | ({ type: "metric"; run_id: string } & Metric)
  | { type: "status"; run_id: string; status: RunStatus; error?: string | null };

/** WS 메시지가 들어오는 유일한 입구. 체크가 여기로 이벤트를 밀어넣는다. */
export function applyEvent(ev: ServerEvent): void {
  switch (ev.type) {
    case "snapshot":
      // 재연결. 지나간 구간은 안 온다 — 마지막 값 하나로 이어 그린다.
      reset();
      if (ev.run?.last) push(ev.run.last);
      useRunStore.setState({ run: ev.run });
      break;
    case "start":
      reset();
      // 런은 밖에서도 시작된다(다른 창, 재접속). 지난 요청 오류를 여기서 치운다.
      useRunStore.setState({ error: null });
      patch(ev.run_id, (r) => ({ ...r, status: "running", error: null, info: ev }));
      break;
    case "metric":
      push(ev); // 스토어를 건드리지 않는다
      break;
    case "status":
      patch(ev.run_id, (r) => ({ ...r, status: ev.status, error: ev.error ?? null }));
      break;
  }
}

let sock: WebSocket | null = null;

/** 앱이 살아 있는 동안 한 번. 끊기면 알아서 다시 붙는다. */
export function connect(): void {
  if (sock) return;
  const open = () => {
    sock = new WebSocket(WS);
    sock.onopen = () => useRunStore.setState({ connected: true });
    sock.onmessage = (e) => applyEvent(JSON.parse(e.data));
    // ponytail: 1초 고정 재시도. 서버가 같은 머신이라 백오프를 만들 이유가 없다.
    sock.onclose = () => {
      useRunStore.setState({ connected: false });
      setTimeout(open, 1000);
    };
  };
  open();
}

// ── 명령 ──────────────────────────────────────────────────────────────

async function post(path: string, body?: unknown): Promise<[boolean, unknown]> {
  try {
    const res = await fetch(HTTP + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? "" : JSON.stringify(body),
    });
    return [res.ok, await res.json()];
  } catch {
    return [false, { detail: "sidecar에 못 붙었다. uvicorn server:app --port 8765" }];
  }
}

const detail = (body: unknown): string => {
  const d = (body as { detail?: unknown }).detail;
  return typeof d === "string" ? d : JSON.stringify(d);
};

export async function startRun(): Promise<void> {
  useRunStore.setState({ error: null });
  // 서버 쪽 최종 검증(CLAUDE.md 3번)은 이 POST 안에 있다. 그래프가 안 맞으면
  // 런이 생기기 전에 400이 온다 — 반쯤 돌다 죽는 런을 만들지 않는다.
  const [started, run] = await post("/runs", toGraph());
  if (!started) return useRunStore.setState({ error: detail(run) });
  reset();
  useRunStore.setState({ run: run as RunSnapshot });
}

export async function stopRun(): Promise<void> {
  const id = useRunStore.getState().run?.id;
  if (id) await post(`/runs/${id}/stop`);
}

// ── 편집 표류 ─────────────────────────────────────────────────────────
// 학습 중에도 그래프 편집은 막지 않는다 (AI한테 "이거 고쳐줘"를 학습 중에도 해야 한다).
// 대신 돌고 있는 런은 시작 시점 그래프로 끝까지 가고, 편집은 다음 런부터 반영된다.
// 그 어긋남을 UI에 표시하는 게 여기다.

/**
 * 모델로서 같은 그래프인가를 볼 때 쓰는 키. **`ui` 좌표는 뺀다** —
 * 노드를 끌어 옮긴 건 학습 결과를 바꾸지 않으므로 "다름"이 아니다.
 *
 * C++로 치면 구조체 비교용 키를 문자열로 만드는 것. 그래프가 수십 노드라 그냥 직렬화한다.
 */
export const modelKey = (g: Graph): string =>
  JSON.stringify([g.nodes.map(({ ui: _ui, ...n }) => n), g.edges, g.train]);

/** 캔버스가 현재 런의 그래프에서 벗어났는가. 런이 없으면 false. */
export function useDrifted(): boolean {
  const ran = useRunStore((s) => s.run?.graph ?? null);
  const nodes = useGraphStore((s) => s.nodes);
  const edges = useGraphStore((s) => s.edges);
  const train = useGraphStore((s) => s.train);
  return ran !== null && modelKey({ nodes, edges, train }) !== modelKey(ran);
}
