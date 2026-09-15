"""AI 레이어. 코어(schema/compile/train/runs/server)는 이 패키지를 모른다.

server.py가 아는 것은 `ai.router.router` 하나뿐이라, 이 디렉터리를 통째로 지워도
캔버스·컴파일러·학습은 그대로 돈다 (CLAUDE.md 10번 — 오픈코어 전환 여지).

여기서 router를 재수출하지 않는다. 그러면 `python -m ai.edit`가 패키지를 먼저 통째로
임포트하게 돼서 edit 모듈이 두 번 실행된다.
"""
