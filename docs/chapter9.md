# Model Training and Validation: Part 2

## From Training Components to Training Infrastructure

8장에서는 분할된 데이터를 받아 YOLO 모델을 학습하고 가중치와 검증 지표를 남기는 구성을 살펴봤다. 반복 실험에서는 같은 데이터를 여러 Task가 다시 내려받는 비용도 커진다. 모델을 바꾸는 작업과 함께 데이터 전달, 산출물 보관, 실험 기록을 관리해야 한다.

9장은 PVC를 이용한 데이터 접근, TensorBoard를 이용한 학습 과정 시각화, 영화 추천 모델과 MLflow 실험 추적으로 이어진다. 이번 정리는 제공된 학습 범위인 9.1의 PVC 기반 객체 탐지 파이프라인을 중심으로 한다. 9.2와 9.3은 후속 실습에서 다룬다.

우리 실습 환경은 앞으로 구성할 예정이다. 아래 환경 정보와 실행 결과는 참고한 스터디 기록이며, 구현 계획은 환경 구성 후 진행할 내용을 정리한 것이다.

| 범위 | 다룰 내용 | 연결 관계 |
| --- | --- | --- |
| 9.1 PVC | 데이터셋을 볼륨에 저장하고 여러 Task에서 재사용 | 8장의 객체 탐지 학습·검증을 변경 |
| 9.2 TensorBoard | 학습 로그 저장과 시각화 | 9.1의 학습 결과와 볼륨을 활용 |
| 9.3 영화 추천과 MLflow | 추천 모델 학습, 지표와 모델 기록 | 객체 탐지 실습과 독립적으로 진행 가능 |

## Choosing How Tasks Access Data

8장의 아티팩트 방식에서는 각 Task가 입력 아티팩트를 읽을 수 있도록 로컬 경로가 준비된다. 객체 저장소를 통한 파일 전달은 실행과 산출물의 관계를 추적하기 좋지만, 큰 이미지 데이터셋을 단계마다 전송하면 준비 시간이 늘어난다.

PVC 방식에서는 같은 볼륨을 여러 Task에 연결한다. 다운로드 Task가 파일을 기록하면 분할, 학습, 검증 Task가 해당 파일을 파일시스템 경로로 읽는다. 단계 사이에 데이터를 다시 업로드하고 내려받는 작업을 줄일 수 있다.

| 기준 | 객체 저장소와 KFP 아티팩트 | PVC의 공유 파일시스템 |
| --- | --- | --- |
| 데이터 전달 | 출력·입력 아티팩트 연결과 저장소 전송 | 같은 볼륨에 있는 파일에 접근 |
| 작업 순서 | 아티팩트 연결에서 의존성 표현 | 파일의 생성·소비 순서를 별도 정의 |
| 데이터 식별 | 아티팩트 URI와 실행 기록 | PVC 이름, 데이터 버전, 디렉터리를 함께 기록 |
| 접근 범위 | 저장소 접속 권한과 런타임 구성에 따라 결정 | 네임스페이스, 볼륨 접근 모드와 노드 배치에 따라 결정 |
| 보관과 정리 | 저장소의 수명 주기 정책 | PVC 소유권과 PV 회수 정책 |

PVC가 항상 더 빠르거나 더 적합한 것은 아니다. 네트워크 파일시스템의 처리량과 노드 배치 제약도 영향을 준다. 객체 저장소에는 원본과 버전별 산출물을 보관하고, 학습 중 반복해서 읽을 데이터는 PVC에 준비하는 방식으로 함께 사용할 수 있다.

## Persistent Volumes and Claims

[PersistentVolume(PV)](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)은 클러스터에서 사용할 스토리지 리소스이고, PersistentVolumeClaim(PVC)은 필요한 용량과 접근 방식을 요청하는 리소스다. Pod는 PVC를 참조해 볼륨을 마운트한다. Pod가 종료된 뒤에도 PVC와 기반 스토리지가 유지되면 파일을 다시 사용할 수 있다.

```mermaid
flowchart LR
    CLAIM["PVC: 용량·접근 모드 요청"] --> PV["PV: 실제 스토리지 연결"]
    SC["StorageClass: 프로비저닝 방식"] --> PV
    DOWNLOAD["다운로드 Pod: /data"] --> CLAIM
    TRAIN["학습 Pod: /data"] --> CLAIM
    VALID["검증 Pod: /data"] --> CLAIM
    PV --> STORAGE[("디스크 또는 공유 파일시스템")]
```

