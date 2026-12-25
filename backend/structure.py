"""밖에서 만든 PyTorch 모델의 구조를 **실제 forward 한 번**으로 뽑는다. 읽기 전용이다.

캔버스 그래프(schema.py)는 moru가 컴파일하는 '소스코드'고, 이건 남의 모델을 들여다보는
'사진'이다. 둘을 섞지 않는다 — 여기서 나온 노드는 편집도 컴파일도 안 된다.

코드를 읽어 추측하지 않는다. 텐서마다 "마지막으로 거친 모듈"을 꼬리표로 달고, 모듈 사이의
`x + y`나 `matmul` 같은 함수 연산은 꼬리표를 합쳐서 통과시킨다. 그래서 residual도, detach도,
함수로만 이어진 길도 엣지로 나온다.

상자(자식이 있는 모듈)를 나온 텐서의 꼬리표는 그 상자 하나로 바뀐다. 안 그러면 residual로
이어진 32층 모델에서 1층이 32층까지 전부 직접 이어진 걸로 보인다. 출력이 여러 개면
`상자#0`, `상자#1`로 갈라 단다 — 뭉치면 손실마다 모든 출력이 이어진 걸로 보인다. 몇 번째
출력이 안쪽 어디서 나왔는지는 노드의 `outs`에, 엣지가 쓰는 번호는 `port`에 적는다.

**표준 라이브러리와 torch만 쓴다.** 추적할 모델이 사는 환경(다른 파이썬, 다른 torch)에서
이 파일만 import해서 돌리기 때문이다. moru의 다른 모듈을 import하지 않는다.
"""

from __future__ import annotations

from typing import Any, Iterable, Iterator

import torch
from torch import nn
from torch.overrides import TorchFunctionMode

FORMAT = "moru.structure"
TAG = "_moru_src"
#  forward가 없는 그릇. 화면에 상자로 남기면 안쪽 반복이 전부 사이클로 보인다.
CONTAINERS = (nn.ModuleList, nn.ModuleDict)
#  노드로 안 만들고 꼬리표만 통과시킨다. 파라미터가 없고, 객체 하나를 여러 층이 돌려쓰는
#  일이 흔해서 노드로 두면 있지도 않은 되돌이 구조로 보인다. 비율은 부모의 detail에 남는다.
TRANSPARENT = (nn.modules.dropout._DropoutNd, nn.Identity)


