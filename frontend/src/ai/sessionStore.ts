import { create } from "zustand";
import { toGraph, useGraphStore } from "../graph/graphStore.ts";
import type { Command } from "../types.gen.ts";

/**
 * 채팅 세션. **zundo를 걸지 않는다** — 대화가 히스토리에 섞이면
 * Ctrl+Z에 방금 한 말이 되감긴다 (CLAUDE.md 8번).
 *
 * AI 레이어는 코어와 섞지 않는다 (CLAUDE.md 10번). 이 파일이 graphStore를 부르지만
 * 반대는 없다 — `src/ai/`를 통째로 지워도 에디터는 그대로 돈다.
 */

const HTTP = "http://127.0.0.1:8765";

/** 편집 후보. backend/ai/agent.py의 Proposal과 같은 모양이다. */
export type Proposal = {
  label: string;
  reason: string;
  commands: Command[];
};

export type Message = {
  role: "user" | "assistant";
  content: string;
  proposals?: Proposal[];
  /** 이 메시지에서 적용한 후보의 인덱스. 같은 걸 두 번 누르는 걸 막는다. */
  applied?: number;
};

type SessionStore = {
  messages: Message[];
  pending: boolean;
  error: string | null;
};

export const useSessionStore = create<SessionStore>(() => ({
  messages: [],
  pending: false,
  error: null,
}));

const set = useSessionStore.setState;

/** 모델에 같이 넘기는 지난 대화. 후보 JSON은 빼고 말만 보낸다. */
const history = (messages: Message[]) =>
  messages.slice(-10).map(({ role, content }) => ({ role, content }));

export async function send(text: string): Promise<void> {
  const message = text.trim();
  if (!message || useSessionStore.getState().pending) return;

  const prior = useSessionStore.getState().messages;
  set({ messages: [...prior, { role: "user", content: message }], pending: true, error: null });

  try {
    const res = await fetch(`${HTTP}/ai/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // 그래프는 매번 통째로 보낸다. 노드 수십 개짜리라 diff를 만들 이유가 없다.
      body: JSON.stringify({ message, graph: toGraph(), history: history(prior) }),
    });
    const body = await res.json();
    if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body));
    set((s) => ({
      messages: [...s.messages, { role: "assistant", content: body.message, proposals: body.proposals }],
    }));
  } catch (e) {
    set({ error: e instanceof Error ? e.message : String(e) });
  } finally {
    set({ pending: false });
  }
}

/**
 * 후보를 적용한다. **command를 그대로 `run`에 넘긴다** — AI 편집이 사람 조작과
 * 같은 `applyCommand`를 타야 검증·undo가 공짜로 붙는다 (CLAUDE.md 1번).
 * 여러 개를 한 번에 넘기므로 Ctrl+Z 한 번에 통째로 되돌아간다.
 */
export function apply(messageIndex: number, proposalIndex: number): void {
  const message = useSessionStore.getState().messages[messageIndex];
  const proposal = message?.proposals?.[proposalIndex];
  if (!proposal) return;

  const ok = useGraphStore.getState().run(...proposal.commands);
  set((s) => ({
    // 거부되면 graphStore.error에 이유가 뜬다. 여기서 적용됨 표시는 하지 않는다.
    messages: s.messages.map((m, i) => (i === messageIndex && ok ? { ...m, applied: proposalIndex } : m)),
  }));
}

export const clear = () => set({ messages: [], error: null });
