import { useEffect, useMemo, useRef } from "react";
import {
  Background,
  BaseEdge,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  getBezierPath,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStore,
  type Edge as RFEdge,
  type EdgeProps,
  type Node as RFNode,
  type NodeProps,
} from "@xyflow/react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { GAP_X, human, type StructNode, type ViewNode } from "./structure";
import {
  backToLive,
  enter,
  loadLive,
  openHub,
  openModelFiles,
  points,
  pointsRevision,
  poll,
  select,
  useStructureStore,
} from "./structureStore";

/** 모델 구조 보기. 더블클릭으로 상자 안에 들어가고, 위쪽 경로로 나온다. 편집은 없다. */
export default function StructureView() {
  useEffect(() => {
    void loadLive().then(poll);
    const timer = setInterval(() => void loadLive().then(poll), 2000);
    return () => clearInterval(timer);
  }, []);
  const index = useStructureStore((s) => s.index);

  if (!index)
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <OpenBar />
        <div className="grid flex-1 place-items-center p-6 text-center text-sm text-zinc-500">
          허깅페이스 모델 이름을 넣거나, config.json · .safetensors 파일을 연다.
        </div>
      </div>
    );
  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <OpenBar />
        <Trail />
        <div className="min-h-0 flex-1">
          <ReactFlowProvider>
            <Flow />
          </ReactFlowProvider>
        </div>
        <TrainingBar />
      </div>
      <Details />
    </div>
  );
}

const BTN = "rounded border border-zinc-700 bg-zinc-900 px-2 py-1 hover:bg-zinc-800 disabled:opacity-50";

/** 다른 모델 열기. 파일은 셸에서도 webview의 파일 선택을 쓴다 — 경로가 아니라 내용만 필요하다. */
function OpenBar() {
  const busy = useStructureStore((s) => s.busy);
  const error = useStructureStore((s) => s.error);
  const other = useStructureStore((s) => s.index !== null && !s.live);
  return (
    <form
      className="flex shrink-0 flex-wrap items-center gap-2 border-b border-zinc-800 px-2 py-1.5 text-xs"
      onSubmit={(e) => {
        e.preventDefault();
        const name = String(new FormData(e.currentTarget).get("name") ?? "").trim();
        if (name) void openHub({ name });
      }}
    >
      <input
        name="name"
        aria-label="허깅페이스 모델 이름"
        placeholder="허깅페이스 모델 이름 (예: Qwen/Qwen3-0.6B)"
        spellCheck={false}
        className="w-72 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 font-mono outline-none focus:border-amber-400"
      />
      <button className={BTN} disabled={busy}>
        {busy ? "구조를 뽑는 중" : "구조 보기"}
      </button>
      <label className={`${BTN} cursor-pointer`}>
        모델 파일 열기
        <input
          type="file"
          accept=".json,.safetensors"
          multiple
          className="hidden"
          onChange={(e) => {
            const files = [...(e.target.files ?? [])];
            e.target.value = ""; // 같은 파일을 다시 열 수 있게
            void openModelFiles(files);
          }}
        />
      </label>
      {other && (
        <button type="button" className={BTN} onClick={backToLive}>
          닫기
        </button>
      )}
      {error && (
        <span className="text-amber-400" role="alert">
          {error}
        </span>
      )}
    </form>
  );
}

function Trail() {
  const index = useStructureStore((s) => s.index)!;
  const focus = useStructureStore((s) => s.focus);
  const { name, checkpoint_step, note } = index.graph;
  const link = "rounded px-1.5 py-0.5 hover:bg-zinc-800";
  return (
    <nav className="flex shrink-0 flex-wrap items-center gap-1 border-b border-zinc-800 px-2 py-1.5 text-xs" aria-label="현재 위치">
      <button className={link} onClick={() => enter(null)}>
        {name ?? "모델"}
      </button>
      {index.path(focus).map((id) => (
        <span key={id} className="flex items-center gap-1">
          <span className="text-zinc-600">/</span>
          <button className={`${link} ${id === focus ? "text-amber-300" : ""}`} onClick={() => enter(id)}>
            {index.byId.get(id)?.label}
          </button>
        </span>
      ))}
      <span className="ml-auto text-zinc-500">
        {note && `${note} · `}
        {checkpoint_step !== undefined && `${checkpoint_step.toLocaleString()}스텝 체크포인트와 구조 일치 · `}
        더블클릭하면 안으로 들어간다
      </span>
    </nav>
  );
}

