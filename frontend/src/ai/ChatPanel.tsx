import { useEffect, useRef, useState } from "react";
import { clearSession, send, useSessionStore } from "./sessionStore";

/**
 * 채팅 패널. 이 프로젝트의 차별점이 여기 있다 — 캔버스 위에서 대화로 구조를 고친다.
 * 편집은 전부 command로 나가므로 마음에 안 들면 Ctrl+Z 한 번이면 된다.
 *
 * ponytail: 스트리밍 없음. 요청 하나에 응답 하나, 도는 동안 입력창을 잠근다.
 */

const EXAMPLES = ["conv 한 층 더 넣어줘", "출력을 5개로 바꿔줘", "loss가 안 떨어져"];

export default function ChatPanel() {
  const { turns, pending, error } = useSessionStore();
  const [text, setText] = useState("");
  const tail = useRef<HTMLDivElement>(null);

  // 블록 본문이어야 한다. 한 줄 화살표로 쓰면 scrollIntoView의 반환값이 그대로
  // 나가서 React가 그걸 cleanup 함수로 알고 터진다.
  useEffect(() => {
    tail.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, pending]);

  const submit = () => {
    void send(text);
    setText("");
  };

  return (
    <aside className="flex w-80 shrink-0 flex-col border-l border-zinc-800">
      <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-1.5">
        <span className="text-[10px] tracking-wider text-zinc-500 uppercase">AI 편집</span>
        {turns.length > 0 && (
          <button className="text-[10px] text-zinc-500 hover:text-zinc-300" onClick={clearSession}>
            지우기
          </button>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3 text-xs">
        {turns.length === 0 && (
          <div className="space-y-1.5 text-zinc-600">
            <p>그래프를 말로 고친다. 편집은 Ctrl+Z로 되돌아간다.</p>
            {EXAMPLES.map((e) => (
              <button
                key={e}
                onClick={() => setText(e)}
                className="block w-full rounded border border-zinc-800 px-2 py-1 text-left hover:bg-zinc-900"
              >
                {e}
              </button>
            ))}
          </div>
        )}

        {turns.map((t, i) => (
          <div
            key={i}
            className={
              t.role === "user"
                ? "ml-6 rounded bg-zinc-800 px-2 py-1.5 whitespace-pre-wrap"
                : "mr-2 whitespace-pre-wrap text-zinc-300"
            }
          >
            {t.content}
          </div>
        ))}

        {pending && <div className="text-zinc-600">생각 중…</div>}
        {error && <div className="text-red-400">{error}</div>}
        <div ref={tail} />
      </div>

      <div className="border-t border-zinc-800 p-2">
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          // Enter로 보내고 Shift+Enter로 줄바꿈. 채팅에서 기대하는 동작이다.
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
          disabled={pending}
          rows={3}
          placeholder="여기 conv 2개 넣어줘"
          className="w-full resize-none rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs outline-none focus:border-amber-400 disabled:opacity-50"
        />
      </div>
    </aside>
  );
}
