# Model Training and Validation: Part 1

## From Prepared Data to Validated Models

7장에서는 이미지와 레이블을 확인하고 학습, 검증, 테스트 데이터로 나눴다. 8장에서는 이 데이터를 받아 모델을 학습하고, 평가 지표와 가중치를 파이프라인 산출물로 남긴다. 학습이 끝났다는 사실과 다음 단계로 보낼 품질을 확보했다는 판단을 구분해야 한다.

이번 장의 대상은 YOLOv8을 이용한 신분증 객체 탐지다. 데이터 준비 뒤에 학습과 검증 컴포넌트를 연결하고, 저장된 가중치를 다시 불러와 추론 결과를 확인한다. 영화 추천 모델 학습, PV를 이용한 데이터 전달, MLflow와 TensorBoard 연동은 9장에서 이어진다.

```mermaid
flowchart LR
    PREP["7장: 다운로드와 데이터 분리"] --> TRAIN["학습 컴포넌트"]
    TRAIN --> MODEL[("best.pt와 데이터 설정")]
    MODEL --> VALID["검증 컴포넌트: 지표와 보고서"]
    PREP -->|검증 Dataset| VALID
    VALID --> GATE{"품질 기준 충족?"}
    GATE -->|통과| NEXT["모델 등록·배포 등 후속 단계"]
    GATE -->|미달| STOP["중단하고 결과 확인"]
```

그림의 게이트는 실습에서 추가한 검증 정책이다. 책의 기본 검증 컴포넌트는 지표를 기록하며, 임계값에 따른 중단이나 모델 배포까지 구현하지는 않는다.

## Modular Training Components

학습을 컴포넌트로 만들면 데이터 준비 파이프라인에 연결하고, 실행마다 같은 인터페이스를 사용할 수 있다. 노트북의 실행 순서나 메모리에 남은 변수 대신 코드와 입력 데이터, 실행 환경으로 학습 조건을 표현한다.

| 구분 | 학습 컴포넌트의 계약 |
| --- | --- |
| 데이터 입력 | 이미지와 레이블을 포함한 train, validation, test Dataset |
| 설정 입력 | epochs, batch, 모델 이름 등 실행 시 바꿀 Parameter |
| 모델 출력 | 학습된 가중치를 담은 Model |
| 설정 출력 | 데이터 위치와 클래스 정의를 담은 Artifact |
| 추가 기록 | 코드와 데이터 버전, 이미지 digest, 난수 시드, 학습 설정과 로그 |

컨테이너만 사용한다고 학습이 완전히 재현되는 것은 아니다. 이미지 태그나 패키지 버전, 원본 데이터가 바뀌면 결과도 달라질 수 있다. 초기 가중치와 분할 목록까지 고정하고, 하드웨어나 비결정적 연산에 따른 차이도 기록한다.

테스트 데이터는 최종 성능 확인에 사용한다. 학습 컴포넌트에 경로를 전달해 설정 파일에 포함하더라도, 가중치 업데이트와 최적 모델 선택에는 사용하지 않는다. 검증 데이터는 학습 중 성능 확인과 `best.pt` 선택에 사용되므로, 검증 점수만으로 일반화 성능을 판단하지 않는다.

## Configuring a Custom YOLO Dataset

