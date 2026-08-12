# Multi-Agent SAST for Legacy C/C++

대규모 레거시 C/C++ 저장소를 효율적으로 탐색하기 위한 정적 분석(SAST) 프로젝트입니다.

전체 소스코드를 LLM에 직접 전달하는 방식 대신, 기존 정적 분석 도구와 함수 단위 코드 분할을 이용해 분석 후보를 먼저 축소하고, 이후 고우선순위 후보만 전문 LLM Agent가 분석하도록 하는 구조를 목표로 합니다.

현재 버전은 **정적 후보 생성부터 3-Batch 계획, 최소 Context 구성, 결정적 Router, 세 Specialist Agent와 Mock Backend 실행**까지 구현되어 있습니다. 실제 외부 LLM은 호출하지 않습니다.

---

## 1. 프로젝트 목표

대규모 레거시 저장소를 LLM 기반으로 분석할 경우 다음과 같은 문제가 발생할 수 있습니다.

- 전체 코드 입력에 따른 과도한 토큰 사용
- 긴 Context로 인한 분석 품질 저하
- 동일하거나 중요하지 않은 코드의 반복 분석
- 대규모 저장소 탐색 비용 증가

이를 줄이기 위해 다음 전략을 사용합니다.

1. 함수 단위 Semantic Chunking
2. 기존 정적 분석 도구를 이용한 사전 필터링
3. Candidate 단위 중복 제거
4. 위험도 기반 분석 우선순위 부여
5. 고우선순위 Candidate만 LLM 분석 대상으로 선택
6. 이후 전문 역할을 가진 Multi-Agent 분석으로 확장

---

## 2. 분석 대상

주요 검증 대상은 Raspberry Pi의 레거시 Userland 저장소입니다.

- Target Repository: `raspberrypi/userland`
- Language: C / C++
- 분석 파일 범위:
  - `.c`
  - `.cc`
  - `.cpp`
  - `.cxx`

분석 대상 저장소는 프로젝트 Git에 포함하지 않으며 로컬의 `target/` 디렉터리에 별도로 배치합니다.

---

## 3. 현재 Architecture

```text
Repository
    ↓
Ctags + Tree-sitter
    ↓
SQLite
    ↓
ripgrep + Semgrep
    ↓
Candidate Builder
    ↓
Risk Ranking
    ↓
High-risk Candidates

    ↓
Repository / Token Metrics
    ↓
Risk-aware + Token-balanced 3-Batch Planner
    ↓
Candidate Context Builder
    ↓
Deterministic Agent Router + Agent Execution Plan
    ↓
Specialist Agent
    ↓
Backend Interface → Mock Backend
    ↓
Structured Agent Result → agent_runs

──────────────────────────
향후 구현 범위
──────────────────────────

    ↓
Codex CLI / OpenAI API Backend
    ↓
Validator
    ↓
Finding
```

현재는 Mock Backend를 이용한 Specialist Agent 실행까지 구현되어 있습니다. Validator, Context Expansion, Cache와 실제 LLM Backend는 이후 추가할 예정입니다.

---

## 4. 주요 구성 요소

### Ctags

대규모 저장소의 Symbol 위치를 빠르게 인덱싱합니다.

주요 저장 정보:

- 파일
- Symbol name
- Symbol type
- Scope
- 시작/종료 Line

취약점 분석 용도가 아니라 **Repository 탐색용 Symbol Index** 역할을 수행합니다.

### Tree-sitter

C/C++ 소스를 AST 기반으로 분석하여 고정 길이가 아닌 **함수 단위 Semantic Chunk**를 생성합니다.

각 Chunk에는 다음 Metadata가 저장됩니다.

- File
- Symbol
- Start / End Line
- SHA-256 Code Hash
- Token Estimate

소스코드 본문 자체는 SQLite에 저장하지 않습니다.

### ripgrep

위험 API 및 단순 위험 패턴을 빠르게 탐색하는 저비용 Signal Generator입니다.

예:

- `strcpy`
- `sprintf`
- `memcpy`
- `system`
- `popen`
- `exec*`

