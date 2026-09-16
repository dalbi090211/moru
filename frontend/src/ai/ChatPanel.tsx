import { useEffect, useRef, useState } from "react";
import { apply, clear, send, useSessionStore, type Message, type Proposal } from "./sessionStore";
import { useGraphStore } from "../graph/graphStore";

/**
 * 채팅 패널. AI는 PyTorch 코드가 아니라 command를 뱉고, 여기서는 그걸 **보여주기만** 한다.
 * 적용은 사람이 누를 때 일어난다 — 애매한 요청이면 후보가 2~3개 온다 (CLAUDE.md 9번).
 *
 * ponytail: dockview 없이 그냥 네 번째 열. 창을 나누고 싶어지면 그때 6번을 제대로 한다.
 */

const BTN = "rounded border border-zinc-700 bg-zinc-900 px-2 py-1 hover:bg-zinc-800 disabled:opacity-40";

function ProposalCard({ proposal, applied, onApply }: {
  proposal: Proposal;
  applied: boolean;
  onApply: () => void;
}) {
  return (
    <div className="mt-1.5 rounded border border-zinc-700 bg-zinc-900/60 p-2">
      <div className="text-[11px] font-semibold text-zinc-200">{proposal.label}</div>
      <div className="mt-0.5 text-[11px] text-zinc-400">{proposal.reason}</div>
      <details className="mt-1">
        <summary className="cursor-pointer text-[10px] text-zinc-500">
          command {proposal.commands.length}개
        </summary>
        <pre className="mt-1 overflow-x-auto rounded bg-zinc-950 p-1.5 font-mono text-[10px] text-zinc-400">
          {proposal.commands.map((c) => JSON.stringify(c)).join("\n")}
        </pre>
      </details>
      <button className={`${BTN} mt-1.5 w-full text-[11px]`} onClick={onApply} disabled={applied}>
        {applied ? "적용됨" : "적용"}
      </button>
    </div>
  );
}

function Bubble({ message, index }: { message: Message; index: number }) {
  const mine = message.role === "user";
  return (
    <div className={`mb-2 ${mine ? "pl-6" : "pr-2"}`}>
      <div
        className={`rounded px-2 py-1.5 text-xs whitespace-pre-wrap ${
          mine ? "bg-zinc-800 text-zinc-100" : "text-zinc-300"
        }`}
      >
        {message.content}
      </div>
      {message.proposals?.map((p, i) => (
        <ProposalCard
          key={i}
          proposal={p}
          applied={message.applied === i}
          onApply={() => apply(index, i)}
        />
      ))}
    </div>
  );
}

export default function ChatPanel() {
  const { messages, pending, error } = useSessionStore();
  // 후보가 거부되면 이유는 graphStore가 들고 있다 (shape 불일치, 사이클, 중복 id...).
  const graphError = useGraphStore((s) => s.error);
  const [draft, setDraft] = useState("");
  const tail = useRef<HTMLDivElement>(null);

  // 블록 본문이어야 한다. 식 본문으로 쓰면 scrollIntoView의 반환값이 정리 함수로 넘어간다.
  useEffect(() => {
    tail.current?.scrollIntoView({ block: "end" });
  }, [messages, pending]);

  const submit = () => {
    send(draft);
    setDraft("");
  };

  return (
    <aside className="flex w-80 shrink-0 flex-col border-l border-zinc-800">
      <div className="flex items-center justify-between border-b border-zinc-800 px-2 py-1">
        <span className="text-[10px] tracking-wider text-zinc-500 uppercase">채팅</span>
        <button className="text-[10px] text-zinc-500 hover:text-zinc-300" onClick={clear}>
          비우기
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {messages.length === 0 && (
          <p className="text-xs text-zinc-600">
            그래프를 말로 고친다. "conv 2개 넣어줘", "출력 10으로", "정확도 올리려면?"
          </p>
        )}
        {messages.map((m, i) => (
          <Bubble key={i} message={m} index={i} />
        ))}
        {pending && <div className="text-xs text-zinc-500">생각 중…</div>}
        {error && <div className="text-xs text-red-400">{error}</div>}
        {graphError && <div className="text-xs text-red-400">{graphError}</div>}
        <div ref={tail} />
      </div>

      <div className="border-t border-zinc-800 p-2">
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          // Enter로 보내고 Shift+Enter로 줄바꿈. 캔버스의 Delete 단축키로 새지 않게 막는다.
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
          rows={3}
          placeholder="여기 conv 2개 넣어줘"
          className="w-full resize-none rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs outline-none focus:border-amber-400"
        />
        <button className={`${BTN} mt-1 w-full text-xs`} onClick={submit} disabled={pending || !draft.trim()}>
          보내기
        </button>
      </div>
    </aside>
  );
}