def tensors(obj: Any) -> Iterator[torch.Tensor]:
    """중첩된 인자/반환값 안의 텐서. HF의 ModelOutput은 dict다."""
    if isinstance(obj, torch.Tensor):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from tensors(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from tensors(v)


def sources(obj: Any) -> frozenset[str]:
    out: frozenset[str] = frozenset()
    for t in tensors(obj):
        out |= getattr(t, TAG, frozenset())
    return out


def tag(obj: Any, src: Iterable[str]) -> Any:
    src = frozenset(src)
    for t in tensors(obj):
        setattr(t, TAG, src)
    return obj


class _Propagate(TorchFunctionMode):
    """모듈 밖에서 일어나는 연산. 입력 꼬리표의 합집합이 출력으로 넘어간다."""

    def __torch_function__(self, func, types, args=(), kwargs=None):
        kwargs = kwargs or {}
        src = sources((args, kwargs))
        out = func(*args, **kwargs)
        if src:
            tag(out, src)
            name = getattr(func, "__name__", "")
            #  in-place는 반환값을 안 쓰는 경우가 많다. 고쳐진 쪽에도 남긴다.
            inplace = name == "__setitem__" or (name.endswith("_") and not name.endswith("__"))
            if inplace and args and isinstance(args[0], torch.Tensor):
                setattr(args[0], TAG, src)
        return out


def _shape(obj: Any) -> list[int] | None:
    t = next(tensors(obj), None)
    return None if t is None else list(t.shape)


def _detail(m: nn.Module, leaf: bool) -> dict[str, Any]:
    """노드에 적을 하이퍼파라미터. 이름 붙은 숫자만 — 텐서나 객체는 안 싣는다."""
    out: dict[str, Any] = {}
    for k, v in vars(m).items():
        if k.startswith("_") or k in ("training", "transposed", "output_padding", "padding_mode"):
            continue
        if isinstance(v, (bool, int, float, str)):
            out[k] = v
        elif isinstance(v, (tuple, list)) and v and len(v) <= 5 and all(isinstance(i, int) for i in v):
            out[k] = v[0] if len(v) == 1 else list(v)
    limit = 12 if leaf else 8
    return dict(list(out.items())[:limit])


class Tracer:
    """`with Tracer({"net": model}) as t:` 안에서 forward를 돌리고 `t.graph()`를 부른다.

    opaque: 안을 안 보여줄 모듈 이름 (얼려둔 남의 백본 등). 노드 하나로만 나온다.
    """

    def __init__(self, roots: dict[str, nn.Module], opaque: Iterable[str] = ()):
        self.roots, self.opaque = roots, set(opaque)
        self.extra: list[dict] = []
        self.edges: dict[tuple[str, str], list[int] | None] = {}
        self.outs: dict[str, dict[int, set[str]]] = {}
        self.calls: dict[str, int] = {}
        self.shapes: dict[str, tuple[list[int] | None, list[int] | None]] = {}
        self.modules: dict[str, nn.Module] = {}
        self._hidden = 0  # opaque 모듈 안에 들어가 있는 깊이
        self._handles: list = []
        self._mode = _Propagate()
        for root, module in roots.items():
            self._collect(root, module)

    def _collect(self, name: str, m: nn.Module) -> None:
        self.modules[name] = m
        if name in self.opaque:
            return
        for child, sub in m.named_children():
            if not isinstance(sub, TRANSPARENT):
                self._collect(f"{name}.{child}", sub)

    def _is_leaf(self, name: str) -> bool:
        return name in self.opaque or next(self.modules[name].children(), None) is None

    # ── 가짜 노드 ─────────────────────────────────────────────────────
    def input(self, name: str, t: torch.Tensor, label: str, desc: str = "") -> torch.Tensor:
        self.extra.append({"id": name, "kind": "input", "label": label, "desc": desc,
                           "out_shape": list(t.shape)})
        return tag(t, [name])

    def output(self, name: str, value: Any, label: str, desc: str = "", metric: str | None = None) -> None:
        self.extra.append({"id": name, "kind": "output", "label": label, "desc": desc, "metric": metric})
        for s in sources(value):
            self.edges.setdefault((s, name), None)

    # ── 훅 ────────────────────────────────────────────────────────────
    def __enter__(self) -> "Tracer":
        for name, m in self.modules.items():
            leaf = self._is_leaf(name)

            def pre(_m, args, kwargs, name=name, leaf=leaf):
                if self._hidden:
                    return
                self.calls[name] = self.calls.get(name, 0) + 1
                if leaf:
                    for t in tensors((args, kwargs)):
                        for s in getattr(t, TAG, ()):
                            self.edges.setdefault((s, name), list(t.shape))
                if name in self.opaque:
                    self._hidden += 1

            def post(_m, args, kwargs, out, name=name, leaf=leaf):
                if name in self.opaque:
                    self._hidden -= 1
                if self._hidden:
                    return
                self.shapes.setdefault(name, (_shape((args, kwargs)), _shape(out)))
                if leaf:
                    tag(out, [name])
                    return
                #  같은 텐서가 출력에 두 번 실리기도 한다. 먼저 나온 자리만 센다.
                once = {id(t): t for t in tensors(out)}
                for k, t in enumerate(once.values()):
                    came = sources(t)
                    self.outs.setdefault(name, {}).setdefault(k, set()).update(came)
                    #  안쪽 잎을 안 거치고 그대로 지나간 입력. 상자 자체로 들어온 걸로 친다.
                    for s in came:
                        if not s.startswith((name + ".", name + "#")):
                            self.edges.setdefault((s, name), list(t.shape))
                    tag(t, [f"{name}#{k}"])

            self._handles.append(m.register_forward_pre_hook(pre, with_kwargs=True))
            self._handles.append(m.register_forward_hook(post, with_kwargs=True))
        self._mode.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self._mode.__exit__(*exc)
        for h in self._handles:
            h.remove()

    # ── 결과 ──────────────────────────────────────────────────────────
    def _parent(self, name: str) -> str | None:
        """화면에서의 부모. ModuleList는 건너뛴다."""
        while "." in name:
            name = name.rpartition(".")[0]
            if name in self.modules and not isinstance(self.modules[name], CONTAINERS):
                return name
        return None

    def graph(self, describe: dict[str, str] | None = None) -> dict:
        describe = describe or {}
        nodes = []
        for name, m in self.modules.items():
            if isinstance(m, CONTAINERS):
                continue
            leaf, parent = self._is_leaf(name), self._parent(name)
            params = list(m.parameters())
            io = self.shapes.get(name, (None, None))
            nodes.append({
                "id": name, "kind": "module", "parent": parent,
                "label": name[len(parent) + 1:] if parent else name,
                "cls": type(m).__name__, "leaf": leaf,
                "params": sum(p.numel() for p in params),
                "trainable": any(p.requires_grad for p in params),
                "calls": self.calls.get(name, 0),
                "detail": _detail(m, leaf), "desc": describe.get(name, ""),
                "in_shape": io[0], "out_shape": io[1],
                "outs": [sorted(v) for _k, v in sorted(self.outs.get(name, {}).items())],
            })
        nodes += [{"parent": None, **n} for n in self.extra]
        edges = []
        for (s, d), shape in self.edges.items():
            src, _, port = s.partition("#")
            edges.append({"src": src, "dst": d, "shape": shape, **({"port": int(port)} if port else {})})
        return {"format": FORMAT, "version": 1, "nodes": nodes, "edges": edges}


if __name__ == "__main__":
    class Block(nn.Module):
        def __init__(self):
            super().__init__()
            self.a, self.b, self.unused = nn.Linear(4, 4), nn.Linear(4, 4), nn.Linear(4, 4)

        def forward(self, x):
            h = self.a(x)
            h += x  # in-place residual
            return self.b(h.detach())

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.blocks = nn.ModuleList([Block(), Block()])
            self.frozen = nn.Sequential(nn.Linear(4, 4), nn.ReLU())
            self.drop = nn.Dropout(0.5)  # 하나를 모든 층이 돌려쓴다

        def forward(self, x):
            for b in self.blocks:
                x = self.drop(b(x))
            return self.frozen(x)

    net = Net()
    with Tracer({"net": net}, opaque=["net.frozen"]) as t:
        x = t.input("in.x", torch.randn(2, 4), "x")
        t.output("out.loss", net(x).sum(), "loss", metric="loss")
    g = t.graph()
    pairs = {(e["src"], e["dst"]) for e in g["edges"]}
    assert pairs == {
        ("in.x", "net.blocks.0.a"),
        ("net.blocks.0.a", "net.blocks.0.b"), ("in.x", "net.blocks.0.b"),  # residual
        ("net.blocks.0", "net.blocks.1.a"),  # 상자를 나오면 상자가 출처다
        ("net.blocks.1.a", "net.blocks.1.b"), ("net.blocks.0", "net.blocks.1.b"),
        ("net.blocks.1", "net.frozen"), ("net", "out.loss"),
    }, pairs
    by = {n["id"]: n for n in g["nodes"]}
    assert by["net"]["outs"] == [["net.frozen"]] and by["net.blocks.0"]["outs"] == [["net.blocks.0.b"]]
    assert "net.drop" not in by, "Dropout은 통과만 시킨다"
    assert "net.blocks" not in by and by["net.blocks.0"]["parent"] == "net", "ModuleList는 안 보인다"
    assert by["net.blocks.0"]["label"] == "blocks.0"
    assert "net.frozen.0" not in by and by["net.frozen"]["leaf"], "opaque는 한 덩어리다"
    assert by["net.blocks.0.unused"]["calls"] == 0, "안 불린 모듈은 안 불렸다고 나와야 한다"
    assert by["net"]["params"] == sum(p.numel() for p in net.parameters())
    assert by["net.blocks.0.a"]["detail"]["out_features"] == 4

    class Two(nn.Module):
        def __init__(self):
            super().__init__()
            self.a, self.b = nn.Linear(4, 4), nn.Linear(4, 4)

        def forward(self, x):
            a = self.a(x)
            return a, self.b(x), a  # 같은 텐서가 두 번 나간다

    two = Two()
    with Tracer({"two": two}) as t:
        a, b, _ = two(t.input("in", torch.randn(1, 4), "in"))
        t.output("la", a.sum(), "la")
        t.output("lb", b.sum(), "lb")
    g = t.graph()
    assert {(e["dst"], e["port"]) for e in g["edges"] if e["src"] == "two"} == {("la", 0), ("lb", 1)}
    assert g["nodes"][0]["outs"] == [["two.a"], ["two.b"]], "출력마다 출처가 다르다"

    class Res(nn.Module):
        def __init__(self):
            super().__init__()
            self.f = nn.Linear(4, 4)

        def forward(self, x):
            return x + self.f(x)

    deep = nn.Sequential(*[Res() for _ in range(5)])
    with Tracer({"d": deep}) as t:
        deep(t.input("in", torch.randn(1, 4), "in"))
    far = [e for e in t.graph()["edges"] if e["src"] == "d.0" and e["dst"].startswith(("d.2", "d.3", "d.4"))]
    assert not far, "residual이 층을 건너뛴 엣지로 보이면 안 된다"
    assert not net._forward_hooks, "추적이 끝나면 훅이 남으면 안 된다"
    print("structure.py self-check OK")
