"""허깅페이스 모델의 구조. **설정(config.json)만 읽고 가중치는 안 받는다.**

config.json에는 연결이 없다. transformers가 그 설정으로 모델을 지을 줄 알기 때문에, 지어서
structure.py로 한 번 돌려 연결을 뽑는다. meta 텐서(크기만 있고 메모리가 없는 텐서)로
짓기 때문에 수십억 파라미터짜리도 메모리를 거의 안 쓴다.

**남의 코드는 실행하지 않는다.** transformers에 없는 모델은 저장소 안의 파이썬 파일을
받아 돌려야 하는데(trust_remote_code) 그건 거부한다.

짓고 돌리는 일은 자식 프로세스가 한다. 이상한 설정이 멈추거나 죽어도 sidecar와 거기서
도는 학습은 멀쩡해야 하고, transformers import가 무거워서 매번 물고 있을 이유도 없다.

    uv run python hub.py            self-check (네트워크 안 씀)
    uv run python hub.py --trace    stdin의 config.json -> stdout의 구조 JSON
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HUB = "https://huggingface.co"
MAX_CONFIG = 5_000_000
TIMEOUT = 90
CPU_LIMIT = 500_000_000  # meta로 안 되면 진짜로 짓는다. float32로 2GB까지만
_ID = re.compile(r"[A-Za-z0-9][\w.-]*(/[A-Za-z0-9][\w.-]*)?")
_busy = threading.Lock()


class HubError(Exception):
    """사람에게 그대로 보여줄 이유."""


class HubBusy(HubError):
    pass


def model_id(text: str) -> str:
    """`Qwen/Qwen3-0.6B`나 그 페이지 주소. URL에 끼워 넣을 값이라 모양을 엄격하게 본다."""
    text = re.sub(r"^https?://(www\.)?huggingface\.co/", "", text.strip())
    name = "/".join(text.split("?")[0].split("#")[0].strip("/").split("/")[:2])
    if not _ID.fullmatch(name) or ".." in name:
        raise HubError("모델 이름은 'Qwen/Qwen3-0.6B' 같은 모양이어야 한다.")
    return name


def fetch_config(name: str) -> dict:
    """로그인 정보를 안 보낸다. 이 서버는 CORS가 열려 있어서, 보내면 아무 웹페이지나
    사용자의 비공개 모델 설정을 읽어갈 수 있다."""
    req = urllib.request.Request(f"{HUB}/{name}/resolve/main/config.json", headers={"User-Agent": "moru"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            body = res.read(MAX_CONFIG + 1)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise HubError(f"'{name}'은 없거나, 로그인·동의가 필요한 모델이다. "
                           "동의가 필요한 모델이면 config.json을 직접 받아서 파일로 열 것.") from e
        if e.code == 404:
            raise HubError(f"'{name}'에 config.json이 없다. transformers 형식의 모델만 이름으로 열 수 있다.") from e
        raise HubError(f"허깅페이스가 {e.code}을 돌려줬다.") from e
    except OSError as e:
        raise HubError(f"허깅페이스에 못 붙었다: {e}") from e
    if len(body) > MAX_CONFIG:
        raise HubError("config.json이 너무 크다.")
    try:
        return json.loads(body)
    except ValueError as e:
        raise HubError("config.json이 JSON이 아니다.") from e


def structure(config: dict, name: str = "") -> dict:
    """자식 프로세스에서 추적한다. 한 번에 하나만."""
    if not isinstance(config, dict) or not isinstance(config.get("model_type"), str):
        raise HubError("model_type이 없다. transformers의 config.json이 아니다.")
    if not _busy.acquire(blocking=False):
        raise HubBusy("다른 모델의 구조를 뽑는 중이다. 끝나면 다시 할 것.")
    try:
        # OFFLINE: 어떤 모델은 짓는 도중에 백본 가중치를 받으려 든다. 여기선 못 받게 한다.
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1", "CUDA_VISIBLE_DEVICES": ""}
        done = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--trace"],
            input=json.dumps(config), capture_output=True, text=True, encoding="utf-8",
            timeout=TIMEOUT, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as e:
        raise HubError(f"{TIMEOUT}초 안에 구조를 못 뽑았다.") from e
    finally:
        _busy.release()
    try:
        out = json.loads(done.stdout.splitlines()[-1])
    except (ValueError, IndexError) as e:
        raise HubError(f"구조를 뽑다가 죽었다 (코드 {done.returncode}).") from e
    if "error" in out:
        raise HubError(out["error"])
    out["name"] = name or config.get("_name_or_path") or config["model_type"]
    return out


# ── 여기부터 자식 프로세스 ────────────────────────────────────────────


def _build(cfg: Any, device: str) -> Any:
    import torch
    import transformers

    # 설정에 적힌 클래스면 출력층(lm_head 등)까지 나온다. 이름은 남이 쓴 값이라
    # transformers의 모델 클래스일 때만 믿는다.
    arch = (getattr(cfg, "architectures", None) or [""])[0]
    cls = getattr(transformers, arch, None) if isinstance(arch, str) and arch.isidentifier() else None
    with torch.device(device), torch.random.fork_rng(devices=[]):
        if isinstance(cls, type) and issubclass(cls, transformers.PreTrainedModel):
            return cls._from_config(cfg).eval()
        return transformers.AutoModel.from_config(cfg).eval()


def _attr(cfg: Any, *names: str) -> Any:
    """설정이나 그 안의 하위 설정(vision_config 등)에서 처음 나오는 값."""
    subs = [v for v in vars(cfg).values() if hasattr(v, "to_dict")]
    for c in [cfg, *subs]:
        for n in names:
            if (v := getattr(c, n, None)) is not None:
                return v
    return None


def _inputs(model: Any, device: str) -> dict[str, Any]:
    """forward가 받는 이름을 보고 가짜 입력을 만든다. 값은 의미 없고 크기만 맞으면 된다."""
    import inspect

    import torch

    cfg, sig = model.config, inspect.signature(model.forward).parameters
    out: dict[str, torch.Tensor] = {}
    vocab = _attr(cfg, "vocab_size") or 32
    ids = torch.arange(3, 19, device=device).remainder(max(int(vocab), 1)).unsqueeze(0)
    if "input_ids" in sig:
        out["input_ids"] = ids
    if "pixel_values" in sig:
        size = _attr(cfg, "image_size") or 224
        if isinstance(size, dict):
            size = [size.get("height", 224), size.get("width", 224)]
        h, w = size[:2] if isinstance(size, (list, tuple)) else (size, size)
        out["pixel_values"] = torch.zeros(1, _attr(cfg, "num_channels") or 3, h, w, device=device)
    if "input_features" in sig:
        frames = (_attr(cfg, "max_source_positions") or 1500) * 2  # whisper는 길이가 정해져 있다
        out["input_features"] = torch.zeros(1, _attr(cfg, "num_mel_bins") or 80, frames, device=device)
    if "input_values" in sig:
        out["input_values"] = torch.zeros(1, 16000, device=device)
    if "decoder_input_ids" in sig and getattr(cfg, "is_encoder_decoder", False):
        out["decoder_input_ids"] = ids
    if not out:
        raise HubError(f"{type(model).__name__}에 넣을 입력을 모른다.")
    return out


LABELS = {"input_ids": "토큰", "pixel_values": "이미지", "input_features": "멜 스펙트로그램",
          "input_values": "음성 파형", "decoder_input_ids": "디코더 토큰"}


def trace(config: dict) -> dict:
    import torch
    import transformers

    from structure import Tracer

    kind = config["model_type"]
    if kind not in transformers.CONFIG_MAPPING:
        raise HubError(f"transformers {transformers.__version__}이 모르는 모델이다: {kind}. "
                       "저장소의 코드를 받아 실행해야 하는 모델은 열지 않는다.")
    cfg = transformers.CONFIG_MAPPING[kind].from_dict(config)
    try:
        model = _build(cfg, "meta")
    except ImportError as e:
        raise HubError(f"이 모델은 추가 패키지가 필요하다: {str(e).strip().splitlines()[0]}") from e
    params = sum(p.numel() for p in model.parameters())
    main = getattr(model, "main_input_name", "")
    why: Exception | None = None
    for device in ("meta", "cpu"):
        if device == "cpu":
            # 값을 봐야 길이 갈리는 모델은 meta로 못 돈다. 작으면 진짜 메모리에 짓는다.
            if params > CPU_LIMIT:
                break
            model = _build(cfg, "cpu")
        full = _inputs(model, device)
        only = {k: v for k, v in full.items() if k in (main, "decoder_input_ids")}
        # 이미지와 글을 같이 받는 모델은 둘의 개수가 맞아야 돌기도 한다. 안 되면 글만 넣는다.
        for given in [full, only] if only and len(only) < len(full) else [full]:
            tracer = Tracer({"model": model})
            try:
                with torch.device(device), torch.no_grad(), tracer:
                    args = {k: tracer.input(f"in.{k}", v, LABELS.get(k, k), k) for k, v in given.items()}
                    out = model(**args)
                    first = next(iter(out.values())) if isinstance(out, dict) and out else out
                    tracer.output("out", first, "출력", next(iter(out), "") if isinstance(out, dict) else "")
            except Exception as e:  # noqa: BLE001 — 남의 모델이라 무엇이든 날 수 있다
                why = why or e
                continue
            g = tracer.graph()
            idle = sum(n.get("leaf", False) and n["calls"] == 0 for n in g["nodes"] if n["kind"] == "module")
            g["note"] = "설정만으로 만든 구조 (가중치 없음)" + (f" · 이번 입력으로 안 쓰인 층 {idle}개" if idle else "")
            return g
    # 못 돌려도 어떤 층이 있는지는 안다.
    g = Tracer({"model": model}).graph()
    reason = str(why).strip().splitlines()[0][:120] if why and str(why).strip() else type(why).__name__
    g["note"] = f"층 목록만 있다. 실행해 보지 못해 연결선이 없다 ({reason})"
    return g


def _child() -> None:
    config = json.loads(sys.stdin.read())
    # transformers가 stdout에 뭘 찍어도 결과와 안 섞이게 한다
    real, sys.stdout = sys.stdout, sys.stderr
    try:
        out = trace(config)
    except HubError as e:
        out = {"error": str(e)}
    except Exception as e:  # noqa: BLE001
        out = {"error": f"이 설정으로 모델을 못 지었다: {type(e).__name__}: {str(e)[:300]}"}
    print(json.dumps(out), file=real, flush=True)


if __name__ == "__main__":
    if "--trace" in sys.argv:
        _child()
        sys.exit()

    assert model_id("https://huggingface.co/Qwen/Qwen3-0.6B/tree/main?x=1") == "Qwen/Qwen3-0.6B"
    assert model_id(" gpt2 ") == "gpt2"
    for bad in ("", "../etc", "a/../b", "a b/c", "http://evil.example/x/y", "a/b\n"):
        try:
            got = model_id(bad)
            assert got == "a/b", f"통과하면 안 된다: {bad!r} -> {got}"  # 끝 공백은 잘라낸다
        except HubError:
            pass

    for bad_cfg in ({}, {"model_type": "no_such_model", "auto_map": {"AutoModel": "evil.Model"}}):
        try:
            structure(bad_cfg)
            raise AssertionError("거부해야 한다")
        except HubError:
            pass

    small = dict(hidden_size=32, intermediate_size=64, num_hidden_layers=6, num_attention_heads=4,
                 num_key_value_heads=2, vocab_size=100, architectures=["LlamaForCausalLM"])
    g = structure({"model_type": "llama", **small}, "tiny")
    by = {n["id"]: n for n in g["nodes"]}
    assert g["name"] == "tiny" and "model.lm_head" in by, "설정에 적힌 클래스로 지어야 한다"
    pairs = {(e["src"], e["dst"].rpartition(".")[0]) for e in g["edges"]}
    layer = "model.model.layers."
    assert any(a == layer + "0" and b.startswith(layer + "1") for a, b in pairs)
    assert not any(a == layer + "0" and b.startswith(layer + "3") for a, b in pairs), "층을 건너뛰었다"

    # meta로는 못 도는 모델 (값을 봐야 하는 마스크). 진짜로 지어서라도 연결이 나와야 한다
    t5 = structure({"model_type": "t5", "d_model": 32, "d_kv": 8, "d_ff": 64, "num_layers": 2, "num_heads": 4,
                    "vocab_size": 100})
    assert t5["edges"] and any(n["id"] == "in.decoder_input_ids" for n in t5["nodes"])
    print("hub.py self-check OK")
