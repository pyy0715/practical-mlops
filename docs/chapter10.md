# Model Inference and Serving

## From Validated Models to Inference APIs

8장과 9장에서는 객체 탐지 모델을 학습하고, 검증을 거쳐 가중치와 평가 지표를 남기는 흐름을 살펴봤다. 10장에서는 이 산출물을 실제 요청에 응답하는 서비스로 만드는 과정을 다룬다. 객체 탐지에서는 이미지 입력과 탐지 결과의 형식을 정하고, 영화 추천에서는 사용자와 영화의 ID 매핑을 서빙에도 적용한다.

```mermaid
flowchart LR
    TRAIN["모델 학습과 검증"] --> MODEL["배포할 모델 버전 선택"]
    MODEL --> PACKAGE["모델과 서빙 코드를 패키징"]
    PACKAGE --> SERVE["추론 API 배포"]
    CLIENT["클라이언트"] <-->|"요청과 응답"| SERVE
    SERVE --> MONITOR["서비스 상태와 예측 품질 관측"]
```

셀프서비스 배포 환경에서는 모델 개발자가 비프로덕션 환경에 직접 모델을 올려 API 동작과 자원 사용량을 확인할 수 있다. 모델 버전과 검증 결과를 넘겨받은 ML 엔지니어는 같은 산출물로 프로덕션 배포와 트래픽 전환을 진행한다. 문제가 생기면 이전 배포 버전으로 되돌릴 수 있도록 배포한 모델과 이미지를 기록한다.

## What Changes When Deploying a Model

기존 코드 테스트와 CI/CD에 모델, 데이터, 실행 환경에 대한 검증을 더한다. 같은 가중치를 써도 전처리나 클래스 매핑이 바뀌면 결과가 달라질 수 있기 때문이다. 오프라인 품질 지표로 배포 후보를 고른 뒤, 스모크 테스트로 실행 환경에서 모델을 불러오고 API가 예상한 형식으로 응답하는지 확인한다.

| 운영 조건 | 확인할 내용 |
| --- | --- |
| 추론 방식 | 온라인 추론의 응답 시간과 동시 요청 수, 오프라인 배치 추론의 처리량과 완료 시점 |
| 입력과 출력 | 입력 형식, 전처리, 클래스와 좌표의 의미, 오류 응답 |
| 실행 자원 | 워커마다 필요한 CPU, GPU와 메모리, 동시 요청 한도와 타임아웃 |
| 모델 수명 주기 | 재학습과 평가 기준, 배포 버전 기록, 이전 버전으로 복구하는 방법 |
| 운영 관측 | 요청 오류와 지연, 입력과 예측의 분포 변화, 정답 확보 후 모델 성능 |
| 데이터 보호 | 운영 로그에 남길 요청 정보, 보관 범위와 접근 권한 |

