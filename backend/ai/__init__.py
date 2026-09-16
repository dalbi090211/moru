"""AI 레이어. 코어(schema/compile/train/runs)는 이 패키지를 import하지 않는다.

통째로 지워도 에디터와 학습은 그대로 돈다 — 나중에 오픈코어로 떼어낼 여지
(CLAUDE.md 10번). 의존은 한 방향이다: ai -> 코어.
"""

from .agent import AiUnavailable, Proposal, Reply, propose

__all__ = ["AiUnavailable", "Proposal", "Reply", "propose"]
