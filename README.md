# BoB Multi-Agent SAST — Phase 1A

대규모 레거시 C/C++ 저장소를 단계적으로 분석하기 위한 SAST 프로젝트다. 현재는 LLM이나 취약점 판정 없이 저장소의 구조와 함수 단위를 SQLite 메타데이터로 만드는 **Phase 1A**만 구현한다.

## 예정 아키텍처

`Repository → Ctags + Tree-sitter → SQLite → ripgrep + Semgrep → Candidate Builder → Risk Ranking → Agent Router → Memory/Dataflow/Integer-Logic Agents → Validator → Finding`

현재 구현 범위는 `Repository → Ctags + Tree-sitter → SQLite`까지다.

## 구조

```text
src/db.py                         SQLite 연결 및 초기화
src/indexer/ctags_indexer.py      C/C++ 파일과 심볼 인덱싱
src/indexer/tree_sitter_chunker.py 함수 정의 기반 semantic chunking
tests/fixtures/                   작은 C/C++ 입력 샘플
tests/                            DB 및 통합 테스트
schema.sql                        7개 테이블과 인덱스
pipeline.py                       Phase 1A CLI
storage/                          기본 DB 위치
output/                           향후 출력 위치
```

## 설치

Universal Ctags(JSON 기능 포함), Python 3, SQLite CLI가 시스템에 있어야 한다. Python 패키지는 전역 설치 대신 가상환경 사용을 권장한다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## 사용법

```bash
python pipeline.py init-db
python pipeline.py index --target tests/fixtures
python pipeline.py stats
```

DB 기본 경로는 실행 위치와 무관하게 `storage/sast.db`다. 파일 경로는 충돌 방지를 위해 정규화된 절대경로로 저장한다. 소스 본문은 DB에 저장하지 않는다.

## 테이블

- `files`: 경로, 언어, 크기, 파일 SHA-256
- `symbols`: Ctags 심볼 종류/범위/스코프
- `chunks`: 함수 정의 범위, 코드 SHA-256, 토큰 근사치
- `signals`: 향후 scanner 신호
- `candidates`: 향후 후보와 위험 점수
- `agent_runs`: 향후 Agent 실행 메타데이터
- `findings`: 향후 Validator를 통과한 결과

`token_estimate`는 함수 바이트에서 식별자, 숫자, 구두점 토큰을 정규식으로 세는 단순 근사치다. 후보 간 상대적 크기 비교에는 유용하지만 특정 LLM tokenizer의 입력 토큰 수와 일치하지 않는다.

## 아직 구현하지 않은 기능

- ripgrep scanner
- Semgrep scanner
- Candidate Builder
- Risk Ranking
- Agent Router
- LLM Agents
- Validator
- Batch Planner

Tree-sitter가 syntax error를 표시해도 가능한 함수 청크를 저장하고 다음 파일을 계속 처리한다. 실제 Raspberry Pi 코드는 이 단계의 대상이 아니다.