오프라인 배치 추론은 저장된 데이터를 일정에 맞춰 처리하고 결과를 저장한다. 온라인 추론은 요청마다 응답을 돌려준다. 온라인 요청을 짧은 시간 동안 모아 한 번에 추론하는 방식이 마이크로배칭이다. BentoML의 [적응형 배칭](https://docs.bentoml.com/en/latest/get-started/adaptive-batching.html)은 요청량과 처리 시간에 따라 배치 크기와 대기 시간을 조정한다. 배칭을 적용할 때는 처리량이 얼마나 늘었는지와 응답이 지연 시간 목표 안에 드는지를 함께 본다.

## Designing a BentoML Service

BentoML의 클래스 기반 API에서는 `@bentoml.service`로 서비스와 워커 설정을 정의하고, `@bentoml.api`로 추론 메서드를 노출한다. 모델 로딩을 서비스의 `__init__()`에 두면 각 워커가 시작할 때 모델을 불러와 이후 요청에서 재사용한다. 메서드의 [입력과 출력 타입](https://docs.bentoml.com/en/latest/build-with-bentoml/iotypes.html)을 지정하면 BentoML이 HTTP 요청을 Python 객체로 읽고 그 결과를 HTTP 응답으로 변환한다.

API 처리와 추론에 필요한 자원이 다르면 두 역할을 별도 Service로 두고 [`bentoml.depends()`](https://docs.bentoml.com/en/latest/build-with-bentoml/distributed-services.html)로 연결할 수 있다. 예를 들어 API는 CPU에서 이미지 검증과 응답 생성을 맡고, 모델 Service는 GPU에서 추론을 수행한다. 이 경우 두 Service의 워커 수를 따로 조정할 수 있다. 워커를 늘릴 때는 처리량과 함께 모델 복제에 필요한 메모리도 확인한다.

여러 연산을 연결할 때는 전처리 결과를 기다린 뒤 서로 독립적인 추론을 동시에 요청할 수 있다. 비동기 호출의 결과를 기다리는 동안 API 서버는 다른 요청을 처리할 수 있다. 각 모델이 실제로 처리하는 요청 수는 워커 수, 하드웨어와 배치 방식에 따라 달라진다.

[교재의 YOLOv8 코드](https://github.com/practical-mlops/object-detection-project/blob/main/serving/service.py)에서는 BentoML 1.1.6의 `Service`와 `Runner`가 API 처리와 모델 실행을 각각 맡는다. [Runner 전환 안내](https://docs.bentoml.com/en/latest/build-with-bentoml/services.html#convert-legacy-runners-to-a-service)에서는 1.2부터 도입된 클래스 기반 Service에서 같은 역할을 어떻게 연결하는지 보여준다.

## Defining the Object Detection API

객체 탐지 서비스는 검증을 마친 YOLOv8 가중치로 이미지 한 장을 처리하도록 설계한다. 두 경로 모두 이미지 파일의 바이트를 HTTP 요청 본문으로 받는다. BentoML에서는 이미지 타입을 위치 전용 인자로 선언해 이런 요청을 처리할 수 있다. 검증에서 사용한 전처리를 적용한 뒤 탐지 결과를 다음 형식으로 반환한다. 교재 저장소 코드의 추론 경로는 `/invocation`이며, 여기서는 실습에 사용할 경로를 `/inference`로 정한다.

| 경로 | 입력 | 응답 |
| --- | --- | --- |
| `POST /inference` | 이미지 한 장 | 클래스 이름과 번호, 신뢰도, 원본 이미지 기준 경계 상자 좌표를 담은 JSON 목록 |
| `POST /render` | 이미지 한 장 | 경계 상자, 레이블과 신뢰도를 그린 PNG 이미지 |

좌표 형식은 원본 이미지의 픽셀을 기준으로 `x1, y1, x2, y2`로 정한다. 탐지 결과가 없으면 `/inference`는 빈 배열을 반환하고, `/render`는 상자가 없는 이미지를 반환한다. 손상된 이미지와 지원하지 않는 형식은 입력 오류로 처리한다. 두 경로를 비교할 때는 같은 체크포인트와 전처리 조건을 사용한다.

`/render`에서는 Ultralytics의 [추론 결과 객체](https://docs.ultralytics.com/modes/predict/#working-with-results)가 제공하는 `plot()`으로 상자와 레이블을 그릴 수 있다. 결과를 메모리에서 인코딩하면 요청마다 출력 파일을 만들고 다시 읽는 과정이 줄어든다. 신뢰도는 모델이 탐지에 부여한 점수이며, 정답 확률로 해석하려면 별도의 보정과 평가가 필요하다.

## Health Checks and Inference Monitoring

BentoML이 기본으로 제공하는 [헬스 엔드포인트](https://docs.bentoml.com/en/latest/build-with-bentoml/observability/monitoring-and-data-collection.html#built-in-monitoring-endpoints)를 Kubernetes Deployment의 프로브에 연결하면 컨테이너 재시작과 트래픽 수신 여부를 각각 제어할 수 있다. 시작 시간이 긴 모델에는 [startup probe](https://kubernetes.io/docs/concepts/workloads/pods/probes/#startup-probe)를 설정해 초기화가 끝날 때까지 다른 프로브의 시작을 늦춘다.

| 검사 | 연결할 경로 | 동작 |
| --- | --- | --- |
| Liveness | `/livez` 또는 같은 핸들러를 사용하는 `/healthz` | 연속 실패가 기준 횟수에 도달하면 컨테이너 재시작 |
| Readiness | `/readyz` | 준비되지 않은 Pod를 Service의 트래픽 대상에서 제외 |
| Startup | 초기화 완료를 판단할 경로 | 통과할 때까지 liveness와 readiness 검사 보류, 연속 실패가 기준 횟수에 도달하면 컨테이너 재시작 |

프로브로 컨테이너 상태를 점검하고, 대표 이미지 요청으로 모델 로딩, 입력 처리와 응답 형식을 확인한다. 운영 중에는 Prometheus가 BentoML의 [`/metrics` 엔드포인트](https://docs.bentoml.com/en/latest/build-with-bentoml/observability/metrics.html)에서 지표를 수집한다. 이 지표로 요청 수와 오류율, 지연 시간을 본다. `/render`에는 이미지 인코딩 시간이 추가되므로 경로별로 지연 시간을 비교한다. 요청 ID와 모델 버전을 기록하면 어느 배포에서 변화가 시작됐는지 추적할 수 있다. 신분증 원본과 렌더링 결과는 일반 요청 로그에서 제외한다.

[6장의 예측 모니터링 흐름](chapter6.md#monitoring-batch-and-online-predictions)을 객체 탐지에도 적용할 수 있다. 입력 해상도, 이미지당 탐지 수, 신뢰도 분포는 정답이 들어오기 전에도 비교할 수 있다. 정답 레이블이 확보되면 예측과 짝지어 정밀도, 재현율과 mAP를 계산한다. 분포가 변했을 때는 정답이 있는 데이터에서 성능도 달라졌는지 살펴본다.

## Packaging and Deploying a Bento

Bento는 서빙 코드와 실행에 필요한 설정을 묶는 배포 단위다. [BentoML의 패키징 절차](https://docs.bentoml.com/en/latest/get-started/packaging-for-deployment.html)에서는 서비스의 런타임 설정으로 의존성을 지정하고, 빌드 결과인 Bento 태그를 사용해 컨테이너 이미지를 만든다. 빌드 설정은 `bentofile.yaml`에도 작성할 수 있다. Model Store에 저장한 가중치를 Bento에 포함하려면 서비스 클래스에서 버전을 고정한 [`BentoModel`](https://docs.bentoml.com/en/latest/build-with-bentoml/model-loading-and-management.html)로 선언한다. 워커는 시작할 때 그 파일을 읽어 모델을 초기화한다.

로컬 서비스와 컨테이너에 같은 이미지 요청을 보내 응답 형식을 비교한다. 학습 체크포인트가 서빙 환경의 Ultralytics와 PyTorch 조합에서 로드되는지 먼저 확인하고, 배포할 노드의 CPU 아키텍처와 GPU 런타임에 맞춰 이미지를 빌드한다.

[3장의 GitOps 흐름](chapter3.md#delivery-and-observability)에 연결하면 CI에서 모델을 포함한 이미지를 빌드하고 스모크 테스트를 실행할 수 있다. 통과한 이미지의 digest를 Git의 Helm 설정에 반영하면 Argo CD가 동기화할 때 해당 이미지를 배포한다. 학습 실행 ID, 가중치 체크섬 또는 모델 버전, 코드 커밋, Bento 태그와 이미지 digest를 연결해 두면 문제 발생 시 이전 모델과 코드를 함께 되돌릴 수 있다.

## Serving an MLflow Model with BentoML

영화 추천 모델의 학습 지표와 모델 버전은 MLflow에 기록한다. [교재의 영화 추천 코드](https://github.com/practical-mlops/movie-recommender-project/blob/main/serving/service.py)는 이미 평가한 영화의 목록을 받으면 해당 영화를 후보에서 제외하고, 점수가 높은 영화의 내부 아이템 ID를 반환한다. 실습에서 원본 영화 ID를 요청과 응답에 쓰려면 학습 때 사용한 매핑으로 ID를 변환해야 한다. 알 수 없는 사용자나 후보 수보다 큰 `top_k`를 받았을 때의 응답도 API 계약에 포함한다.

```mermaid
flowchart LR
    TRAIN["추천 모델 학습과 검증"] --> REGISTRY["MLflow Model Registry"]
    REGISTRY -->|"alias가 가리키는 버전 조회"| BUILD["빌드에서 모델 버전 확정"]
    BUILD --> BENTO["버전이 고정된 모델과 추천 API를 패키징"]
    BENTO --> API["추천 요청 처리"]
```

MLflow의 [모델 alias](https://mlflow.org/docs/latest/ml/model-registry/workflow/)는 특정 버전을 가리키는 이름이다. 서비스 워커가 시작될 때마다 alias를 조회하면 그 사이에 alias가 바뀌어 서로 다른 모델이 로드될 수 있다. 빌드할 때 alias에서 버전 번호를 확인하고, [`bentoml.mlflow.import_model()`](https://docs.bentoml.com/en/latest/examples/mlflow.html)에 `models:/<name>/<version>`을 넘겨 해당 모델을 BentoML Model Store에 저장한다. 서비스에서 그 모델 태그를 참조하면 같은 Bento의 워커가 같은 모델 버전으로 시작한다.

## Serving Directly with MLflow

MLflow의 기본 서버는 `python_function` flavor로 실행할 수 있는 모델을 제공한다. 추천 모델이 사용자와 영화 쌍의 점수만 계산하는 형태라면, 사용자 ID 매핑, 후보 선택과 `top_k` 로직을 PyFunc 래퍼의 `predict()`에 담아 서버가 호출할 수 있게 한다. 모델을 기록할 때 입력 시그니처와 요청 예제를 함께 저장하면 배포한 서버에서도 그 형식으로 테스트할 수 있다.

[`mlflow models serve`](https://mlflow.org/docs/latest/ml/deployment/deploy-model-locally/)는 지정한 모델을 불러와 REST 엔드포인트를 제공한다. `/health`는 서버가 응답하는지 확인하는 데 쓰고, `POST /invocations`는 모델 시그니처에 맞는 입력으로 예측을 수행한다.

## Choosing a Serving Approach

| 도구 | 방식 | 적용할 상황 |
| --- | --- | --- |
| BentoML | 사용자 정의 API와 모델 실행 환경을 Bento로 패키징 | 이미지와 JSON 등 여러 응답 형식을 제공하거나 여러 모델을 연결할 때 |
| MLflow Serving | PyFunc로 불러올 수 있는 MLflow 모델을 표준 추론 API로 제공 | 확정된 입력과 출력으로 모델의 예측을 확인하거나 제공할 때 |
| KServe | Kubernetes에서 `InferenceService`와 `ServingRuntime`으로 모델 서빙 관리 | 여러 모델의 런타임, 리소스와 확장 정책을 클러스터에서 표준화할 때 |

KServe의 Standard 모드는 일반 Kubernetes 리소스를 사용한다. Knative 모드에서는 [요청 기반 오토스케일링](https://kserve.github.io/website/docs/model-serving/predictive-inference/autoscaling/kpa-autoscaler)으로 복제본 수를 조정한다. `minReplicas`를 0으로 설정하면 요청이 없을 때 복제본을 모두 내릴 수 있다. 이후 새 요청으로 다시 기동하면 컨테이너 시작과 모델 로딩으로 첫 응답이 지연될 수 있다.