const accent = (n: StructNode): string => {
  if (n.kind === "input") return "bg-emerald-700";
  if (n.kind === "output") return "bg-rose-700";
  if (n.trainable === false && (n.params ?? 0) > 0) return "bg-zinc-600";
  if (!n.leaf) return "bg-violet-700";
  const cls = n.cls ?? "";
  if (cls.includes("Conv")) return "bg-indigo-700";
  if (cls.includes("Linear") || cls.includes("Embedding")) return "bg-sky-700";
  return "bg-zinc-700";
};

type Data = { view: ViewNode };

function StructBox({ data, selected }: NodeProps<RFNode<Data>>) {
  const { node: n, children, ghost } = data.view;
  // 실시간 값은 손실 노드만 본다. 나머지는 폴링이 와도 다시 안 그린다.
  const value = useStructureStore((s) => (n.metric ? s.progress?.last?.[n.metric] : undefined));
  const border = selected ? "border-amber-400" : ghost ? "border-dashed border-zinc-600" : "border-zinc-700";
  return (
    <div className={`w-56 rounded-md border bg-zinc-900 text-zinc-100 ${border} ${ghost ? "opacity-60" : ""}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} className="!bg-zinc-500" />
      <div className={`flex items-center justify-between gap-2 rounded-t px-2.5 py-1 text-xs font-semibold ${accent(n)}`}>
        <span className="truncate" title={n.id}>{n.label}</span>
        {children > 0 && <span className="shrink-0 font-normal opacity-80">안에 {children}개</span>}
      </div>
      <div className="px-2.5 py-1.5 text-[11px]">
        {n.desc ? (
          <div className="line-clamp-2 text-zinc-300">{n.desc}</div>
        ) : (
          <div className="truncate text-zinc-400">{n.cls ?? (ghost ? "바깥 노드" : "")}</div>
        )}
        <div className="mt-1 flex justify-between gap-2 font-mono text-[10px] text-zinc-500">
          <span>{n.out_shape ? `[${n.out_shape.join(", ")}]` : ""}</span>
          <span>{n.params ? human(n.params) : ""}</span>
        </div>
        {n.metric && (
          <div className="font-mono text-sm text-amber-300">{value === undefined ? "-" : value.toFixed(3)}</div>
        )}
      </div>
      <Handle type="source" position={Position.Right} isConnectable={false} className="!bg-zinc-500" />
    </div>
  );
}

const nodeTypes = { struct: StructBox };

/** 층을 건너뛰는 선(residual). 같은 높이면 사이의 노드 뒤에 가려지므로 위로 넘긴다. */
function SkipEdge(p: EdgeProps) {
  const { sourceX: x1, sourceY: y1, targetX: x2, targetY: y2 } = p;
  const lift = Math.min(90 + Math.abs(x2 - x1) * 0.08, 260);
  const top = Math.min(y1, y2) - lift;
  const path =
    Math.abs(y1 - y2) < 60 ? `M${x1},${y1} C${x1 + 70},${top} ${x2 - 70},${top} ${x2},${y2}` : getBezierPath(p)[0];
  return <BaseEdge id={p.id} path={path} markerEnd={p.markerEnd} style={p.style} />;
}

const edgeTypes = { skip: SkipEdge };
/** StructBox의 w-56과 대략의 높이. */
const BOX_W = 224;
const BOX_H = 100;

function Flow() {
  const index = useStructureStore((s) => s.index)!;
  const focus = useStructureStore((s) => s.focus);
  const selected = useStructureStore((s) => s.selected);
  const view = useMemo(() => index.view(focus), [index, focus]);

  const nodes = useMemo(
    () =>
      view.nodes.map(
        (v): RFNode<Data> => ({
          id: v.node.id,
          type: "struct",
          position: { x: v.x, y: v.y },
          // 실측 크기를 되돌려 받지 않는(onNodesChange 없는) 캔버스라, 이게 없으면
          // 미니맵이 빈칸으로 나온다.
          initialWidth: BOX_W,
          initialHeight: BOX_H,
          data: { view: v },
          selected: v.node.id === selected,
        }),
      ),
    [view, selected],
  );
  const edges = useMemo(
    () =>
      view.edges.map((e): RFEdge => {
        const hot = e.src === selected || e.dst === selected;
        const color = hot ? "#fbbf24" : e.skip ? "#52525b" : "#71717a";
        return {
          id: `${e.src}->${e.dst}`,
          source: e.src,
          target: e.dst,
          type: e.skip ? "skip" : "default",
          zIndex: hot ? 1 : 0,
          markerEnd: { type: MarkerType.ArrowClosed, color },
          style: { stroke: color, strokeDasharray: e.skip ? "4 4" : undefined },
        };
      }),
    [view, selected],
  );

  // 상자를 옮기거나 창 크기가 바뀌면 화면을 맞춘다. 긴 체인은 전부 넣으면 글자가 안
  // 보이므로 앞쪽부터. fitView가 아니라 fitBounds인 이유: fitView는 다음 프레임을
  // 기다려서 가려진 창에서는 안 돈다. 자리는 우리가 정했으니 잴 필요도 없다.
  const { fitBounds } = useReactFlow();
  const width = useStore((s) => s.width);
  const height = useStore((s) => s.height);
  useEffect(() => {
    if (!width || !height || view.nodes.length === 0) return;
    const near = view.ranks > 7 ? view.nodes.filter((n) => n.x < 5 * GAP_X) : view.nodes;
    const [xs, ys] = [near.map((n) => n.x), near.map((n) => n.y)];
    const [x, y] = [Math.min(...xs), Math.min(...ys)];
    void fitBounds(
      { x, y, width: Math.max(...xs) - x + BOX_W, height: Math.max(...ys) - y + BOX_H },
      { padding: 0.06 },
    );
  }, [view, width, height, fitBounds]);

  const open = (id: string) => {
    const v = view.nodes.find((n) => n.node.id === id);
    if (!v) return;
    // 유령은 그게 실제로 사는 층으로 데려간다
    if (v.ghost) enter(v.node.parent, id);
    else if (v.children > 0) enter(id);
  };

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodeClick={(_e, n) => select(n.id)}
      onNodeDoubleClick={(_e, n) => open(n.id)}
      onPaneClick={() => select(null)}
      nodesDraggable={false}
      nodesConnectable={false}
      deleteKeyCode={null}
      zoomOnDoubleClick={false}
      minZoom={0.1}
      maxZoom={1.25}
      colorMode="dark"
    >
      <Background />
      <Controls showInteractive={false} />
      {view.ranks > 7 && <MiniMap pannable zoomable />}
    </ReactFlow>
  );
}

const STATUS: Record<string, string> = {
  training: "학습 중",
  stalled: "멈춘 것 같음",
  complete: "학습 완료",
  stopped: "중단됨",
  failed: "실패",
};

function TrainingBar() {
  const progress = useStructureStore((s) => s.progress);
  const live = useStructureStore((s) => s.live);
  const error = useStructureStore((s) => s.error);
  if (!live) return null;
  if (!progress?.last)
    return <div className="shrink-0 border-t border-zinc-800 px-3 py-2 text-xs text-zinc-500">{error ?? "학습 기록이 없다"}</div>;

  const { last, start_step: start, stop_step: stop, status } = progress;
  const known = typeof start === "number" && typeof stop === "number" && stop > start;
  const done = known ? Math.min(1, (last.step - start) / (stop - start)) : null;
  const pace = known && last.step > start && last.elapsed_seconds ? last.elapsed_seconds / (last.step - start) : null;
  const left = pace && known && status === "training" ? (pace * (stop - last.step)) / 60 : null;
  return (
    <section className="flex h-48 shrink-0 gap-4 border-t border-zinc-800 p-3 text-xs" aria-label="학습 진행">
      <div className="w-60 shrink-0">
        <div className={status === "training" ? "text-emerald-400" : status === "complete" ? "text-zinc-300" : "text-amber-400"}>
          {STATUS[status] ?? status}
        </div>
        <div className="mt-1 font-mono text-base">
          {last.step.toLocaleString()}
          {known && <span className="text-xs text-zinc-500"> / {stop.toLocaleString()}</span>}
        </div>
        {done !== null && (
          <div className="mt-1.5 h-1.5 rounded bg-zinc-800" role="progressbar" aria-valuenow={Math.round(done * 100)}>
            <div className="h-full rounded bg-emerald-500" style={{ width: `${done * 100}%` }} />
          </div>
        )}
        <div className="mt-2 text-zinc-500">
          {pace && `${pace.toFixed(2)}초/스텝`}
          {left !== null && ` · 약 ${left >= 60 ? `${Math.floor(left / 60)}시간 ` : ""}${Math.round(left % 60)}분 남음`}
        </div>
        <div className="mt-0.5 truncate text-zinc-600" title={progress.run}>{progress.run}</div>
      </div>
      <MelChart />
    </section>
  );
}

const STROKE = "#71717a";
const GRID = { stroke: "#27272a", width: 1 };

/** 기록값은 배치 하나짜리라 크게 튄다. 굵은 선은 최근 30개 평균이다. */
function smooth(ys: number[], window = 30): number[] {
  let sum = 0;
  return ys.map((y, i) => {
    sum += y - (i >= window ? ys[i - window] : 0);
    return sum / Math.min(i + 1, window);
  });
}

function MelChart() {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const plot = new uPlot(
      {
        width: el.clientWidth,
        height: el.clientHeight,
        legend: { show: false },
        scales: { x: { time: false } },
        axes: [
          { stroke: STROKE, grid: GRID, ticks: GRID },
          { stroke: STROKE, grid: GRID, ticks: GRID },
        ],
        series: [
          {},
          { label: "mel", stroke: "#52525b", width: 1, points: { show: false } },
          { label: "평균", stroke: "#fbbf24", width: 2, points: { show: false } },
        ],
      },
      [[], [], []],
      el,
    );
    const ro = new ResizeObserver(() => plot.setSize({ width: el.clientWidth, height: el.clientHeight }));
    ro.observe(el);
    let seen = -1;
    const draw = () => {
      if (pointsRevision() === seen) return;
      seen = pointsRevision();
      plot.setData([points[0], points[1], smooth(points[1])]);
    };
    draw();
    const timer = setInterval(draw, 500);
    return () => {
      clearInterval(timer);
      ro.disconnect();
      plot.destroy();
    };
  }, []);
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="text-zinc-500">mel 손실 · 노란 선은 최근 300스텝 평균</div>
      <div ref={host} className="min-h-0 flex-1" />
    </div>
  );
}

const shapeText = (s?: number[] | null) => (s ? `[${s.join(", ")}]` : "-");

function Details() {
  const index = useStructureStore((s) => s.index)!;
  const focus = useStructureStore((s) => s.focus);
  const selected = useStructureStore((s) => s.selected);
  const n = index.byId.get(selected ?? focus ?? "");
  if (!n)
    return (
      <aside className="w-72 shrink-0 border-l border-zinc-800 p-3 text-xs text-zinc-500">
        노드를 누르면 여기에 자세한 값이 나온다.
      </aside>
    );
  const rows: [string, string][] = [["종류", n.cls ?? (n.kind === "input" ? "입력" : "손실")]];
  if (n.kind === "module") {
    rows.push(["파라미터", (n.params ?? 0).toLocaleString()]);
    if (n.params && n.trainable !== undefined) rows.push(["학습", n.trainable ? "학습 대상" : "고정"]);
    if (n.calls !== undefined && n.calls !== 1) rows.push(["한 번에 호출", `${n.calls}회`]);
    if (n.in_shape) rows.push(["입력 shape", shapeText(n.in_shape)]);
  }
  if (n.kind !== "output" && n.out_shape) rows.push(["출력 shape", shapeText(n.out_shape)]);
  for (const [k, v] of Object.entries(n.detail ?? {})) rows.push([k, Array.isArray(v) ? v.join(", ") : String(v)]);
  const inner = n.leaf || n.kind !== "module" ? 0 : (index.children.get(n.id)?.length ?? 0);
  return (
    <aside className="w-72 shrink-0 overflow-y-auto border-l border-zinc-800 p-3 text-xs">
      <div className="text-sm font-semibold">{n.label}</div>
      <div className="font-mono text-[10px] break-all text-zinc-500">{n.id}</div>
      {n.desc && <p className="mt-2 text-zinc-300">{n.desc}</p>}
      <dl className="mt-3">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3 border-b border-zinc-900 py-1">
            <dt className="text-zinc-500">{k}</dt>
            <dd className="text-right font-mono break-all">{v}</dd>
          </div>
        ))}
      </dl>
      {inner > 0 && n.id !== focus && (
        <button
          className="mt-3 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1.5 hover:bg-zinc-800"
          onClick={() => enter(n.id)}
        >
          안으로 들어가기 ({inner}개)
        </button>
      )}
    </aside>
  );
}
