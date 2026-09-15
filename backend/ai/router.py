"""POST /ai/edit. server.py가 아는 AI 레이어의 전부다.

라우터를 붙이는 두 줄만 빼면 코어는 이 패키지를 모른다.
"""

from __future__ import annotations

from anthropic import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    RateLimitError,
)
from fastapi import APIRouter, HTTPException

import runs
from ai.edit import Edit, EditRequest, MissingKey, propose

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/edit")
def edit(req: EditRequest) -> Edit:
    """async def가 아니다 — FastAPI가 스레드풀로 보내므로 몇 초짜리 API 호출이
    학습 metric을 흘리는 WS 이벤트 루프를 막지 않는다."""
    try:
        #  런 상태는 프론트가 보내지 않는다. 런의 진실은 서버에 있다 (7번).
        return propose(req, runs.snapshot())
    except MissingKey as e:
        raise HTTPException(401, str(e)) from e
    except AuthenticationError as e:
        raise HTTPException(401, f"자격증명이 거부됐다: {e.message}") from e
    except RateLimitError as e:
        raise HTTPException(429, "레이트 리밋에 걸렸다. 잠깐 뒤에 다시.") from e
    except APIStatusError as e:
        raise HTTPException(502, f"모델 API 오류 {e.status_code}: {e.message}") from e
    except APIConnectionError as e:
        raise HTTPException(503, f"모델 API에 못 붙었다: {e}") from e
