# Productionizing the Income Classifier

## Lab Scope

6장 실습은 `labs/income`에서 기존 소득 분류 프로젝트를 확장한다. 앞서 전달받은 실습 자료와 [저자의 6장 코드](https://github.com/practical-mlops/chapter-6)를 바탕으로 온라인 예측 API와 데이터 드리프트 검사를 구현했다. 7장의 데이터 준비 프로젝트는 별도 실습으로 구성한다.

이 문서는 현재 API로 구현한 실습 구조와 실행 방법을 정리한다. 책의 개념과 구버전 구성은 [main의 6장 문서](https://github.com/pyy0715/practical-mlops/blob/main/docs/chapter6.md)에서 설명한다.

| 기능 | 구현 위치 |
| --- | --- |
| 모델 학습과 기준 피처 저장 | `src/income_lab/model.py` |
| 온라인 피처 조회 | `src/income_lab/features.py` |
| 모델과 기준 데이터 패키징 | `src/income_lab/packaging.py` |
| BentoML 예측 API | `src/income_lab/service.py` |
| 드리프트 보고서와 UI 업로드 | `src/income_lab/monitoring.py` |
| 드리프트 검사 후 배치 추론 | `src/income_lab/pipeline.py` |
| 이미지 빌드와 배포 설정 | `.gitlab-ci.yml`, `Dockerfile.serving`, `apps/workloads/income` |

## Versions and Dependencies

Python은 기존 실습의 3.12를 사용한다. 다음은 2026년 11월 14일에 확인한 최신 정식 릴리스와 현재 브랜치의 의존성 선언이다.

| 패키지 | 확인한 최신 릴리스 | 적용한 선언 |
| --- | --- | --- |
| BentoML | [1.4.40](https://pypi.org/project/bentoml/1.4.40/) | 동일 버전으로 고정 |
| Evidently | [0.7.23](https://pypi.org/project/evidently/0.7.23/) | 동일 버전으로 고정 |
| MLflow | [3.18.0](https://pypi.org/project/mlflow/3.18.0/) | `>=3.18,<3.19` |
| Feast | [0.68.0](https://pypi.org/project/feast/0.68.0/) | `>=0.68,<0.69` |
| KFP SDK | [2.18.0](https://pypi.org/project/kfp/2.18.0/) | `>=2.18,<2.19` |

이 버전들을 설치하고 `uv.lock`에 고정했다. 학습 시 저장한 모델과 전처리를 Bento로 내보내고 다시 가져와 같은 예측 결과를 내는지 확인했다. 실습 환경에서는 `uv sync --locked`로 같은 의존성을 설치한다.

## Model and Feature Contracts

기존 학습 코드는 OneHotEncoder와 분류기를 하나의 scikit-learn Pipeline으로 저장한다. 서빙에서도 이 전처리를 그대로 사용한다. API에서 범주를 다시 인코딩하거나 별도의 열 목록을 만들어 모델 입력을 바꾸지 않는다.

배포할 모델은 `models:/income-classifier/<version>`으로 지정한다. `candidate` 같은 alias는 모델 선택에 사용하고, 이미지 빌드 전에 숫자 버전으로 확정한다. [MLflow Model Registry](https://mlflow.org/docs/latest/ml/model-registry/workflow/)의 모델 버전과 학습 Run을 통해 피처 정의와 데이터 출처를 확인한다.

피처 조회에는 기존 `income_v1` Feature Service와 `user_id`를 사용한다. 학습과 배치 추론은 과거 시점의 피처를 조회하고, 온라인 API는 Redis 온라인 스토어에서 피처를 조회한다. 필요한 피처가 없거나 자료형이 맞지 않으면 오류를 반환하도록 정의한다.

## Serving with BentoML

[현재 BentoML Service API](https://docs.bentoml.com/en/latest/build-with-bentoml/services.html)는 클래스에 `@bentoml.service`, API 메서드에 `@bentoml.api`를 적용한다. 모델과 피처 스토어 연결은 워커 초기화 시 준비하고 요청마다 재사용한다.

첫 구현은 하나의 Service에서 입력 검증, 피처 조회, 모델 추론, 응답 생성을 처리한다. API 처리와 모델 연산을 독립적으로 확장해야 할 때는 각각을 Service로 정의하고 [`bentoml.depends()`](https://docs.bentoml.com/en/latest/build-with-bentoml/distributed-services.html)로 연결할 수 있다.

```mermaid
flowchart LR
    CLIENT["요청: user_id"] --> API["BentoML Service: 입력 검증"]
    API --> FEAST["Feast: income_v1 피처 조회"]
    REDIS[("Redis 온라인 스토어")] --> FEAST
    FEAST --> MODEL["전처리를 포함한 모델"]
    MODEL --> RESPONSE["예측값, 확률, 모델 버전"]
    RESPONSE --> CLIENT
```

API 응답은 기존 배치 추론과 비교할 수 있도록 사용자 ID, 예측값, 양성 클래스 확률, 모델 버전을 포함한다. 같은 피처와 모델을 사용했을 때 온라인 API와 배치 추론의 결과가 일치하는지 확인한다.

모델은 이미지 빌드 단계에서 가져와 Bento에 포함한다. 서비스 시작 시에는 패키징한 모델을 로드한다. 기존 배치 추론 함수는 호출할 때마다 MLflow에서 모델을 로드하므로, API에서는 모델 로드와 예측 로직을 분리해 사용한다.

## Packaging and Deployment

모델 버전, 코드 커밋, Bento 태그, 이미지 digest를 함께 기록한다. [BentoML의 패키징 흐름](https://docs.bentoml.com/en/latest/get-started/packaging-for-deployment.html)에 따라 Bento를 빌드하고 컨테이너 이미지로 변환한다. `packaging.py`는 현재 Bento 빌드 API에 Python 3.12와 lockfile에서 추출한 의존성을 전달한다. 모델 태그는 Bento 빌드 인자로 저장하므로 가져온 Bento에서 다시 지정할 필요가 없다.

```mermaid
flowchart LR
    MODEL["고정한 MLflow 모델 버전"] --> BUILD["GitLab CI: 테스트와 이미지 빌드"]
    CODE["서비스 코드와 의존성"] --> BUILD
    BUILD --> REGISTRY[("GitLab Container Registry")]
    REGISTRY -->|이미지 digest를 Git에 반영| GIT["Helm 배포 설정"]
    GIT --> ARGO["Argo CD"]
    ARGO --> K8S["Deployment와 Service"]
```

기존 `apps/workloads/income` Helm chart에 서빙 리소스를 추가한다. 모델과 피처 스토어 연결이 준비된 뒤 요청을 받을 수 있도록 readiness 조건을 정의한다. Prometheus와 Grafana에서는 요청 수, 오류율, 지연시간을 확인한다.

실습 브랜치는 계속 `labs/income`을 사용하므로 기존 Argo CD의 `gitopsRevision`도 유지한다. 새 이미지 배포와 이전 버전으로의 복구는 Git에 기록한 이미지 digest를 기준으로 수행한다.

## Data Drift Reports with Evidently

[Evidently의 현재 Report API](https://docs.evidentlyai.com/docs/library/report)를 사용해 기준 데이터와 현재 데이터를 비교한다. 모델을 학습할 때 기준 피처 데이터도 보관하고, 모델 버전과 연결한다. 현재 데이터는 배치 추론 입력이나 일정 기간의 온라인 요청 피처에서 가져온다.

입력은 `Dataset.from_pandas`와 `DataDefinition`으로 정의한다. 기준 데이터와 현재 데이터에 같은 자료형과 열 정의를 적용하고, 모델 입력 피처만 비교 대상으로 선택한다. 사용자 ID와 요청 시각은 실행 추적에 사용한다. 자세한 정의 방법은 [DataDefinition 문서](https://docs.evidentlyai.com/docs/library/data_definition)를 따른다.

8개 범주형 피처에는 PSI를 적용하며 열별 임곗값은 0.1로 정했다. `DriftedColumnsCount`가 계산한 드리프트 피처 비율을 데이터셋 임곗값과 비교한다. `from evidently import Report`와 `DataDriftPreset`으로 보고서를 구성한다. `Report.run()`이 반환한 Snapshot에서 결과를 확인하고 HTML과 JSON으로 저장한다. 보고서를 UI에 누적할 때는 현재 [Workspace 저장 API](https://docs.evidentlyai.com/docs/library/output_formats)의 `add_run`을 사용한다.

드리프트 결과에는 기준 모델 버전, 기준 데이터 버전, 현재 데이터의 기간과 행 수, 비교한 열을 함께 기록한다. 분포가 달라졌다는 결과와 실제 예측 성능 저하는 구분한다. 정답이 확보되면 예측 로그와 연결해 성능을 평가한다.

## Batch and Online Monitoring

배치 파이프라인은 피처 조회 후 `detect_drift`에서 보고서와 수치 지표를 저장한다. 다음 `enforce_drift_policy` 작업은 드리프트가 탐지됐고 `stop_on_drift=True`이면 실패한다. 추론 작업이 이 검사를 기다리므로 검사 실패 시 추론과 결과 저장은 실행되지 않는다. 보고서는 별도 작업에서 이미 저장되어 원인을 확인할 수 있다. 데이터셋 임곗값인 `drift_share`의 기본값은 0.5다.

온라인 API는 요청 피처와 예측 결과를 기록한다. 모니터링 작업은 이 기록을 일정 구간씩 읽어 보고서를 계산한다. 비교할 요청 수와 실행 주기를 정하고, API Pod의 메모리에만 데이터를 모으지 않도록 한다.

```mermaid
flowchart LR
    BATCH["배치 입력 피처"] --> CHECK["Evidently: 드리프트 검사"]
    API["온라인 요청과 예측"] --> LOG[("피처와 예측 로그")]
    LOG --> CHECK
    REF[("모델 버전에 연결한 기준 데이터")] --> CHECK
    CHECK --> REPORT[("HTML과 JSON 보고서")]
    CHECK --> DECISION["검사 결과에 따른 운영 판단"]
```

## Running the Lab

먼저 의존성과 기본 검사를 실행한다.

```bash
uv sync --locked
uv run ruff check src tests
uv run pytest -q
```

기존 4장과 5장의 환경에서 갱신한 이미지로 `jobs/train-job.yaml`을 실행한다. 선택한 모델의 학습 Run에는 `monitoring/reference.parquet`이 추가된다. 이 파일이 없는 이전 모델 버전을 사용하려면 갱신한 학습 코드로 새 버전을 등록해야 한다.

MLflow에 접속할 수 있는 환경에서 등록된 모델 버전을 지정한다. 아래 예시의 `1`은 실제 등록된 버전으로 바꾼다. 로컬에서 패키징한다면 MLflow를 포트 포워딩하고 `MLFLOW_TRACKING_URI`를 해당 주소로 설정한다.

```bash
export INCOME_MODEL_URI=models:/income-classifier/1
uv run python -m income_lab.packaging --model-uri "$INCOME_MODEL_URI"
```

`.local/income/bento`에는 모델과 기준 데이터를 포함한 `income.bento`, 모델 버전과 Bento 태그를 기록한 `manifest.json`, `bento-tag.txt`가 생성된다. 모델 및 기준 데이터의 피처 열이 현재 서비스와 맞는지도 검사한다.

서빙 이미지는 학습에 사용한 환경을 바탕으로 만든다.

```bash
docker build --platform linux/amd64 -t income-lab:ch6 .
docker build --platform linux/amd64 \
  --build-arg INCOME_LAB_IMAGE=income-lab:ch6 \
  -f Dockerfile.serving -t income-serving:ch6 .
```

위 이미지는 x86_64 EKS 노드용이다. ARM Mac에서 컨테이너를 직접 실행해 확인할 때는 두 빌드 명령의 플랫폼을 모두 `linux/arm64`로 지정한다. 로컬에서는 ARM 컨테이너의 API 응답을 확인했다. 이 Mac의 amd64 에뮬레이션에서는 서버 기동 완료를 확인하지 못했으므로, amd64 실행은 실제 x86_64 환경에서 추가로 확인해야 한다.

로컬 API는 패키징한 Bento 태그로 실행한다. Redis와 피처 Registry의 주소 및 접속 정보는 기존 실습 설정을 사용한다.

```bash
uv run bentoml serve "$(cat .local/income/bento/bento-tag.txt)" --port 3000
curl -s http://localhost:3000/predict \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"user-000000"}'
```

응답에는 `user_id`, `predicted_income`, `income_probability`, `model_uri`가 포함된다. 형식이 잘못된 ID는 입력 오류로 처리하고, 피처가 없는 사용자는 404를 반환한다. 예측 요청은 피처와 시각, 모델 버전을 포함한 JSON 로그로 남는다.

## Monitoring Runs

Evidently UI를 직접 실행한다면 별도 터미널에서 다음 명령을 사용한다.

```bash
uv run evidently ui --workspace .local/income/evidently-workspace --port 8000
```

현재 피처가 담긴 Parquet 파일로 보고서를 생성한다. 출력 디렉터리에는 `report.html`, `report.json`, 판정 요약인 `summary.json`이 저장된다. `--workspace-url`을 지정하면 같은 Snapshot을 UI에 올리고 첫 Project에 드리프트 비율 패널을 만든다.

```bash
uv run python -m income_lab.monitoring \
  --model-uri "$INCOME_MODEL_URI" \
  --current .local/income/current.parquet \
  --output .local/income/reports/batch \
  --workspace-url http://localhost:8000
```

`--current`에는 실제 배치 피처 파일을 지정한다. 온라인 요청은 API 로그를 수집한 뒤 `--prediction-logs`로 전달한다. 보고서에는 지정한 모델 버전의 예측만 포함한다.

```bash
kubectl -n kubeflow logs deployment/income-serving --since=1h \
  > .local/income/predictions.log
uv run python -m income_lab.monitoring \
  --model-uri "$INCOME_MODEL_URI" \
  --prediction-logs .local/income/predictions.log \
  --output .local/income/reports/online \
  --workspace-url http://localhost:8000
```

KFP 명세는 이미지 참조를 지정해 컴파일한다.

```bash
INCOME_PIPELINE_IMAGE=income-lab:ch6 uv run python -m income_lab.pipeline
```

실제 클러스터에서는 레지스트리의 이미지 참조를 사용한다. 파이프라인 입력은 `input_uri`, `output_uri`, `model_uri`, `drift_share`, `stop_on_drift`, `workspace_url`이다. UI에 보고서를 쌓으려면 `workspace_url`에 클러스터에서 접근할 수 있는 주소를 전달한다.

## CI and Kubernetes

GitLab CI는 테스트, 학습용 이미지 빌드, 모델 패키징, 서빙 이미지 빌드 순서로 실행한다. `INCOME_MODEL_URI`를 전달하면 모델 패키징과 서빙 이미지 빌드가 활성화된다. 패키징 작업은 MLflow에 접속할 수 있어야 하며 필요한 접속 정보는 GitLab CI 변수로 전달한다.

이미지 빌드에는 [rootless BuildKit](https://docs.gitlab.com/ci/docker/using_buildkit/)을 사용한다. 자체 Runner의 노드와 컨테이너 정책이 BuildKit의 사용자 네임스페이스 및 마운트 작업을 허용해야 한다. 원격 GitLab Runner에서의 실행은 아직 확인하지 않았다.

`build-serving`의 `serving-image.json`에는 이미지 digest가 기록된다. 이를 Helm values의 `serving.image.repository`와 `serving.image.digest`에 반영하고 `serving.enabled=true`로 설정한다. Argo CD가 변경을 반영하면 `income-serving` Deployment와 Service, ServiceMonitor가 생성된다.

`evidently.enabled=true`로 설정하면 PVC를 사용하는 `income-evidently` UI도 생성된다. 클러스터 내부 주소는 `http://income-evidently.kubeflow.svc.cluster.local:8000`이다. 외부에서 확인할 때는 Service를 포트 포워딩한다. 보고서는 PVC에 저장되며 기본 보관 용량은 2Gi다.

## Verification

기본 테스트는 전처리 재사용, 모델 버전 검증, 정상 및 변형 데이터의 드리프트 판정, JSON 요청 로그 추출, KFP 검사 실패 시 추론 중단을 확인한다.

실제 서비스 연결 검사는 별도로 실행한다. 로컬 Redis를 포트 16379에 실행하고 MLflow를 포트 15000에서 실행한 상태여야 한다. 아래 Redis 암호는 이 로컬 검사에서만 사용하는 값이다.

```bash
docker run --rm -d --name income-ch6-redis -p 127.0.0.1:16379:6379 \
  redis:8.8.4-alpine redis-server --requirepass income-local-test
```

별도 터미널에서 로컬 MLflow를 실행한다.

```bash
mkdir -p .local/income
uv run mlflow server --host 127.0.0.1 --port 15000 \
  --backend-store-uri sqlite:///.local/income/mlflow-test.db \
  --artifacts-destination .local/income/mlflow-artifacts \
  --allowed-hosts '127.0.0.1:*,localhost:*'
```

서버가 준비되면 통합 검사를 실행한다.

```bash
INCOME_E2E=1 uv run pytest -q tests/test_end_to_end.py
```

이 검사는 원본 데이터 중 2,000행으로 모델을 학습하고, 실제 Feast와 Redis에서 피처를 조회한다. Bento를 내보내 새 저장소로 가져온 뒤 API의 예측값과 확률을 기존 추론 결과와 비교한다. 누락된 피처의 404 응답과 `/metrics`, 요청 로그도 확인한다. 통합 검사가 끝나면 로컬 테스트용 Redis와 MLflow를 종료한다.

통합 검사를 포함한 9개 테스트가 통과했다. 정상 데이터와 변형 데이터의 보고서를 자체 Evidently UI에 업로드하고 드리프트 비율 패널 생성도 확인했다. amd64 및 ARM 이미지 빌드와 ARM 컨테이너의 예측 응답, 404 응답, 메트릭 엔드포인트를 확인했다. Helm은 서빙과 UI를 함께 활성화한 상태로 lint와 렌더링을 통과했다. EKS 배포와 원격 KFP 및 GitLab CI 실행은 환경 구성 후 확인해야 한다.

## Version Changes and Lab Adaptations

실습에서는 클래스 기반 BentoML Service와 현재 Evidently API를 사용한다. 책의 Runner를 별도 구성하지 않으며, Yatai가 맡던 이미지 빌드와 배포는 기존 GitLab CI 및 GitOps 구성으로 연결한다. 모델 상태는 MLflow alias와 tag로 관리하고 배포할 모델 버전은 고정한다.
