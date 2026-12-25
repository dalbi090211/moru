import { useEffect } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import Canvas from "./Canvas";
import { Inspector, NodeLibrary, Toolbar } from "./panels";
import { graphTemporal } from "./graph/graphStore";
import LossChart from "./run/LossChart";
import ChatPanel from "./ai/ChatPanel";
import { connect } from "./run/runStore";
import StructureView from "./structure/StructureView";
import { useStructureStore } from "./structure/structureStore";

/**
 * 셸. 캔버스와 패널이 전부 ReactFlowProvider 안에 있어야 한다 —
 * 툴바가 파일을 열고 나서 fitView를 부르고, 패널이 화면 좌표를 캔버스 좌표로 바꾼다.
 */
export default function App() {
  // sidecar 구독. 런은 서버가 들고 있으므로 새로고침해도 학습은 계속 돈다.
  useEffect(connect, []);
  const structure = useStructureStore((s) => s.open);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z") return;
      e.preventDefault();
      if (useStructureStore.getState().open) return; // 안 보이는 캔버스를 되감지 않는다
      if (e.shiftKey) graphTemporal().redo();
      else graphTemporal().undo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <ReactFlowProvider>
      <div className="flex h-screen w-screen flex-col bg-zinc-950 text-zinc-100">
        <Toolbar />
        {structure ? (
          <StructureView />
        ) : (
          <div className="flex min-h-0 flex-1">
            <NodeLibrary />
            <div className="flex min-w-0 flex-1 flex-col">
              <Canvas />
              <LossChart />
            </div>
            <Inspector />
            <ChatPanel />
          </div>
        )}
      </div>
    </ReactFlowProvider>
  );
}