ripgrep 결과 자체를 취약점으로 판단하지 않습니다.

### Semgrep

프로젝트 내부의 로컬 Rule을 이용해 구조적 Static Signal을 생성합니다.

사용 Rule:

```text
rules/c_security.yml
```

외부 Rule Registry에 의존하지 않습니다.

### Candidate Builder

동일 함수에서 여러 분석 도구가 생성한 Signal을 하나의 Candidate로 통합합니다.

Candidate 기본 Key:

```text
chunk_id + category
```

예를 들어 동일 함수에서 ripgrep과 Semgrep이 모두 Memory 관련 Signal을 생성한 경우 하나의 Memory Candidate로 통합됩니다.

### Risk Ranking

Candidate를 LLM이 분석할 우선순위에 따라 정렬합니다.

`risk_score`는 CVSS 또는 확정 취약점 Severity가 아니라:

> Candidate Priority Score

를 의미합니다.

현재 기본 High-risk Threshold는 `7`입니다.

---

## 5. Candidate Category

현재 다음 세 가지 분석 범주를 사용합니다.

### Memory

- Buffer 관련 위험
- Memory Copy
- 향후 Buffer Overflow / OOB / UAF 분석 Agent로 연결

### Dataflow

- Command Execution
- 외부 입력 → Dangerous Sink
- 향후 Source-to-Sink 분석 Agent로 연결

### Integer / Logic

- Integer / Size Arithmetic
- Signed / Unsigned 문제
- Overflow / Truncation 가능성
- 향후 Integer/Logic 전문 Agent로 연결

---

## 6. Candidate Priority Score

현재 Baseline 점수는 다음 규칙을 사용합니다.

| 조건 | 점수 |
|---|---:|
| Semgrep Signal | +3 |
| ripgrep Signal | +1 |
| 두 도구가 동일 Candidate 탐지 | +2 |
| `system` / `popen` / `exec*` | +4 |
| `strcpy` / `sprintf` / `vsprintf` | +3 |
| `memcpy` / `memmove` | +2 |
| Integer / Size Arithmetic | +2 |

이 점수는 실제 취약점 심각도를 의미하지 않으며, LLM 분석 순서를 결정하기 위한 사전 우선순위입니다.

---

## 7. 실제 레거시 코드 Dry-run

`raspberrypi/userland/host_applications`를 대상으로 Baseline Pipeline을 검증했습니다.

### Repository Mapping

```text
C/C++ Files       : 75
Indexed Symbols   : 2,038
Function Chunks   : 764
```

### Static Analysis

```text
ripgrep Signals   : 92
Semgrep Signals   : 47
Total Signals     : 139

Candidates        : 54
```

Static Signal과 Function Chunk 간 Mapping 결과:

```text
ripgrep unmapped  : 0
Semgrep unmapped  : 0
```

Candidate 분포:

| Category | Candidates | Average Score | Max Score |
|---|---:|---:|---:|
| Integer / Logic | 29 | 4.10 | 8 |
| Memory | 24 | 8.54 | 11 |
| Dataflow | 1 | 10.00 | 10 |

이 결과는 **취약점 54개가 존재한다는 의미가 아닙니다.**

정적 분석 단계에서 추가 검토가 필요한 Candidate 54개를 생성했다는 의미이며, 실제 취약점 여부는 이후 Agent 및 Validator 계층에서 판단합니다.

---

## 8. SQLite 구조

분석 상태와 Metadata는 SQLite에 저장합니다.

현재 주요 Table:

```text
files
symbols
chunks
signals
candidates
agent_runs
findings
```

데이터 의미:

```text
files
  ↓
Repository 파일 정보

symbols
  ↓
Ctags Symbol Index

chunks
  ↓
Tree-sitter Semantic Function Chunk

signals
  ↓
ripgrep / Semgrep Static Signal

candidates
  ↓
LLM 검토 후보

agent_runs
  ↓
향후 Agent 실행 기록

findings
  ↓
향후 Validator를 통과한 결과
```

분석 대상 Source Code 본문은 DB에 저장하지 않습니다.

### Specialist Agent 실행

