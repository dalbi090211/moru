import { invoke } from "@tauri-apps/api/core";
import { getCurrentWebview } from "@tauri-apps/api/webview";

/**
 * 셸이냐 브라우저냐. **브라우저 경로를 지우지 않는다** — `npm run dev`로 띄워서 고치는
 * 길이 살아 있어야 하고, 지금까지의 검증도 전부 그쪽이다.
 *
 * C++로 치면 플랫폼별 #ifdef를 한 파일에 몰아둔 것. 호출하는 쪽은 분기를 모른다.
 */

/** Tauri 셸 안에서 돌고 있는가. 셸이 webview에 주입하는 전역으로 가른다. */
export const isTauri = (): boolean => "__TAURI_INTERNALS__" in window;

type Opened = { path: string; text: string } | null;

/** 그래프 파일 하나를 연다. 취소하면 null. */
export async function openGraph(pick: () => Promise<File | null>): Promise<Opened> {
  if (!isTauri()) {
    const file = await pick();
    // 브라우저는 절대 경로를 안 준다. 파일명이 전부다 (그래서 11번이 10번보다 먼저다).
    return file && { path: file.name, text: await file.text() };
  }
  return await invoke<Opened>("open_graph");
}

/** 저장. 셸이면 네이티브 다이얼로그, 브라우저면 다운로드. 저장한 경로를 돌려준다. */
export async function saveGraph(json: string): Promise<string | null> {
  if (!isTauri()) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([json], { type: "application/json" }));
    a.download = "graph.json";
    a.click();
    URL.revokeObjectURL(a.href);
    return a.download;
  }
  return await invoke<string | null>("save_graph", { text: json });
}

/**
 * 창에 떨어진 파일. **셸에서만 울린다** — 브라우저에는 줄 경로가 없다.
 * 10번(데이터 드래그 앤 드롭)이 같은 입구를 쓴다.
 */
export function onFileDrop(handler: (paths: string[]) => void): () => void {
  if (!isTauri()) return () => {};
  // 구독 해제를 돌려준다. StrictMode가 effect를 두 번 돌려서 안 떼면 두 번 열린다.
  const unlisten = getCurrentWebview().onDragDropEvent((e) => {
    if (e.payload.type === "drop") handler(e.payload.paths);
  });
  return () => void unlisten.then((off) => off());
}

/** 경로로 읽는다. 드롭된 파일처럼 다이얼로그를 안 거친 경우에 쓴다. */
export const readGraph = (path: string): Promise<string> => invoke("read_graph", { path });
