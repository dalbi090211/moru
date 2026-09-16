import { useEffect, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { revision, series, startRun, stopRun, useDrifted, useRunStore } from "./runStore";

/**
 * loss 곡선. **차트는 React 렌더 사이클 밖에 있다** (CLAUDE.md 7번).
 * metric은 스토어를 거치지 않고 series 버퍼에 쌓이고, 여기 rAF가 uPlot에 직접 넣는다.
 * 진행 표시(step 120/938)도 같은 이유로 textContent를 직접 쓴다.
 *
 * C++로 치면: 렌더 스레드가 매 프레임 버퍼를 읽는 구조. 데이터가 들어올 때마다
 * 위젯 트리를 다시 만드는 게 아니다.
 */

const STROKE = "#71717a";
const GRID = { stroke: "#27272a", width: 1 };

const OPTS: Omit<uPlot.Options, "width" | "height"> = {
  cursor: { drag: { x: true, y: false } },
  legend: { show: false },
  scales: { x: { time: false }, acc: { range: [0, 1] } },
  axes: [
    { stroke: STROKE, grid: GRID, ticks: GRID },
    { stroke: STROKE, grid: GRID, ticks: GRID, scale: "y" },
    { stroke: "#34d399", grid: { show: false }, ticks: GRID, scale: "acc", side: 1 },
  ],
  series: [
    {},
    { label: "loss", scale: "y", stroke: "#fbbf24", width: 1 },
    { label: "acc", scale: "acc", stroke: "#34d399", width: 1, spanGaps: true, points: { show: true } },
  ],
};

export default function LossChart() {
  const host = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const plot = new uPlot(
      { ...OPTS, width: el.clientWidth, height: el.clientHeight },
      series,
      el,
    );
    const ro = new ResizeObserver(() =>
      plot.setSize({ width: el.clientWidth, height: el.clientHeight }),
    );
    ro.observe(el);

    // rAF는 차트가 떠 있는 동안 계속 돈다. 바뀐 게 없으면 즉시 빠져나가므로
    // 놀고 있을 때 비용은 사실상 0이다.
    let seen = -1;
    let raf = requestAnimationFrame(function tick() {
      raf = requestAnimationFrame(tick);
      if (revision() === seen) return;
      seen = revision();
      plot.setData(series);

      const { info } = useRunStore.getState().run ?? {};
      const [xs, loss] = series;
      const total = (info?.epochs ?? 0) * (info?.steps_per_epoch ?? 0);
      if (readout.current) {
        readout.current.textContent =
          xs.length === 0
            ? ""
            : `step ${xs.at(-1)}${total ? `/${total}` : ""}  loss ${(loss.at(-1) ?? 0).toFixed(4)}`;
      }
    });

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      plot.destroy();
    };
  }, []);

  return (
    <div className="flex h-48 shrink-0 flex-col border-t border-zinc-800">
      <div className="flex items-center gap-2 px-2 py-1 text-xs">
        <RunControls />
        <span ref={readout} className="font-mono text-[11px] text-zinc-400" />
      </div>
      <div ref={host} className="min-h-0 flex-1" />
    </div>
  );
}

const BTN = "rounded border border-zinc-700 bg-zinc-900 px-2 py-1 hover:bg-zinc-800 disabled:opacity-40";

/** 여기만 React 상태를 본다 — 런 시작/끝에만 바뀐다. */
function RunControls() {
  const { connected, run, error } = useRunStore();
  const running = run?.status === "running";
  // 학습 중 편집은 막지 않는다. 대신 화면의 곡선이 지금 캔버스가 아니라는 걸 말해준다.
  const drifted = useDrifted();

  return (
    <>
      <button className={BTN} onClick={running ? stopRun : startRun} disabled={!connected}>
        {running ? "중단" : "학습"}
      </button>
      <span className={connected ? "text-zinc-500" : "text-amber-500"}>
        {!connected
          ? "sidecar 끊김"
          : run
            ? `${run.status}${run.info.device ? ` · ${run.info.device}` : ""}${
                run.info.params ? ` · ${run.info.params.toLocaleString()} params` : ""
              }`
            : "대기"}
      </span>
      {drifted && (
        <span
          className="shrink-0 rounded border border-amber-600/50 px-1.5 py-0.5 text-[10px] text-amber-400"
          title="런은 시작 시점 그래프로 끝까지 간다. 편집은 다음 런부터 반영된다."
        >
          그래프 편집됨 · 이 런에는 반영 안 됨
        </span>
      )}
      {(error ?? run?.error) && (
        <span className="truncate text-red-400">{error ?? run?.error}</span>
      )}
    </>
  );
}