결정적 Router는 Candidate category를 정확히 세 역할로 연결합니다.

- `memory`: buffer bounds, allocation, ownership, lifetime과 Memory Safety 검토
- `dataflow`: 외부 입력의 변환·정제와 command/file/path sink 도달 여부 검토
- `integer_logic`: 정수 범위, signedness, truncation과 size·offset 산술 검토

역할과 판단 기준은 `skills/memory.md`, `skills/dataflow.md`, `skills/integer_logic.md`에 한글 중심으로 기록되어 있습니다. 실행 Prompt는 `prompts/common.txt`의 공통 제약과 Agent별 Prompt를 결합합니다. Candidate metadata, static signals, 해당 함수 source만 전달하며 다른 Chunk나 저장소 전체 내용은 포함하지 않습니다.

Agent와 Backend는 분리되어 있습니다. 현재 `mock` Backend만 제공하며 외부 LLM, API 또는 CLI를 호출하지 않습니다. Mock 결과는 항상 `backend: mock`, `is_mock: true`로 표시되는 결정적 합성 결과이므로 실제 취약점 분석 결과가 아닙니다. 실제 LLM Backend는 다음 단계에서 같은 인터페이스에 연결합니다.

구조화 결과의 필드는 `job_id`, `candidate_id`, `chunk_id`, `agent_type`, `verdict`, `vulnerability_class`, `cwe`, `confidence`, `evidence`, `needs_context`입니다. `verdict`는 `likely`, `unlikely`, `need_context`만 허용하며, 부족한 정보는 `caller`, `callee`, `type`, `macro`, `lines` 중 하나로 요청합니다. 현재 Context Expansion은 수행하지 않습니다. 내부 Python 검증을 통과한 결과만 `agent_runs`에 저장하고 Validator가 없으므로 `findings`에는 저장하지 않습니다.

세 Batch 전체 Mock 실행:

```bash
python pipeline.py \
  --db storage/userland-host-dryrun.db \
  agent-run \
  --target-root target/userland \
  --min-score 7 \
  --backend mock \
  --json output/mock-agent-results.json
```

`--batch 1`처럼 하나의 Batch만 선택할 수도 있습니다. 결과 JSON은 `summary`, `batch_results`, `agent_results`를 포함하지만 Source Code 본문은 포함하지 않습니다. Mock 실행의 `input_tokens`와 `output_tokens`는 실제 사용량으로 오해되지 않도록 0이며 함수별 기존 추정치는 Summary의 `estimated_input_tokens`로 별도 표시됩니다.

동일한 candidate, agent type, backend, prompt version, source hash 조합은 기존 `agent_runs` 행을 갱신합니다. 이 최소 멱등 정책은 행의 무제한 증가를 막기 위한 것이며, 범용 Cache는 이후 단계에서 구현합니다.

---

## 9. 설치

### System Dependencies

다음 도구가 필요합니다.

```text
Python 3
Universal Ctags
ripgrep
SQLite3
```

Ubuntu / WSL 환경을 기준으로 개발했습니다.

### Python Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate

