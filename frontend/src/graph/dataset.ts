import type { DatasetNode } from "../types.gen.ts";
import type { Command } from "./commands.ts";
import { useGraphStore } from "./graphStore.ts";

/** Input의 id와 연결을 유지하며 데이터 소스로 교체한다. 편집은 한 트랜잭션이다. */
export function attachDataset(dataset: DatasetNode): void {
  const { nodes, edges, apply } = useGraphStore.getState();
  const sources = nodes.filter((n) => n.type === "input" || n.type === "dataset");
  if (sources.length > 1) throw new Error("Input/Dataset을 하나만 남긴 뒤 다시 놓아주세요.");
  const source = sources[0];
  const id = source?.id ?? (() => {
    let i = 1;
    while (nodes.some((n) => n.id === `dataset${i}`)) i++;
    return `dataset${i}`;
  })();
  const links = edges.filter((e) => e.src === id || e.dst === id);
  const commands: Command[] = source ? [{ op: "delete", ids: [id] }] : [];
  commands.push({ op: "add_node", node: { ...dataset, id, ui: source?.ui } });
  commands.push(...links.map(({ src, dst }): Command => ({ op: "connect", src, dst })));
  apply(...commands);
}

export async function importDataset(path: string): Promise<void> {
  const response = await fetch("http://127.0.0.1:8765/datasets/inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail ?? "데이터셋을 읽지 못했다.");
  attachDataset(result);
  useGraphStore.setState({ error: null });
}
