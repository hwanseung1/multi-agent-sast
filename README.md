# BoB Multi-Agent SAST — Phase 1B

대규모 레거시 C/C++ 저장소를 단계적으로 분석하기 위한 SAST 프로젝트다. 현재 구현 범위는 다음과 같다.

`Repository → Ctags + Tree-sitter → SQLite chunks → ripgrep + Semgrep → signals → Candidate Builder → candidates → Risk Ranking → High-risk Candidates`

Agent Router, Memory/Dataflow/Integer-Logic Agent, Validator, LLM 호출, Batch Planner 및 추가 정적 분석기는 아직 구현하지 않는다.

## 역할과 데이터 의미

ripgrep은 위험 API와 단순 크기 연산을 빠르게 찾는 저비용 signal generator다. Semgrep은 [프로젝트 로컬 규칙](rules/c_security.yml)만 사용해 구조적 signal을 만든다. 어느 도구의 결과도 취약점 확정이 아니다.

`signals`는 추가 분석이 필요한 정적 단서이고, `findings`는 향후 Validator를 거친 확정 결과다. Phase 1B는 `findings`를 작성하지 않는다. Candidate Builder는 signal을 `(chunk_id, category)`로 묶으므로 같은 함수의 ripgrep/Semgrep memory 신호는 한 candidate가 되고, 같은 함수라도 category가 다르면 별도 candidate가 된다. 반복 실행은 DB 유일성 제약과 `INSERT OR IGNORE`로 중복되지 않는다.

`risk_score`는 CVSS나 확정 취약점 severity가 아니라 **향후 LLM 분석 순서를 위한 Candidate Priority Score**다. 기본 high-risk 기준은 `7`이며 [ranker.py](src/candidate/ranker.py)의 상수로 조정할 수 있다.

## 점수 규칙

- Semgrep 존재: +3, ripgrep 존재: +1
- 두 도구가 같은 candidate를 탐지: +2
- system/popen/exec 계열: +4
- strcpy/sprintf/vsprintf: +3
- memcpy/memmove: +2
- integer/size arithmetic: +2

도구 기본점은 candidate별로 한 번, 위험 construct 가산점도 두 도구가 같은 construct를 보고한 경우 한 번만 계산한다.

## 설치와 사용

Universal Ctags(JSON 지원), ripgrep, Python 3가 필요하다. Semgrep은 선택 사항이며 없으면 WARN 후 ripgrep 결과로 계속한다. Python 의존성은 가상환경에 설치한다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

python pipeline.py init-db
python pipeline.py index --target tests/fixtures
python pipeline.py scan --target tests/fixtures
python pipeline.py stats
python pipeline.py candidates
python pipeline.py candidates --min-score 7
```

`scan`은 해당 target의 Phase 1A chunks가 이미 존재해야 하며, 없으면 실행할 index 명령을 안내한다. Semgrep 실행 형식은 `semgrep scan --config rules/c_security.yml --json <target>`이다. registry 규칙은 다운로드하거나 사용하지 않는다.

## 경로 정규화

Phase 1A의 `files.path`와 두 scanner 결과를 모두 `Path.expanduser().resolve()`로 만든 canonical 절대경로로 정규화한다. Semgrep이 상대경로를 반환하면 실행 작업 디렉터리를 기준으로 절대경로화한다. 그 뒤 `chunks.start_line <= hit_line <= chunks.end_line`을 만족하는 chunk 중 범위가 가장 좁은 것을 선택한다.

## 주요 구조

```text
src/indexer/                 Ctags 및 Tree-sitter repository mapping
src/analyzers/               ripgrep/Semgrep signal generator
src/candidate/               candidate grouping 및 deterministic ranking
rules/c_security.yml         유일하게 사용하는 로컬 Semgrep 규칙
tests/fixtures/sast_sample.c 정적 분석 전용 입력(실행하지 않음)
schema.sql                   migration-safe 테이블 및 인덱스
pipeline.py                  index/scan/stats/candidates CLI
```

소스 본문은 DB에 저장하지 않는다. `agent_runs`와 `findings`는 Phase 1B 후에도 0이어야 한다.