python -m pip install -r requirements.txt
```

Semgrep이 `requirements.txt`에 포함되지 않은 경우 가상환경에서 별도로 설치할 수 있습니다.

```bash
python -m pip install semgrep
```

설치 확인:

```bash
ctags --version
rg --version
sqlite3 --version
semgrep --version
```

---

## 10. 기본 사용법

### DB 초기화

```bash
python pipeline.py init-db
```

### Repository Indexing

```bash
python pipeline.py index --target <TARGET_DIRECTORY>
```

### Static Scan

```bash
python pipeline.py scan --target <TARGET_DIRECTORY>
```

### 현재 분석 통계

```bash
python pipeline.py stats
```

### Candidate 조회

```bash
python pipeline.py candidates
```

High-risk Candidate만 조회:

```bash
python pipeline.py candidates --min-score 7
```

### Repository / Token Reduction Metrics

대규모 저장소의 모든 함수를 LLM 입력으로 전달하지 않고 정적 분석 Candidate만 선별했을 때의 입력 범위 감소 효과를 측정합니다. Candidate 개수만으로는 함수별 크기 차이를 알 수 없으므로 Chunk Reduction과 Estimated Token Reduction을 함께 제공합니다.

- Chunk Reduction은 전체 함수 Chunk 중 선별 대상에서 제외된 Chunk의 비율입니다.
- Estimated Token Reduction은 `chunks.token_estimate` 합계를 기준으로 선별 대상에서 제외된 예상 입력량의 비율입니다.
- `token_estimate`는 실제 LLM tokenizer가 측정한 사용량이 아니라 Semantic Chunk 크기를 비교하기 위한 근사치입니다. 따라서 결과는 **예상 토큰** 또는 **Estimated Tokens**로 해석해야 합니다.
- Candidate Key는 `chunk_id + category`이므로 한 함수에 여러 Category Candidate가 생길 수 있습니다. Metrics는 `DISTINCT chunk_id`로 Chunk를 먼저 고유화하여 같은 함수의 예상 토큰을 한 번만 합산합니다. High-risk 집합에도 같은 방식을 적용합니다.

기본 High-risk 기준은 Ranker와 동일한 `7`입니다.

```bash
python pipeline.py --db <DB_PATH> metrics
python pipeline.py --db <DB_PATH> metrics --min-score 7
```

선택적으로 CLI와 동일한 핵심 값을 JSON에 저장할 수 있습니다. `--json`을 생략하면 파일을 생성하지 않습니다.

```bash
python pipeline.py \
  --db storage/userland-host-dryrun.db \
  metrics \
  --json output/metrics.json
```

Reduction Ratio 공식은 다음과 같습니다. 분모가 0인 빈 DB에서는 감소율을 `0`으로 처리합니다.

```text
Candidate Chunk Reduction Ratio
  = 1 - (unique_candidate_chunks / total_function_chunks)

High-risk Chunk Reduction Ratio
  = 1 - (unique_high_risk_chunks / total_function_chunks)

Candidate Estimated Token Reduction Ratio
  = 1 - (candidate_unique_chunk_token_estimate / total_chunk_estimated_tokens)

High-risk Estimated Token Reduction Ratio
  = 1 - (high_risk_unique_chunk_token_estimate / total_chunk_estimated_tokens)
```

예를 들어 결과가 95%라면 "현재 `token_estimate` 기준 예상 LLM 입력량이 약 95% 감소한다"는 의미이며 실제 LLM Token 사용량을 확정하는 값은 아닙니다. 향후 실제 실행 단계에서 `actual input_tokens`와 비교하여 근사치의 정확도를 검증할 계획입니다.

---

## 11. 대규모 Repository 분석

실제 분석 데이터는 별도 DB로 분리하는 것을 권장합니다.

예:

```bash
python pipeline.py \
  --db storage/userland.db \
  init-db
```

```bash
python pipeline.py \
  --db storage/userland.db \
  index \
  --target target/userland
```

```bash
python pipeline.py \
  --db storage/userland.db \
  scan \
  --target target/userland \
  --semgrep-target-mode repository
```

```bash
python pipeline.py \
  --db storage/userland.db \
  stats
```

```bash
python pipeline.py \
  --db storage/userland.db \
  candidates \
  --min-score 7
