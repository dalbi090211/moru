import { create } from "zustand";
import type { Command } from "../graph/commands.ts";
import { toGraph, useGraphStore } from "../graph/graphStore.ts";
import { inferShapes } from "../graph/shapes.ts";
import { detail, post } from "../sidecar.ts";

/**
 * 채팅 세션. **zundo를 걸지 않는다** — 대화가 히스토리에 섞이면 Ctrl+Z에 대화가 되감긴다.
 *
 * AI가 뱉는 건 PyTorch 코드가 아니라 command JSON이고, 그걸 사람이 GUI로 편집할 때와
 * 똑같은 `run(...cmds)`에 태운다. 그래서 검증·undo·히스토리가 전부 공짜로 따라온다
 * (CLAUDE.md 1번). 한 번의 AI 편집 = Ctrl+Z 한 칸.
 */

export type Turn = { role: "user" | "assistant"; content: string };

type Edit = { message: string; commands: Command[] };

type SessionStore = {
  turns: Turn[];
  /** 요청이 도는 중. 입력창을 잠근다. */
  pending: boolean;
  /** 요청 자체가 실패한 이유 (키 없음, sidecar 꺼짐 등). 대화에는 안 남긴다. */
  error: string | null;
};

export const useSessionStore = create<SessionStore>(() => ({
  turns: [],
  pending: false,
  error: null,
}));

export async function send(text: string): Promise<void> {
  const message = text.trim();
  const { turns, pending } = useSessionStore.getState();
  if (!message || pending) return;

  useSessionStore.setState({
    turns: [...turns, { role: "user", content: message }],
    pending: true,
    error: null,
  });

  // 캔버스가 이미 추론해서 화면에 그리고 있는 shape을 그대로 넘긴다.
  // 서버는 다시 계산하지 않는다 — AI를 부르는 순간은 대개 그래프가 깨져 있을 때다.
  const { shapes, errors } = inferShapes(useGraphStore.getState());
  const [ok, body] = await post("/ai/edit", {
    graph: toGraph(),
    shapes: Object.fromEntries(shapes),
    errors: Object.fromEntries(errors),
    history: turns, // 방금 넣은 message는 따로 간다
    message,
  });

  if (!ok) {
    useSessionStore.setState({ pending: false, error: detail(body) });
    return;
  }

  const { message: reply, commands } = body as Edit;
  // 편집 전부가 한 트랜잭션. 하나라도 거부되면 immer가 통째로 버린다.
  const applied = commands.length === 0 || useGraphStore.getState().run(...commands);
  const note = applied
    ? reply
    : `${reply}\n\n적용은 거부됐다: ${useGraphStore.getState().error}`;

  useSessionStore.setState((s) => ({
    turns: [...s.turns, { role: "assistant", content: note }],
    pending: false,
  }));
}

export const clearSession = () => useSessionStore.setState({ turns: [], error: null });