같은 PVC를 연결해야 같은 파일을 볼 수 있다. 컨테이너마다 `/data`라는 디렉터리를 만드는 것만으로 데이터가 공유되지는 않는다. 서로 다른 경로에 마운트할 수도 있지만, 이 장에서는 모든 Task가 `/data`를 사용하도록 맞춘다.

| 설정 | 의미 | 실습에서의 선택 |
| --- | --- | --- |
| StorageClass | 볼륨을 어떤 방식으로 준비할지 결정 | 클러스터에 존재하는 클래스 이름을 파라미터로 전달 |
| ReadWriteOnce | 하나의 노드에서 읽기·쓰기 마운트 | 같은 노드의 여러 Pod가 접근할 수 있음 |
| ReadWriteMany | 여러 노드에서 읽기·쓰기 마운트 | 병렬 작업에 필요하다면 스토리지 지원 여부 확인 |
| WaitForFirstConsumer | 사용하는 Pod의 배치 조건을 고려해 볼륨 바인딩 | 첫 소비 Pod 생성 전에는 Pending일 수 있음 |
| 요청 용량 | PVC가 요구하는 크기 | 압축 파일, 압축 해제본, 분할본과 학습 출력까지 계산 |

[접근 모드](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes)의 ReadWriteOnce는 'Pod 하나만 사용'이라는 뜻이 아니다. 다만 여러 노드에서 동시에 읽고 쓰는 구성을 보장하지도 않는다. 학습 Pod와 TensorBoard Pod를 함께 실행할 때도 볼륨과 노드 배치 조건을 맞춰야 한다.