```

분석 대상이 Git Repository인 경우 재현성을 위해 분석 시점의 Commit Hash를 기록하는 것을 권장합니다.

```bash
git -C target/userland rev-parse HEAD
```

---

## 12. Semgrep Target Mode

두 가지 Target Mode를 지원합니다.

### explicit

작은 테스트 및 Fixture 분석용입니다.

C/C++ 파일을 직접 Semgrep에 전달합니다.

### repository

대규모 Repository 분석용입니다.

```bash
--semgrep-target-mode repository
```

디렉터리를 Target으로 전달하고 C/C++ 확장자만 분석합니다.

---

## 13. Risk-aware / Token-balanced 3-Batch Planner

High-risk Candidate(`risk_score >= 7`)를 후속 분석용 Batch 세 개로 구성합니다. Candidate의 기본 키는 `chunk_id + category`이므로 같은 함수가 여러 Category Candidate를 가질 수 있습니다. Candidate를 그대로 나누면 동일 함수 Source가 여러 Batch에 중복 입력될 수 있어, Planner는 **Unique Function Chunk**를 Batch Unit으로 사용합니다.

각 Unit에는 `chunk_id`, `candidate_ids`, `categories`, `max_risk_score`, `token_estimate`, 파일·심볼·라인 Metadata가 포함됩니다. Chunk Source 본문은 JSON에 저장하지 않습니다. 향후 Context Builder가 실제 분석 시점에 원본 Repository에서 한 번 읽어 여러 전문 분석 흐름이 재사용하도록 하기 위함입니다.

배치 순서는 다음과 같이 결정됩니다.

1. `max_risk_score` 내림차순
2. `token_estimate` 내림차순
3. `chunk_id` 오름차순

정렬된 Unit을 차례대로 현재 Estimated Token 합이 가장 작은 Batch에 넣습니다. Token 합이 같으면 작은 `batch_id`를 선택하므로 결과는 결정적입니다. 기본 Batch 수가 정확히 3개인 이유는 현재 과제의 분석 코드 Batch 요구사항에 맞추기 위해서이며, 내부 Planner는 향후 확장을 위해 Batch 수 인자를 받을 수 있습니다.

균형 지표는 다음 공식을 사용합니다.

```text
token_spread = max_batch_tokens - min_batch_tokens
token_imbalance_ratio = token_spread / average_batch_tokens
```

평균 Token이 0이면 `token_imbalance_ratio`는 0입니다. 모든 Token 값은 실제 LLM 사용량이 아니라 Chunk 생성 단계의 **Estimated Token**입니다. Batch별 평균 Risk는 각 Unique Chunk의 `max_risk_score` 평균입니다.

기본 실행과 JSON 저장 방법:

```bash
python pipeline.py --db storage/userland-host-dryrun.db batches

python pipeline.py \
  --db storage/userland-host-dryrun.db \
  batches \
  --min-score 7 \
  --json output/batches.json
```

JSON은 최상위 `summary`, `batches`, `items`를 제공하며 DB에는 Batch 결과를 저장하지 않습니다. 이 Metadata는 다음 단계의 Context Builder가 Source를 준비하고, 이후 Agent Router가 Category별 분석 경로로 연결할 때 재사용할 수 있습니다.

---

## 14. Candidate Context와 Agent Execution Plan

### Minimal Context 원칙

Context Builder는 Agent 실행 직전에 DB의 `file`, `start_line`, `end_line` Metadata를 사용해 원본 Repository에서 해당 Function Chunk만 읽습니다. 전체 파일이나 Repository, caller/callee, header/include, macro, 관련 없는 함수는 기본 Context에 넣지 않습니다. 긴 입력과 중복을 줄이고 Candidate 판단에 필요한 범위를 명확히 제한하기 위한 설계입니다. caller/callee/header/macro는 향후 **on-demand Context Expansion**으로 필요한 경우에만 추가할 계획입니다.

Context Packet은 `chunk_id`, 파일·심볼·라인 범위, `candidate_ids`, `categories`, 최대 Risk, 예상 Source Token, `code_hash`, Static Signals와 Function Source를 포함합니다. Signal에는 가능한 범위에서 도구, Rule, Category, Line, Severity, Message가 붙습니다.

Source는 DB나 기본 Agent Plan JSON에 저장하지 않습니다. 라인 정책은 인덱서와 동일한 1-based inclusive이며, 읽은 Function bytes의 SHA-256이 `chunks.code_hash`와 다르면 `source changed after indexing; re-index required` 오류로 중단합니다. 따라서 오래된 Candidate Metadata로 변경된 Source를 분석하지 않습니다.

`target_root`는 필수입니다. DB 파일 경로와 symlink의 최종 경로를 resolve한 뒤 이 Root 내부인지 검사하므로 Root 밖의 임의 파일은 읽을 수 없습니다.

### Context와 Agent Job

Context는 Unique Chunk당 하나만 만들며 같은 함수의 여러 Category Candidate가 공유합니다. Agent Job에는 Source를 복제하지 않고 `context_ref`로 Chunk Context를 참조합니다. Job은 `job_id`, `batch_id`, `agent_type`, `candidate_id`, `chunk_id`, `context_ref`, `risk_score`, `category`를 가집니다. 기존 3-Batch Planner가 정한 Chunk의 `batch_id`를 그대로 보존하므로 한 Chunk의 모든 Job은 같은 Batch에 속합니다.

Router Mapping은 한 곳에서 결정적으로 관리합니다.

| Candidate Category | Agent Type |
|---|---|
| `memory` | `memory` |
| `dataflow` | `dataflow` |
| `integer_logic` | `integer_logic` |

알 수 없는 Category는 임의 Agent에 배정하지 않고 `unrouted`로 분리합니다. Router는 LLM을 사용하지 않습니다.

### Context CLI

기본 출력에는 Source가 없으며 `--show-source`를 명시한 경우에만 Function Source를 표시합니다.

```bash
python pipeline.py \
  --db storage/userland-host-dryrun.db \
  context \
  --target-root target/userland \
  --chunk-id <ID>

