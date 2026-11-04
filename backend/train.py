"""학습 루프. CLI(`python train.py <graph.json>`)와 서버가 같은 `train()`을 쓴다.

루프를 여기 한 벌만 두는 게 요점이다. 서버가 자기 루프를 따로 가지면
CLI에서 되는 게 UI에서 안 되는 날이 온다.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import torch
from pydantic import ValidationError
from torch.utils.data import DataLoader
from torchvision import datasets, transforms

from compile import GraphError, build_training, compile_graph
from schema import DatasetNode, Graph

DATA_ROOT = Path(__file__).resolve().parent.parent / "data"

# 이벤트는 그냥 dict다. WS로 그대로 나가고 프론트가 type으로 가른다.
#   {"type": "start",  device, epochs, steps_per_epoch, params, shapes}
#   {"type": "metric", step, epoch, loss}        스텝마다
#   {"type": "metric", step, epoch, acc}         에폭 끝
# pydantic 모델로 안 만든다 — 스키마가 붙는 건 그래프뿐이고 metric은 흘러가는 값이다.
Event = dict
Emit = Callable[[Event], None]


def load_mnist(batch_size: int) -> tuple[DataLoader, DataLoader]:
    tf = transforms.Compose(
        [transforms.ToTensor(), transforms.Normalize((0.1307,), (0.3081,))]
    )
    kw = dict(root=DATA_ROOT, download=True, transform=tf)
    # ponytail: num_workers=0. Windows에서 spawn 비용이 CPU MNIST 이득보다 크다.
    return (
        DataLoader(datasets.MNIST(train=True, **kw), batch_size=batch_size, shuffle=True),
        DataLoader(datasets.MNIST(train=False, **kw), batch_size=512),
    )


@torch.no_grad()
def accuracy(model, loader, device) -> float:
    model.eval()
    correct = total = 0
    for x, y in loader:
        pred = model(x.to(device)).argmax(1).cpu()
        correct += (pred == y).sum().item()
        total += len(y)
    model.train()
    return correct / total


def train(
    g: Graph,
    on_event: Emit = lambda _ev: None,
    should_stop: Callable[[], bool] = lambda: False,
    ckpt: Path | None = None,
) -> None:
    """그래프를 컴파일해서 학습시킨다. 컴파일 오류는 그대로 올려보낸다.

    `on_event`는 부른 쪽 스레드에서 동기로 불린다 — 받는 쪽이 오래 잡으면 학습이 느려진다.
    서버는 여기서 큐에 넣기만 하고 바로 돌려준다.
    `should_stop`은 스텝 경계에서만 본다. 중단은 배치 하나 늦게 먹힌다.

    `ckpt`가 있으면 에폭 끝마다 state_dict를 덮어쓴다. 그래프는 부른 쪽이
    같은 폴더에 이미 저장해뒀다 (`history.py`) — 가중치만 짝을 맞춰 넣는다.
    """
    model, shapes = compile_graph(g)
    loss_fn, optimizer, cfg = build_training(g, model, shapes)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    source = next((n for n in g.nodes if isinstance(n, DatasetNode)), None)
    if source is None:
        train_loader, test_loader = load_mnist(cfg.batch_size)
    else:
        from data import load_dataset
        train_loader, test_loader = load_dataset(source, cfg.batch_size)

    on_event({
        "type": "start",
        "dataset": source.kind if source else cfg.dataset,
        "device": device,
        "epochs": cfg.epochs,
        "steps_per_epoch": len(train_loader),
        "params": sum(p.numel() for p in model.parameters()),
        "shapes": {nid: list(s) for nid, s in shapes.items()},
    })

    step = 0
    for epoch in range(1, cfg.epochs + 1):
        for x, y in train_loader:
            if should_stop():
                return
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            loss = loss_fn(model(x), y)
            loss.backward()
            optimizer.step()
            step += 1
            on_event({"type": "metric", "step": step, "epoch": epoch, "loss": loss.item()})
        on_event({
            "type": "metric",
            "step": step,
            "epoch": epoch,
            "acc": accuracy(model, test_loader, device),
        })
        if ckpt is not None:
            # ponytail: 학습 스레드에서 동기로 쓴다. MNIST급은 수 ms라 신경 쓸 게 없고,
            # 모델이 커져서 에폭 경계가 눈에 보이면 별 스레드로 뺀다.
            # 에폭 경계에서만 저장한다 — 중단/크래시는 마지막 에폭 가중치가 남는다.
            torch.save(model.state_dict(), ckpt)


def _cli_printer() -> Emit:
    """스텝마다 찍으면 콘솔이 안 보인다. 100스텝 평균만 낸다."""
    window: list[float] = []

    def emit(ev: Event) -> None:
        if ev["type"] == "start":
            print(f"{ev['dataset']} / {ev['device']} / epochs={ev['epochs']} "
                  f"steps={ev['steps_per_epoch']} params={ev['params']:,}")
        elif "acc" in ev:
            print(f"epoch {ev['epoch']} 끝. test accuracy {ev['acc']:.4f}")
        else:
            window.append(ev["loss"])
            if len(window) == 100:
                print(f"  epoch {ev['epoch']} [{ev['step']}] loss {sum(window) / 100:.4f}")
                window.clear()

    return emit


def main() -> int:
    ap = argparse.ArgumentParser(description="그래프 JSON을 컴파일해서 학습")
    ap.add_argument("graph", type=Path)
    ap.add_argument("--check", action="store_true", help="컴파일과 shape 추론만 하고 끝")
    args = ap.parse_args()

    try:
        g = Graph.model_validate_json(args.graph.read_text(encoding="utf-8"))
        model, shapes = compile_graph(g)
        build_training(g, model, shapes)
    except (GraphError, ValidationError) as e:
        print(f"그래프 오류:\n{e}", file=sys.stderr)
        return 1

    for nid, _, _ in model.plan:
        print(f"  {nid:<12} {g.node(nid).type:<10} -> {tuple(shapes[nid])}")
    print(f"  파라미터 {sum(p.numel() for p in model.parameters()):,}개")
    if args.check:
        return 0

    train(g, _cli_printer())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