[Ultralytics의 객체 탐지 데이터 형식](https://docs.ultralytics.com/datasets/detect/)은 데이터 위치와 클래스 이름을 YAML에 정의한다. 이번 모델은 `id_card` 한 클래스를 탐지한다.

```yaml
path: /dataset
train: train/images
val: val/images
test: test/images
names:
  0: id_card
```

이미지 경로에 대응하는 `labels` 디렉터리에 같은 이름의 레이블 파일을 둔다. 레이블 한 줄은 `class_id x_center y_center width height`이며 좌표와 크기는 이미지 너비와 높이로 정규화한다.

```text
/dataset/
├── train/
│   ├── images/card_001.jpg
│   └── labels/card_001.txt
├── val/
│   ├── images/card_002.jpg
│   └── labels/card_002.txt
└── test/
    ├── images/card_003.jpg
    └── labels/card_003.txt
```

KFP에서는 세 Dataset이 서로 다른 아티팩트 경로로 들어올 수 있다. 이때는 하나의 `/dataset` 아래에 있다고 가정하지 않고, 각 입력의 `.path`에 `images`를 붙여 YAML을 만든다. `names`의 클래스 ID와 레이블 파일의 클래스 ID도 일치해야 한다.

## Training Loops and Hyperparameters

[YOLO 학습 API](https://docs.ultralytics.com/modes/train/)는 사전 학습된 가중치를 불러와 커스텀 데이터로 학습하는 흐름을 제공한다. 다음은 학습 호출의 핵심 부분이다.

```python
from ultralytics import YOLO

model = YOLO("yolov8n.pt")
model.train(
    data="custom_data.yaml",
    imgsz=640,
    epochs=1,
    batch=8,
    project="/tmp/runs",
    name="yolov8n_custom",
)
```

한 epoch는 학습 데이터 전체를 한 번 순회하는 단위다. 배치는 한 번에 처리하는 샘플 묶음이고, iteration은 배치 하나를 처리하는 단위다. 이번 전체 데이터 실습에서는 학습 이미지 4,206장과 batch 8로 epoch당 526번의 학습 반복이 기록됐다. 마지막 배치를 버리지 않는 단일 학습 작업이라면 `ceil(4206 / 8) = 526`으로 계산할 수 있다.

```mermaid
flowchart TD
    CONFIG["하이퍼파라미터와 초기 가중치"] --> EPOCH["epoch 시작"]
    EPOCH --> BATCH["다음 배치 읽기"]
    BATCH --> STEP["예측 → 손실 계산 → 역전파와 가중치 갱신"]
    STEP --> MORE{"남은 배치?"}
    MORE -->|있음| BATCH
    MORE -->|없음| VAL["검증 데이터로 평가하고 체크포인트 저장"]
    VAL --> AGAIN{"다음 epoch?"}
    AGAIN -->|진행| EPOCH
    AGAIN -->|종료| BEST["선택된 best.pt 출력"]
```

| 설정 | 의미 | 조정할 때 확인할 내용 |
| --- | --- | --- |
| model | 모델 구조와 초기 가중치 | 정확도, 추론 지연, 메모리, 학습 비용 |
| data | 데이터 설정 YAML | 분할 경로, 클래스 정의, 데이터 버전 |
| imgsz | 입력 이미지 크기 | 작은 객체의 탐지 품질과 연산량, 리사이즈와 패딩 방식 |
| epochs | 전체 데이터 순회 횟수 | 검증 성능의 변화와 학습 시간 |
| batch | 배치당 이미지 수 | 메모리, 처리량, 가중치 갱신 횟수 |
| optimizer | 가중치 갱신 방법 | 수렴 양상, 학습률, 라이브러리의 자동 선택 규칙 |
| project / name | 학습 산출물 위치와 실행 이름 | 실행 간 경로 충돌과 보관 범위 |
| val / save | 학습 중 검증과 체크포인트 저장 | 최적 모델 선택과 결과 분석에 필요한 기록 |

자료의 `epochs=20`, `batch=4`는 책에 제시된 설정값이며 라이브러리의 보편적인 기본값으로 간주하지 않는다. `optimizer=auto`의 선택 규칙도 버전에 따라 확인해야 한다. 실제 실행 로그에서 선택된 옵티마이저와 학습률을 기록한다.

[YOLOv8](https://docs.ultralytics.com/models/yolov8/)은 n, s, m, l, x 등 여러 크기를 제공한다. 이번에는 계산량이 작은 Nano로 데이터와 파이프라인이 연결되는지 먼저 확인한다. 더 큰 모델을 선택할 때는 같은 평가 데이터와 실행 장비에서 품질, 속도, 메모리를 비교한다. 공개 벤치마크 수치만으로 신분증 탐지 성능을 예상하기는 어렵다.

`best.pt`는 검증 성능에 따라 선택된 체크포인트다. 마지막 epoch의 가중치와 같을 필요는 없고, 설정한 epoch 안에서의 최선이라는 의미다. epoch를 늘린다고 성능이 계속 개선되는 것도 아니다.

## Choosing a KFP Component Type

KFP 컴포넌트는 실행 코드를 어디에 두는지, 의존성을 언제 준비하는지에 따라 선택한다. [Container Component](https://www.kubeflow.org/docs/components/pipelines/user-guides/components/container-components/)와 [Containerized Python Component](https://www.kubeflow.org/docs/components/pipelines/user-guides/components/containerized-python-components/)는 이름이 비슷하지만 작성 방식이 다르다.

| 방식 | 코드와 실행 환경 | 적합한 상황 |
| --- | --- | --- |
| Lightweight Python | `@dsl.component`; 함수 코드를 실행하고 필요하면 `packages_to_install`로 pip 설치 | 작고 독립적인 Python 처리 |
| Containerized Python | `@dsl.component(target_image=...)`; KFP 빌드 과정에서 코드와 의존성을 이미지에 포함 | 여러 모듈을 쓰는 Python 코드를 이미지로 배포 |
| Container | `@dsl.container_component`; `ContainerSpec`으로 이미지, 명령, 인수를 지정 | 기존 CLI 실행, 다른 언어, 시스템 패키지 설치 등 실행 명령 제어 |

`packages_to_install`은 Python 패키지를 설치하는 옵션이다. OpenCV가 요구하는 공유 라이브러리처럼 OS 패키지가 필요하면 해당 패키지를 포함한 이미지를 사용하거나, 컨테이너 명령에서 설치한다. `@dsl.component` 자체가 시스템 의존성을 가진 이미지를 사용할 수 없는 것은 아니다.

책에서는 `python:3.11-slim` 컨테이너에서 apt와 pip를 실행하고, heredoc으로 `/train.py`를 만든 뒤 CLI 인수를 전달한다. 별도 Dockerfile 없이 동작을 확인할 수 있지만, 작업마다 설치 비용이 들고 패키지 저장소의 변경에도 영향을 받는다. 반복 운영할 단계에서는 설치가 끝난 이미지를 빌드하고 digest를 고정하는 편이 환경을 관리하기 쉽다.

학습 스크립트는 인수 파싱, 데이터 YAML 작성, `model.train()`, `best.pt`의 출력 경로 복사로 구성한다. 셸에 파라미터를 넘길 때는 명령 문자열에 값을 직접 삽입하기보다 위치 인수로 전달하고 따옴표로 감싼다. `bash -c`에서는 명령 문자열 다음 첫 인수가 `$0`이므로, 호출 규약을 명시해야 한다. heredoc의 종료 구분자 `EOF`도 셸 문법에 맞는 위치에 있어야 한다.

## Preserving Training Artifacts

학습 디렉터리에 파일이 만들어지는 것과 KFP 아티팩트로 보관되는 것은 별개다. [KFP 아티팩트](https://www.kubeflow.org/docs/components/pipelines/user-guides/data-handling/artifacts/)의 `.path`는 컴포넌트에서 읽고 쓸 경로이고, `.uri`는 저장소 위치다. 보관할 파일을 선언된 출력 경로에 기록해야 다음 Task나 실행 이후에 사용할 수 있다.

| 산출물 | 보관 목적 | 이번 실습에서의 결과 |
| --- | --- | --- |
| `model_output/best.pt` | 추론과 후속 평가 | Model 출력에 약 6.5MB 가중치 저장 |
| `data_yaml/data.yaml` | 클래스와 데이터 경로 확인 | Artifact 출력에 저장 |
| 혼동 행렬, PR 곡선, 추론 샘플, 학습 이력 | 오류 분석과 학습 과정 확인 | 학습 프로젝트 디렉터리는 출력에 포함되지 않아 보관되지 않음 |
| 검증 수치와 보고서 | 실행 간 성능 비교 | Metrics와 별도 보고서 출력으로 기록 |

Ultralytics가 생성하는 분석 파일까지 남기려면 프로젝트 디렉터리를 별도 출력으로 선언하거나 보관할 파일을 출력 경로로 복사한다. `project`를 모델 출력의 부모 경로로 설정했다고 그 아래의 모든 디렉터리가 자동으로 업로드되지는 않는다.

가중치와 함께 클래스 매핑, 입력 크기, 전처리, 라이브러리 버전도 보관한다. YAML에 적힌 학습 당시의 절대 경로는 다른 Pod나 로컬 환경에서 사용할 수 없을 수 있다. 설정 파일을 보관하는 것과 데이터를 새 실행에 연결하는 작업을 구분해야 한다.

## Validation Metrics and Dataset Paths

[YOLO 검증 API](https://docs.ultralytics.com/modes/val/)의 `model.val()`로 지표를 계산하고 `Metrics.log_metric()`으로 KFP에 기록한다. 학습 중 검증과 별도 검증 Task의 이미지 크기, 배치, 라이브러리 버전을 맞춰야 차이를 해석하기 쉽다.

| 지표 | 의미 |
| --- | --- |
| IoU | 예측 박스와 정답 박스의 교집합 면적 / 합집합 면적 |
| Precision | 탐지 결과 중 정답으로 매칭된 비율 |
| Recall | 정답 객체 중 탐지한 비율 |
| AP | 신뢰도 임계값을 바꿔 얻은 정밀도·재현율 곡선을 바탕으로 계산한 값 |
| mAP50 / mAP75 | IoU 기준 0.50 / 0.75에서 클래스별 AP를 평균한 값 |
| mAP50-95 | IoU 0.50부터 0.95까지 0.05 간격의 AP를 클래스와 기준에 걸쳐 평균한 값 |

IoU가 0.68인 박스는 IoU 0.50 기준을 통과하지만 0.75 기준은 통과하지 못한다. 탐지 평가는 위치뿐 아니라 클래스와 정답 매칭도 확인한다. 신뢰도 0.9가 실제 정답 확률 90%를 보장하는 것은 아니며, 평균 신뢰도만 높여서는 놓친 객체나 잘못된 위치를 파악하기 어렵다.

다음은 검증 컴포넌트의 핵심 예시다. 학습 시 저장한 YAML에서 클래스 정의를 읽되, 검증 경로는 현재 입력 아티팩트로 다시 연결한다. 이미지와 패키지 버전은 자료의 검증 환경을 따른다.

```python
from kfp import dsl
from kfp.dsl import Artifact, Dataset, Input, Metrics, Model, Output


@dsl.component(base_image="ultralytics/ultralytics:8.0.194-cpu")
def validate_model(
    data_yaml: Input[Artifact],
    model: Input[Model],
    validation_dataset: Input[Dataset],
    metrics: Output[Metrics],
):
    import os
    import yaml
    from ultralytics import YOLO

    with open(os.path.join(data_yaml.path, "data.yaml")) as file:
        config = yaml.safe_load(file)
    config.pop("path", None)
    config["val"] = os.path.join(validation_dataset.path, "images")
    with open("/tmp/validation_data.yaml", "w") as file:
        yaml.safe_dump(config, file)

    detector = YOLO(os.path.join(model.path, "best.pt"))
    result = detector.val(
        data="/tmp/validation_data.yaml",
        split="val",
        imgsz=640,
        batch=1,
    )
    metrics.log_metric("map50-95", float(result.box.map))
    metrics.log_metric("map50", float(result.box.map50))
    metrics.log_metric("map75", float(result.box.map75))
```

자료의 첫 검증 실행에서는 학습 당시 YAML 경로로도 데이터를 읽을 수 있었다. 그러나 기존 모델을 가져와 다른 URI의 검증 데이터에 연결한 게이트 실험에서는 `FileNotFoundError`가 발생했다. 현재 `validation_dataset.path/images`로 설정을 다시 작성해 해결했다. 입력에 Dataset을 선언하는 것만으로 YAML 속 경로가 자동으로 바뀌지는 않는다.

KFP UI의 Run output과 출력 Metrics 아티팩트에서 수치를 확인한다. 실행 이름만으로 비교하기보다 데이터 버전, 코드, 학습 설정과 평가 조건을 함께 확인한다. Markdown 보고서나 곡선은 수치가 달라진 이유를 분석하는 데 보탬이 된다.

## Connecting Training and Validation

학습 Task의 Model과 설정 Artifact를 검증 Task에 전달한다. 검증 데이터도 분할 Task에서 직접 연결하면 KFP가 이 의존성을 명세에 기록한다. 다음은 앞에서 정의한 컴포넌트를 연결하는 부분이다.

```python
@dsl.pipeline(name="yolo-training-and-validation")
def pipeline(epochs: int = 1, batch: int = 8, random_state: int = 42):
    download_op = download_dataset()
    split_op = split_dataset(
        random_state=random_state,
        input_dataset=download_op.outputs["output_dataset"],
    )
    train_op = train_model(
        epochs=epochs,
        batch=batch,
        yolo_model_name="yolov8n_custom",
        train_dataset=split_op.outputs["train_dataset"],
        validation_dataset=split_op.outputs["validation_dataset"],
        test_dataset=split_op.outputs["test_dataset"],
    )
    validate_model(
        data_yaml=train_op.outputs["data_yaml"],
        model=train_op.outputs["model_output"],
        validation_dataset=split_op.outputs["validation_dataset"],
    )
```

출력을 입력으로 연결하면 실행 순서가 정해지므로 별도의 `.after()`가 필요하지 않다. 파이프라인을 컴파일해 업로드한 뒤에는 파라미터, Task 연결, 자원 설정과 로그를 확인한다. 검증 수치를 기록하기만 하는 구성에서는 낮은 점수를 얻어도 실행 상태가 `SUCCEEDED`일 수 있다.

## Reusing Prepared Data with Importers

반복 실험마다 원본을 다운로드하고 분할하면 학습 조건을 바꾸기 전에 많은 시간을 쓰게 된다. 자료에서는 기존 분할 산출물을 MinIO의 고정 경로로 복사하고 [Importer Component](https://www.kubeflow.org/docs/components/pipelines/user-guides/components/importer-component/)로 연결했다.

```python
train_data = dsl.importer(
    artifact_uri=train_uri,
    artifact_class=dsl.Dataset,
    reimport=False,
)
# validation과 test도 각각 importer를 만들고 .output을 학습 입력에 연결한다.
```

```mermaid
flowchart LR
    STORE[("저장된 train / validation / test 분할")]
    STORE --> TR["train importer"]
    STORE --> VA["validation importer"]
    STORE --> TE["test importer"]
    TR --> TRAIN["학습"]
    VA --> TRAIN
    TE --> TRAIN
    TRAIN --> VALID["검증 또는 게이트"]
    VA --> VALID
```

Importer는 저장된 데이터를 KFP 아티팩트로 연결한다. `reimport=False`는 같은 URI의 기존 임포트 기록을 재사용할 수 있게 하는 설정이며, 데이터 전송 비용이 없어지거나 파일 내용이 고정된다는 뜻은 아니다. 실습에서도 전체 파일 개수를 확인하는 Task에 약 148초가 걸렸고, 입력 데이터를 준비하는 시간이 포함됐다.

자료의 고정 경로는 `minio://mlpipeline/datasets/od/split/{train,validation,test}_dataset`이다. 분할 복사본은 약 17GB를 추가로 사용했고, 기존 run을 삭제해도 남도록 관리했다. 장기적으로는 경로에 데이터 버전을 넣고 분할 비율, 시드, 파일 목록과 체크섬을 연결해야 한다. 같은 URI의 내용을 덮어쓰면 이전 학습의 입력을 복원하기 어렵다.

[KFP 캐시](https://www.kubeflow.org/docs/components/pipelines/user-guides/core-functions/caching/)는 이전 Task의 실행 결과를 재사용하는 기능이다. 자료에서는 7장 컴포넌트를 그대로 가져와 캐시를 켰지만 다운로드와 분할이 다시 실행됐고 원인은 확인하지 못했다. Importer 방식은 저장된 분할을 명시적으로 선택한 해결책이다. 데이터 분할 조건을 바꾸려면 새 분할을 생성해야 한다.

## Lab Results and Runtime Costs

아래 수치와 실행 상태는 제공된 2026년 11월 8일 스터디 기록을 정리한 것이다. 이 문서 작성 과정에서 클러스터 실행이나 원본 로그를 재검증하지는 않았다. 환경은 remote kind `book-env`, KFP 백엔드 2.4.1 / SDK 2.9.0, CPU 16코어이며 GPU는 사용하지 않았다. 학습은 Ultralytics 8.4.207 / torch 2.15.0+cpu, 별도 검증은 Ultralytics 8.0.194 CPU 이미지로 수행했다.

| 단계 | 확인한 내용 | 기록된 결과 |
| --- | --- | --- |
| A: 컨테이너 단독 스모크 | 24/8/8장, 1 epoch, batch 4 | 학습 약 14초, 가중치와 YAML 생성 |
| B: 학습 컴포넌트 | 샘플 생성 → 학습 | 전체 137초, 출력 가중치와 YAML 보관 |
| C: 검증 추가 | 샘플 생성 → 학습 → 검증 | 전체 226초, mAP와 precision/recall 기록 |
| B2: Importer | 기존 분할 연결과 파일 수 확인 | 전체 train 4,206 / val 841 / test 562장, 이미지·레이블 짝 불일치 0 |
| D: 전체 파이프라인 | 다운로드 → 분할 → 학습 → 검증, 1 epoch | 전체 53분 33초, 검증 mAP50-95 0.8317 |
| F1: 게이트 시험 | D의 가중치를 재사용해 기준 통과와 미달 확인 | 정상 기준은 성공, 높은 기준은 의도한 실패 |
| F2: 반복 학습 | Importer → 3 epochs 학습 → 게이트 | 전체 79분 47초, 게이트 통과 |

D 실행의 Task별 시간은 다음과 같다. Task 시간에는 데이터 전송과 패키지 설치 등도 포함되므로 학습 루프 시간과 구분한다.

| Task | 소요 시간 |
| --- | --- |
| download-dataset | 15분 11초 |
| split-dataset | 7분 51초 |
| train-model | 25분 12초 |
| validate-model | 4분 29초 |

D의 학습 로그는 학습 중 검증을 포함해 약 21.4분을 기록했다. 작은 스모크 실험을 전체 데이터로 외삽한 약 13분은 실제 전체 Task 시간을 나타내지 않는다. F2는 다운로드와 분할 약 23분을 반복하지 않았지만, 3 epochs 학습으로 전체 시간은 더 길어졌다. CPU 자원 상한이 같아도 다른 작업의 부하와 데이터 전송 조건에 따라 속도는 달라질 수 있다.

## Comparing Model Artifacts on Unseen Data

가중치를 다운로드해 다시 추론하면 모델 파일이 실제로 로드되는지, 클래스가 맞는지, 박스가 적절한지 확인할 수 있다. 서버나 컨테이너에서는 `cv2.imshow()` 대신 결과를 파일로 저장한다. 다음은 출력 이미지를 남기는 예시다.

```python
from ultralytics import YOLO

detector = YOLO("weights/best.pt")
detector.predict(
    source="samples",
    conf=0.25,
    save=True,
    project="inference_results",
    name="trained",
)
```

자료에서는 같은 YOLOv8n 아키텍처의 기본 가중치와 D 실행의 `best.pt`를 학습에 쓰지 않은 test 562장에 적용했다. 기본 가중치에는 `id_card` 클래스가 없으므로, 아래 위치 비교는 클래스를 무시한 별도 분석이다.

| 항목: conf ≥ 0.25 | 기본 yolov8n.pt | 학습 best.pt: 1 epoch |
| --- | --- | --- |
| 검출이 1개 이상인 이미지 | 546장 (97.2%) | 547장 (97.3%) |
| 최상위 박스의 평균 신뢰도 | 0.653 | 0.849 |
| 정답 위치를 IoU ≥ 0.5로 찾은 비율: 클래스 무관 | 84.2% | 96.3% |
| 정답과의 평균 최고 IoU | 0.816 | 0.880 |
| 주요 예측 클래스 | book 265, person 146, keyboard 83 | id_card 547 |

기본 모델도 카드 주변에 박스를 만들지만 책이나 사람, 키보드로 분류했다. 학습한 모델은 클래스와 위치가 함께 개선됐다. 검출 이미지 비율은 거의 같으므로, 검출 개수만 보면 이 차이를 놓칠 수 있다. 클래스 무관 위치 적중률 96.3%도 공식 탐지 mAP와 다른 지표다.

| 지표 | 1 epoch val | 1 epoch test | 3 epochs val | 3 epochs test |
| --- | --- | --- | --- | --- |
| mAP50 | 0.9772 | 0.9708 | 0.9945 | 0.9950 |
| mAP50-95 | 0.8317 | 0.8097 | 0.9894 | 0.9853 |
| Precision | 0.9795 | 0.9820 | 0.9987 | 1.0000 |
| Recall | 0.9572 | 0.9502 | 미기록 | 0.9886 |

val은 Ultralytics 8.0.194, test는 8.4.207로 평가했다. 이 기록에서는 학습 시간을 늘린 뒤 test mAP50-95가 0.8097에서 0.9853으로 높아졌고 val과 test가 비슷한 수준이었다. 다만 동일 대상의 유사 이미지가 분할 사이에 섞였는지 확인한 결과는 없으므로 운영 데이터에서도 같은 성능이 나온다고 결론 내리기는 어렵다.

D의 학습 중 검증 mAP50-95는 0.809로 별도 검증의 0.8317과 달랐다. 또한 F2의 첫 epoch 결과가 D보다 높았지만, 학습률 스케줄 때문이라는 설명은 확인되지 않은 추정이다. 엄밀한 비교에는 평가 버전과 설정, 시드 등을 맞춘 추가 실행이 필요하다.

## Turning Validation into a Quality Gate

평가 지표를 다음 단계로 진행할 조건에 연결한다. 자료의 `validate_model_gate`는 수치 지표와 샘플 추론을 검사하고, 하나라도 기준에 미달하면 `AssertionError`를 발생시켰다.

| 검사 | 실습 임계값 | 검사 범위 |
| --- | --- | --- |
| mAP50 | ≥ 0.90 | 검증 841장 |
| mAP50-95 | ≥ 0.60 | 검증 841장 |
| Precision | ≥ 0.90 | 검증 841장 |
| 평균 top-1 신뢰도 | ≥ 0.50 | 검증 이미지 50장 |
| 비정상 박스 | 0개 | 샘플 추론의 정규화 좌표와 면적 비율 0.5%~99.5% |
| 검출 없는 이미지 | 0장 | 샘플 50장 |

F1에서는 D의 가중치로 여섯 조건을 통과했고 평균 신뢰도는 0.8371이었다. `min_map50=0.999`, `min_precision=0.999`로 올린 실행은 의도대로 실패했다. F2에서는 평균 신뢰도 0.9711, 비정상 박스 0, 검출 없는 이미지 0으로 통과했다.

이 임계값은 D의 결과를 본 뒤 정한 실습 기준이다. 운영 기준은 신분증을 놓쳤을 때의 비용, 잘못 검출했을 때의 비용과 허용 오류를 바탕으로 사전에 정한다. 모든 샘플에 신분증이 있는 데이터의 '검출 없음 0' 규칙은 신분증이 없는 정상 이미지에도 적용할 수 없다. 면적 제한도 촬영 거리와 업무 조건에 맞춰 정해야 한다.

게이트 이후 작업이 있다면 성공한 게이트에 의존하도록 연결한다. 예외로 중단하는 대신 통과 여부를 Parameter로 출력하고 조건 분기로 후속 작업을 실행하는 방법도 있다. 실패한 Task의 출력 업로드 동작은 환경에서 확인해야 하므로, 실패 원인을 반드시 남겨야 한다면 판정 결과와 보고서를 먼저 보관하고 별도 Task에서 중단 여부를 결정할 수 있다.

컬리의 [추천 ML 파이프라인 구축 사례](https://helloworld.kurly.com/blog/recommend-ml-pipeline)는 품질 검증과 실제 추론 검사를 나눠 수행한다. 학습 단계에서는 오프라인 품질 지표를 MLflow에 기록하고 기준에 못 미치면 파이프라인을 중단한다. 배포 전에는 서비스 중인 모델과 후보 모델에 같은 입력을 보내 성공률, 오류 수, 응답 벡터 수와 평균 지연을 수집한다. 학습 지표가 좋아도 모델 변환이나 추론 핸들러의 입력 규약에 문제가 생기면 실제 호출은 실패할 수 있기 때문이다.

이 사례에서 비교 호출이 한 건이라도 실패하면 후보를 `Rejected`로 기록하고, 후속 적재와 서비스 전환을 건너뛰어 기존 모델을 유지한다. 이때 파이프라인 자체는 정상 종료한다. 검증 결과를 기록하고 조건에 따라 후속 단계를 생략하면, 후보 모델의 탈락과 실행 도중의 장애를 구분할 수 있다.

우리 신분증 탐지 실습에서도 mAP 검증에 더해 저장된 `best.pt`를 새 프로세스에서 불러와 샘플 추론을 수행한다. 모델 로드, 클래스 정의, 출력 박스 형식을 확인하고, 카드 크기와 기울기, 조명 조건별 결과와 실패 이미지를 보고서에 남긴다. 품질 기준 충족 여부와 모델 아티팩트의 실제 사용 가능 여부를 함께 검사한다.

## Lab Implementation Plan

우리 실습은 7장에서 준비한 객체 탐지 데이터를 받아 학습과 검증을 연결한다. 작은 데이터로 전체 흐름을 먼저 확인하고, 같은 구성을 전체 데이터에 적용한다.

| 항목 | 구현 방향 |
| --- | --- |
| 실행 환경 | Python 3.12와 KFP v2를 사용하고, 학습과 검증에 같은 Ultralytics 버전과 의존성 설정을 적용한다. |
| 학습 컴포넌트 | 학습 스크립트와 시스템·Python 의존성을 이미지에 포함하고 `@dsl.container_component`로 실행한다. 이미지 digest와 코드 커밋을 기록한다. |
| 데이터 연결 | 7장의 분할 Dataset을 입력으로 받고, 반복 실험에서는 버전이 지정된 저장소 URI를 Importer로 연결한다. |
| 데이터 설정 | 각 Task가 현재 입력 Dataset의 `.path`로 YAML을 작성한다. 클래스 정의와 분할 목록을 함께 보관한다. |
| 출력 보관 | `best.pt`, 데이터 설정, 학습 이력과 분석 이미지를 출력 아티팩트로 남긴다. 평가 수치는 Metrics에 기록한다. |
| 검증 게이트 | 전체 지표, 촬영 조건별 결과와 실패 이미지를 보고서로 저장한다. 사전에 정한 기준에 미달하면 후속 단계를 중단하고, 통과와 실패 조건을 모두 확인한다. |
| 추론 비교 | 같은 테스트 이미지에 기본 가중치와 학습 가중치를 적용하고 결과 이미지를 저장한다. 클래스와 박스 위치를 함께 확인한다. |

먼저 작은 부분집합으로 1 epoch를 실행해 데이터 전달, 가중치 저장, 검증과 게이트가 연결되는지 확인한다. 이후 전체 데이터에서 1, 3, 5 epochs를 비교한다. 데이터 분할과 평가 설정을 고정하고 검증 데이터로 모델을 선택한 뒤, 테스트 데이터에서 최종 성능을 확인한다.

각 실행에는 하이퍼파라미터, 데이터와 이미지 버전, 검증 지표와 소요 시간을 남긴다. GPU 비교를 진행할 때는 데이터 전송, 환경 준비, 순수 학습 시간을 나눠 측정한다. 9장에서는 데이터 접근 방식과 실험 추적을 확장한다.