[StorageClass](https://kubernetes.io/docs/concepts/storage/storage-classes/) 이름은 환경마다 다르다. 제공된 kind 실습의 `standard`는 `rancher.io/local-path`를 사용했다. 이름이 `standard`라고 다른 클러스터에서도 같은 스토리지가 제공되는 것은 아니다. 노드 로컬 볼륨은 해당 노드에 의존하므로 학습에 필요한 CPU나 GPU가 있는 노드와 함께 고려한다.

## Creating and Mounting a PVC in KFP

KFP v2에서는 [Kubernetes 확장 SDK](https://www.kubeflow.org/docs/components/pipelines/user-guides/core-functions/platform-specific-features/#kubernetes-persistentvolumeclaims)의 `CreatePVC`, `mount_pvc`, `DeletePVC`를 사용한다. 책은 이를 볼륨 오퍼레이터로 설명하지만, 제시된 코드는 이미 `kubernetes.CreatePVC`를 사용한다.

`kfp-kubernetes`는 별도 패키지 또는 `kfp[kubernetes]` extra로 설치할 수 있다. 컴파일 환경에서는 KFP SDK와 확장 패키지를 함께 고정한다. 제공된 실습은 KFP 2.9.0과 kfp-kubernetes 1.5.0을 사용했다.

다음은 생성, 쓰기, 읽기, 삭제 연결을 확인하는 작은 파이프라인이다. Python 3.12를 기준으로 작성했으며 `storage_class_name`에는 실행할 클러스터의 클래스 이름을 전달한다.

```python
from kfp import compiler, dsl, kubernetes


@dsl.component(base_image="python:3.12-slim")
def write_file(message: str):
    from pathlib import Path

    Path("/data/hello.txt").write_text(message)


@dsl.component(base_image="python:3.12-slim")
def read_file():
    from pathlib import Path

    content = Path("/data/hello.txt").read_text()
    if content != "hello pvc":
        raise ValueError(f"Unexpected content: {content}")
    print(content)


@dsl.pipeline(name="pvc-smoke")
def pipeline(storage_class_name: str):
    pvc = kubernetes.CreatePVC(
        pvc_name_suffix="-data",
        access_modes=["ReadWriteOnce"],
        size="1Gi",
        storage_class_name=storage_class_name,
    )
    writer = write_file(message="hello pvc")
    reader = read_file().after(writer)

    for task in [writer, reader]:
        kubernetes.mount_pvc(
            task,
            pvc_name=pvc.outputs["name"],
            mount_path="/data",
        )
        task.set_caching_options(False)

    kubernetes.DeletePVC(pvc_name=pvc.outputs["name"]).after(reader)


if __name__ == "__main__":
    compiler.Compiler().compile(pipeline, "pvc_smoke.yaml")
```

`pvc.outputs["name"]`을 마운트에 사용하면 생성 Task의 출력에 의존하게 된다. 반면 고정 이름 문자열로 마운트하면 PVC 생성과의 의존성을 직접 연결해야 한다. 새 PVC를 생성하는 구성에서는 `.after(pvc)`를 지정하고, 이미 존재하는 PVC를 재사용하는 구성에서는 생성 Task를 생략한다.

볼륨을 함께 사용한다는 사실만으로 쓰기와 읽기 순서가 정해지지는 않는다. 예시의 `.after(writer)`는 쓰기가 끝난 뒤 읽도록 보장한다. 이 예시는 정상 경로에서 삭제를 요청하며, 실패 시 정리는 별도의 수명 관리 정책으로 정한다.

## Refactoring the Training Pipeline

데이터는 PVC에서 읽고 모델과 평가 결과는 KFP 출력으로 보관한다. 큰 입력 데이터의 반복 전송을 줄이면서 모델의 실행 기록은 유지하는 구성이다.

```mermaid
flowchart LR
    CREATE["PVC 생성"] --> DOWNLOAD["다운로드와 압축 해제"]
    DOWNLOAD --> SPLIT["이미지·레이블 분할"]
    SPLIT --> TRAIN["YOLO 학습"]
    TRAIN --> VALID["검증"]
    PVC[("공유 PVC: /data")] -.-> DOWNLOAD
    PVC -.-> SPLIT
    PVC -.-> TRAIN
    PVC -.-> VALID
    TRAIN --> MODEL[("Model과 데이터 설정 Artifact")]
    MODEL --> VALID
    VALID --> METRICS[("Metrics와 검증 보고서")]
```

실선은 실행 순서와 산출물 전달을, 점선은 볼륨 마운트를 나타낸다. 다운로드 → 분할 → 학습 순서는 `.after()`로 연결한다. 학습 → 검증은 Model과 설정 Artifact의 연결로도 의존성이 생긴다.

| Task | PVC에서 수행할 작업 | 유지할 출력 |
| --- | --- | --- |
| 다운로드 | 원본 압축 파일을 받고 `/data/DATASET`에 압축 해제 | 원본 URL, 체크섬과 파일 개수 |
| 분할 | 이미지·레이블 쌍을 train, val, test로 분리 | 시드, 분할 비율과 파일 목록 |
| 학습 | `/data/train/images`와 `/data/val/images`를 사용 | `best.pt`, 데이터 설정, 학습 이력 |
| 검증 | 같은 PVC의 val 이미지와 입력 Model 사용 | mAP, precision/recall과 보고서 |

학습 컴포넌트에서는 세 Dataset 입력 대신 데이터 루트 경로를 받는다. YOLO 데이터 설정은 여전히 필요하다. 학습과 검증 Pod가 YAML에 기록된 경로를 같은 데이터로 해석할 수 있어야 한다. 책의 고정 경로 구성은 다음과 같다.

```yaml
train: /data/train/images
val: /data/val/images
test: /data/test/images
names:
  0: id_card
```

우리 구성에서는 `/data/datasets/<dataset-version>`처럼 데이터 버전이 포함된 루트 경로를 입력으로 받는다. 다음은 기존 PVC를 사용하는 학습 파이프라인의 연결 예시다. `train_model`은 `data_root`로 YAML을 작성하도록 변경하고, `validate_model`은 YAML과 Model을 입력으로 받는 컴포넌트로 정의한다.

```python
@dsl.pipeline(name="yolo-pvc-training")
def training_pipeline(
    pvc_name: str,
    data_root: str,
    epochs: int = 1,
    batch: int = 8,
):
    train_op = train_model(
        data_root=data_root,
        epochs=epochs,
        batch=batch,
        yolo_model_name="yolov8n_custom",
    )
    validate_op = validate_model(
        data_yaml=train_op.outputs["data_yaml"],
        model=train_op.outputs["model_output"],
    )
    for task in [train_op, validate_op]:
        kubernetes.mount_pvc(task, pvc_name=pvc_name, mount_path="/data")
        task.set_caching_options(False)
```

이 파이프라인은 분할이 완료된 데이터 버전을 사용한다. 데이터 준비까지 한 실행에서 처리한다면 다운로드 뒤에 분할을, 분할 뒤에 학습을 `.after()`로 연결한다. 학습과 검증은 아티팩트로 연결되므로 별도의 `.after(train_op)`가 필요하지 않다.

이미지와 레이블은 파일 이름을 기준으로 짝짓고 함께 분할한다. 별도로 수집한 두 `glob` 목록의 순서가 같다고 가정하지 않는다. [저자의 PVC 파이프라인](https://github.com/practical-mlops/object-detection-project/blob/main/pipeline_with_pvc.py)의 `move_files`는 실제로 `shutil.copy2()`를 사용하므로 원본과 분할본이 함께 남는다. PVC를 사용해도 이 복사 비용과 용량은 별도로 계산해야 한다.

같은 디렉터리에 재실행 결과를 덧붙이면 이전 분할의 파일이 남을 수 있다. 데이터 준비는 버전별 디렉터리에서 수행하고, 완성된 분할을 학습 Task가 읽도록 한다. 데이터 준비 중인 경로를 다른 실행이 동시에 소비하지 않게 실행 순서와 쓰기 범위를 정한다.

## Dataset Reuse and Lineage

실행마다 만드는 임시 PVC와 여러 실행에서 유지하는 데이터 PVC는 목적이 다르다. 임시 PVC는 한 실행의 작업 공간으로 사용하고, 유지할 PVC에는 버전별 데이터와 다음 실습에서 읽을 로그를 보관한다.

```text
/data/
├── datasets/
│   └── <dataset-version>/
│       ├── manifest.json
│       ├── train/
│       ├── val/
│       └── test/
└── runs/
    └── <run-id>/
        ├── data.yaml
        └── logs/
```

이 구조는 우리 실습의 구성안이다. 준비된 데이터 버전은 덮어쓰지 않고, 학습 로그는 실행별 경로에 기록한다. 데이터가 이미 준비됐다면 이후 파이프라인은 다운로드와 분할을 생략하고 학습 → 검증만 수행한다.

PVC를 마운트했다고 데이터 리니지가 자동으로 남지는 않는다. KFP가 PVC 이름을 알아도 그 안의 어떤 파일을 사용했는지까지 식별하지는 못한다. `manifest.json`에 원본 버전, 체크섬, 분할 시드와 파일 목록을 기록하고, 해당 데이터 버전을 학습 파라미터와 모델 메타데이터에 연결한다. manifest도 출력 아티팩트로 보관해 PVC를 정리한 뒤에도 모델의 입력 조건을 확인할 수 있게 한다.

PVC 내부 파일만 바뀌어도 Task의 선언된 입력값은 같을 수 있다. 캐시가 이 변경을 알아서 감지한다고 가정하지 않는다. 데이터 버전을 명시적으로 입력에 포함하고, 볼륨에 파일을 쓰는 준비 Task와 학습 과정을 확인하는 실습에서는 캐시를 끈다.

## PVC Lifetime and Cleanup

`DeletePVC`의 실행 완료와 실제 스토리지 정리 완료는 구분해야 한다. [Kubernetes의 사용 중 스토리지 보호](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#storage-object-in-use-protection)는 참조 관계에 따라 삭제를 지연시킬 수 있다. PVC가 `Terminating`에 남으면 참조하는 Pod와 이벤트, finalizer를 확인한다.

제공된 스모크 실습에서는 완료된 Pod가 PVC를 참조한 상태에서 삭제가 지연됐고, 해당 Pod를 정리한 뒤 PVC와 PV, 노드의 데이터 디렉터리가 사라졌다. 이 관찰을 모든 버전과 스토리지의 공통 동작으로 일반화하지 않고, 우리 환경에서도 Pod와 볼륨의 정리 시점을 함께 확인한다.

| 용도 | 수명 관리 방향 |
| --- | --- |
| 생성·읽기 시험용 PVC | 시험 종료 후 PVC, PV와 기반 데이터 정리 여부 확인 |
| 반복 학습용 데이터 PVC | 파이프라인 실행과 별도로 유지하고 데이터 버전별 보관 기간 관리 |
| TensorBoard 로그 | 시각화가 끝나고 필요한 기록을 보관할 때까지 유지 |
| 모델과 최종 보고서 | PVC 삭제 전에 KFP 아티팩트나 별도 저장소에 보관 |

PV의 회수 정책이 `Delete`라면 PVC 해제 후 기반 스토리지도 삭제 대상이 된다. `Retain`은 데이터를 남기고 별도 회수를 요구한다. 실제 정리는 스토리지 드라이버의 동작도 따르므로 정책 이름과 삭제 요청 성공만으로 데이터 상태를 판단하지 않는다.

제공된 local-path 환경에서는 요청 용량이 사용량 상한으로 강제되지 않았다. [Local Path Provisioner](https://github.com/rancher/local-path-provisioner)의 특성을 고려해 PVC 요청량과 실제 노드 디스크 사용량을 함께 확인한다. PVC는 Pod보다 오래 유지될 수 있지만 노드 장애에 대한 복제나 백업까지 자동으로 제공하지는 않는다.

## Comparing Storage Strategies

전달 방식은 같은 데이터와 학습 설정으로 비교한다. 제공된 9.1 실습의 MINIDATA는 이미지·레이블 570쌍으로, 8장에서 사용한 전체 데이터와 다르다. 두 기록의 실행 시간이나 mAP를 나란히 놓고 PVC의 효과로 해석할 수는 없다.

우리 실습에서는 동일한 분할을 객체 저장소와 PVC에 준비한 뒤, 데이터 준비·전송, 컨테이너 환경 준비, 학습과 검증 시간을 나눠 기록한다. 최초 실행과 데이터 재사용 실행도 구분한다. 소요 시간과 함께 원본·분할본의 저장 용량, 데이터 버전 확인 방법, 실행 후 정리 범위를 비교한다.

## Lab Implementation Plan

실습 환경을 구성할 때 Python 3.12와 KFP v2를 기준으로 SDK와 Kubernetes 확장 버전을 고정할 계획이다. 클러스터의 스토리지 드라이버와 StorageClass, 접근 모드, 파이프라인 서비스 계정의 PVC 권한을 준비한다. 환경 구성 후에는 작은 PVC를 동적으로 생성하고 파일을 공유하는 시험부터 진행한다.

| 단계 | 구현 방향 | 확인할 결과 |
| --- | --- | --- |
| 볼륨 공유 | 작은 쓰기·읽기 파이프라인부터 실행 | 파일 내용 일치, 바인딩과 정리 동작 |
| 데이터 준비 | MINIDATA를 PVC의 버전별 경로에 저장하고 분할 | 이미지·레이블 대응, 분할 목록과 데이터 manifest |
| 학습과 검증 | 같은 PVC를 마운트하고 8장의 컴포넌트를 연결 | 모델과 YAML 출력, 평가 지표와 추론 확인 |
| 반복 실행 | 준비된 데이터 버전을 선택해 학습·검증만 실행 | 다운로드·분할 생략, 이전 실행과 경로 분리 |
| 전달 방식 비교 | 같은 데이터와 학습 설정으로 Importer 방식과 비교 | 데이터 준비 시간, 저장 용량, 계보와 정리 방법 |

데이터 PVC는 다음 TensorBoard 실습을 위해 유지하고, 모델과 보고서는 KFP 출력으로 남긴다. 초기 가중치와 의존성도 버전을 고정해 준비하고, 네트워크 재시도가 학습 시간 비교에 섞이지 않도록 기록한다.

## Continuing with TensorBoard and MLflow

9.2에서는 실행별 TensorBoard 이벤트 로그를 생성하고 학습 곡선을 확인한다. TensorBoard를 별도 Pod로 실행한다면 로그 PVC를 연결하고 볼륨의 노드 배치 조건을 맞춘다. 이벤트 파일 생성과 실행별 경로 분리를 먼저 확인한 뒤 시각화를 연결한다.

9.3에서는 영화 추천 모델에 같은 실험 추적 원칙을 적용한다. 작은 사용자 부분집합으로 시작하고 데이터 분할, 사용자·영화 ID 매핑, 음수 샘플링 설정을 고정한다. MLflow에는 데이터 버전, 하이퍼파라미터, 평가 지표와 모델을 같은 실행에 연결한다. 구체적인 모델 구현과 추적 서버 구성은 해당 절을 학습할 때 정리한다.
