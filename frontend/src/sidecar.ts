/**
 * sidecar 주소와 POST 헬퍼. 포트를 아는 곳이 여기 하나다.
 * Tauri 셸(11번)이 붙으면 프로세스를 띄우고 포트를 알려주는 것도 여기로 들어온다.
 */

export const HTTP = "http://127.0.0.1:8765";
export const WS = "ws://127.0.0.1:8765/ws";

const UNREACHABLE = "sidecar에 못 붙었다. uvicorn server:app --port 8765";

/** [성공?, 본문]. 서버가 안 떠 있어도 던지지 않는다 — 부른 쪽이 화면에 띄운다. */
export async function post(path: string, body?: unknown): Promise<[boolean, unknown]> {
  try {
    const res = await fetch(HTTP + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? "" : JSON.stringify(body),
    });
    return [res.ok, await res.json()];
  } catch {
    return [false, { detail: UNREACHABLE }];
  }
}

/** FastAPI의 detail. pydantic 검증 실패면 문자열이 아니라 배열로 온다. */
export const detail = (body: unknown): string => {
  const d = (body as { detail?: unknown }).detail;
  return typeof d === "string" ? d : JSON.stringify(d);
};
