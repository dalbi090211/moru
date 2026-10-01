"""OpenAI 호환 `/chat/completions` 어댑터. Ollama·LM Studio·llama.cpp 서버가 전부 이걸 문다.

ponytail: `openai` SDK를 안 쓴다. 127.0.0.1로 POST 한 번이고 재시도·스트리밍·타입이
여기서 필요 없다. 원격 모델이나 스트리밍이 필요해지면 그때 SDK로 간다.

**스키마를 반드시 같이 보낸다.** 로컬 모델은 강제하지 않으면 JSON이 계속 깨진다
(CLAUDE.md 알려진 함정). 서버들은 이 스키마를 GBNF 문법으로 바꿔서 토큰을 제약한다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class CallFailed(Exception):
    """붙지 못했거나, 서버가 거절했거나, 응답 모양이 이상하다. agent가 받아서 번역한다."""


def chat(
    *,
    base_url: str,
    model: str,
    api_key: str,
    system: str,
    messages: list[dict],
    schema: dict,
    schema_name: str = "reply",
    timeout: float = 180.0,
) -> str:
    """어시스턴트 텍스트를 그대로 돌려준다. JSON 파싱은 부른 쪽 몫이다."""
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            # LM Studio와 요즘 Ollama가 받는 모양. 서버가 모르면 통째로 무시하거나 400을 준다 —
            # 무시당하면 파싱이 깨지면서 부른 쪽에서 잡힌다.
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        url,
        body,
        {
            "Content-Type": "application/json",
            # 로컬 서버는 대개 안 본다. OpenAI 호환 미들웨어가 요구하는 경우가 있어서 붙인다.
            "Authorization": f"Bearer {api_key}",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise CallFailed(f"{url} 가 {e.code}을 돌려줬다: {detail}") from e
    except urllib.error.URLError as e:
        raise CallFailed(f"{url} 에 못 붙었다: {e.reason}. 서버가 떠 있나?") from e
    except TimeoutError as e:
        raise CallFailed(f"{url} 가 {timeout:.0f}초 안에 답하지 않았다.") from e
    except json.JSONDecodeError as e:
        raise CallFailed(f"{url} 가 JSON이 아닌 걸 돌려줬다. OpenAI 호환 경로가 맞나?") from e

    try:
        return payload["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise CallFailed(f"응답 모양이 OpenAI 호환이 아니다: {json.dumps(payload)[:300]}") from e
