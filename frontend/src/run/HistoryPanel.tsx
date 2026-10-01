import { useEffect, useState } from "react";
import { useReactFlow } from "@xyflow/react";
import { loadGraph, setError } from "../graph/graphStore";
import { HTTP, useRunStore, type Metric, type RunInfo, type RunStatus } from "./runStore";
import type { Graph } from "../types.gen.ts";

/**
 * 버전 히스토리. **런 하나 = 버전 하나** (빌드 순서 9번).
 *
 * 서버가 `checkpoints/<run_id>/`에 그래프(run.json)와 가중치(model.pt)를 쌍으로 들고 있다.
 * 목록이 그래프까지 실어 오므로 "열기"는 왕복 없이 바로 `loadGraph`다.
 *
 * **복원은 command가 아니라 스냅샷 교체다.** 그래프 전체를 갈아끼우는 걸 command로
 * 표현하려 들면 안 된다 — `loadGraph`가 이미 command 경로로 통째 교체를 한다(undo 한 칸).
 *
 * ponytail: zustand 스토어를 안 만든다. 런이 끝날 때만 바뀌는 목록 하나라 useState면 된다.
 */

/** `history.records()`가 돌려주는 것. 런 도중 서버가 죽은 흔적은 interrupted로 온다. */
type Version = {
  id: string;
  created: number;
  status: RunStatus | "interrupted";
  error: string | null;
  info: RunInfo;
  last: Metric | null;
  graph: Graph | null;
  has_weights: boolean;
};

const DOT: Record<Version["status"], string> = {
  running: "bg-sky-400",
  done: "bg-emerald-500",
  stopped: "bg-zinc-500",
  error: "bg-red-500",
  interrupted: "bg-amber-600",
};

const stamp = (t: number) =>
  new Date(t * 1000).toLocaleString(undefined, {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

/** 마지막 metric 한 줄. acc는 에폭 끝에만 온다. */
const result = (v: Version): string => {
  const bits = [];
  if (v.last?.loss !== undefined) bits.push(`loss ${v.last.loss.toFixed(3)}`);
  if (v.last?.acc !== undefined) bits.push(`acc ${(v.last.acc * 100).toFixed(1)}%`);
  return bits.join(" · ");
};

/** sidecar가 없으면 빈 목록. 에러 배너까지 띄울 일은 아니다 — 차트 헤더가 이미 연결을 말한다. */
async function fetchVersions(): Promise<Version[]> {
  try {
    const res = await fetch(`${HTTP}/history`);
    return res.ok ? await res.json() : [];
  } catch {
    return [];
  }
}

function Row({ version, onOpen, onDelete }: {
  version: Version;
  onOpen: () => void;
  onDelete: () => void;
}) {
  return (
    <div className="group rounded px-2 py-1 hover:bg-zinc-800">
      <div className="flex items-center gap-1.5">
        <span className={`h-2 w-2 shrink-0 rounded-full ${DOT[version.status]}`} />
        <button onClick={onOpen} className="min-w-0 flex-1 truncate text-left text-[11px]">
          {stamp(version.created)}
        </button>
        {/* 가중치가 그래프와 쌍으로 남아 있는가. 없으면 1에폭도 못 돌고 끝난 런이다. */}
        <span className="shrink-0 text-[9px] text-zinc-600" title="가중치 저장됨">
          {version.has_weights ? "●pt" : ""}
        </span>
        <button
          onClick={onDelete}
          title="그래프와 가중치를 함께 삭제"
          className="shrink-0 px-0.5 text-[10px] text-zinc-600 opacity-0 group-hover:opacity-100 hover:text-red-400"
        >
          ✕
        </button>
      </div>
      <div className="truncate pl-3.5 font-mono text-[9px] text-zinc-500">
        {version.error ?? result(version) ?? ""}
      </div>
    </div>
  );
}

export default function HistoryPanel() {
  const [versions, setVersions] = useState<Version[]>([]);
  const { fitView } = useReactFlow();
  // 런이 시작/끝날 때만 목록이 바뀐다. metric으로는 안 바뀐다 (status만 디스크에 쓴다).
  // `connected`가 같이 들어가는 이유: Tauri 셸은 sidecar보다 먼저 뜬다. 첫 fetch는
  // 거부당하고, WS가 붙는 순간이 "이제 서버가 있다"는 유일한 신호다.
  const runKey = useRunStore((s) => `${s.connected}:${s.run?.id}:${s.run?.status}`);

  useEffect(() => {
    // 늦게 온 응답이 새 목록을 덮지 않게 한다. 런이 끝나는 순간 두 번 겹쳐 뜰 수 있다.
    let alive = true;
    void fetchVersions().then((v) => alive && setVersions(v));
    return () => {
      alive = false;
    };
  }, [runKey]);

  const open = async (v: Version) => {
    if (!v.graph) return setError(`버전 ${v.id}에 그래프가 없다.`);
    try {
      loadGraph(v.graph);
      setError(null);
      await fitView();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const remove = async (v: Version) => {
    const res = await fetch(`${HTTP}/history/${v.id}`, { method: "DELETE" });
    if (!res.ok) setError((await res.json()).detail ?? "삭제 실패");
    setVersions(await fetchVersions());
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="mt-3 mb-1 flex items-center gap-1 px-2 text-[10px] tracking-wider text-zinc-500 uppercase">
        히스토리
        <span className="text-zinc-600 normal-case">({versions.length})</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {versions.length === 0 ? (
          <div className="px-2 text-[10px] text-zinc-600">학습을 돌리면 버전이 쌓인다.</div>
        ) : (
          versions.map((v) => (
            <Row key={v.id} version={v} onOpen={() => open(v)} onDelete={() => remove(v)} />
          ))
        )}
      </div>
    </div>
  );
}