python pipeline.py \
  --db storage/userland-host-dryrun.db \
  context \
  --target-root target/userland \
  --chunk-id <ID> \
  --show-source
```

### Agent Plan CLI

Agent Plan은 3-Batch, Source 없는 Context Metadata, Agent Job과 `unrouted` 항목을 묶습니다. 실행 결과를 DB에 쓰지 않으며 `agent_runs`와 `findings`도 변경하지 않습니다.

```bash
python pipeline.py \
  --db storage/userland-host-dryrun.db \
  agent-plan \
  --target-root target/userland \
  --min-score 7

python pipeline.py \
  --db storage/userland-host-dryrun.db \
  agent-plan \
  --target-root target/userland \
  --min-score 7 \
  --json output/agent-plan.json
```

이 단계는 Specialist Agent를 실제 호출하지 않으며 실행 가능한 입력 구조만 준비합니다.

---

## 15. 테스트

```bash
python -m pytest -q
```

현재 Baseline의 주요 검증 항목:

- SQLite 초기화
- Ctags Symbol Indexing
- Tree-sitter Semantic Chunking
- 반복 Index 멱등성
- ripgrep Signal 생성
- Semgrep Local Rule
- Signal → Chunk Mapping
- Candidate Grouping
- Risk Ranking
- 별도 DB 선택
- 대규모 Repository Target Mode

---

## 16. 프로젝트 구조

```text
.
├── pipeline.py
├── schema.sql
├── requirements.txt
│
├── rules/
│   └── c_security.yml
│
├── src/
│   ├── db.py
│   ├── source_files.py
│   │
│   ├── indexer/
│   │   ├── ctags_indexer.py
│   │   └── tree_sitter_chunker.py
│   │
│   ├── analyzers/
│   │   ├── ripgrep_scanner.py
│   │   └── semgrep_scanner.py
│   │
│   ├── candidate/
│   │   ├── builder.py
│   │   └── ranker.py
│   │
│   └── batching/
│       └── planner.py
│   ├── context/
│   │   └── builder.py
│   └── routing/
│       └── router.py
│
├── tests/
│   └── fixtures/
│
├── storage/
└── output/
```

---

## 17. 향후 개발 계획

다음 기능을 순차적으로 추가할 예정입니다.

- on-demand Context Expansion
- Memory Safety Agent
- Dataflow Agent
- Integer / Logic Agent
- Validator
- Agent 결과 Cache
- Token Ledger
- 분석 Report 자동 생성

최종적으로는 다음 구조를 목표로 합니다.

```text
Static Tools Discover
        ↓
Candidate Builder Reduces
        ↓
Context Builder Controls
        ↓
Specialist Agents Analyze
        ↓
Validator Confirms
```

---

## 주의

본 프로젝트의 Static Signal 및 Candidate는 취약점 확정 결과가 아닙니다.

실제 취약점 여부는 코드 Context, 입력 제어 가능성, 경계 검사, Sanitization, 호출 관계 등을 추가로 분석한 후 판단해야 합니다.
