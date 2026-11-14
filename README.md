# Object Detection Lab

`labs/object-detection`은 7~9장의 신분증 탐지 실습을 준비하는 브랜치입니다. 환경은 아직 배포하지 않았습니다. 현재는 인프라와 내부 HTTP 접근을 위한 구성 파일을 담고 있으며, 데이터 준비·학습 파이프라인은 다음 단계에서 추가합니다.

선택한 구성은 EKS 워커 한 대, KFP 2.18.0의 기본 SeaweedFS와 MySQL, EBS gp3 볼륨입니다. Traefik은 ClusterIP로 실행하고 내부 HTTP 도메인을 라우팅합니다. 공인 도메인, 인증서, ALB, NAT Gateway는 추가하지 않습니다. 모니터링과 GitLab Runner는 초기 구성에서 꺼 두었습니다.

| 경로 | 역할 |
| --- | --- |
| `infra/terraform/eks/` | EKS, 워커, EBS CSI와 Pod Identity 권한 |
| `apps/addons/kfp/` | 공식 커밋으로 고정한 KFP와 gp3 StorageClass |
| `apps/addons/traefik/` | 내부 HTTP 라우팅용 컨트롤러 설정 |
| `apps/workloads/internal-access/` | `kfp.internal`의 Ingress |
| `apps/argocd/` | 실습 브랜치를 바라보는 GitOps 구성 |

KFP 구성은 [공식 2.18.0 커밋](https://github.com/kubeflow/pipelines/tree/555bfa60a70da88c594960bdacfd78fa7c061043/manifests/kustomize/env/platform-agnostic)을 사용합니다. SeaweedFS와 MySQL도 이 구성의 이미지 버전을 따릅니다. Traefik Helm 차트는 42.4.0으로 고정했습니다. PVC는 `lab-gp3` StorageClass를 사용하며, 작은 데이터로 시작하도록 MySQL 2Gi, SeaweedFS 10Gi를 요청합니다. 전체 데이터로 확장하기 전에는 필요한 용량을 계산해 PVC를 확장합니다.

## Environment Setup Order

환경을 만들기 전에 AWS 계정, 리전, 관리 역할, API 접근 CIDR을 `infra/terraform/eks/terraform.tfvars.example.json`에 맞춰 별도 로컬 파일로 준비합니다. 실제 값과 인증 정보는 Git에 커밋하지 않습니다.

1. Terraform plan에서 워커 한 대, NAT Gateway 없음, EBS CSI와 Pod Identity 구성을 확인합니다.
2. EKS를 구성한 뒤 테스트 PVC를 생성해 볼륨 바인딩과 파일 읽기·쓰기를 확인합니다.
3. Argo CD를 설치하고 `apps/argocd/bootstrap`으로 루트 Application을 등록합니다. `gitopsRepoUrl`에 Argo CD에서 접근 가능한 저장소 URL을 지정합니다.
4. KFP의 클러스터 리소스, 런타임과 Traefik, 내부 Ingress가 준비됐는지 확인합니다.
5. KFP에서 작은 파이프라인이 실행되고 아티팩트를 읽고 쓸 수 있는지 확인한 뒤 학습 코드를 연결합니다.

## Internal HTTP Access

접근 경로는 `브라우저 → 로컬 포트 포워딩 → Traefik → KFP UI`입니다. 도메인은 호스트 구분에 사용하고 외부 DNS나 LoadBalancer는 만들지 않습니다.

환경 배포 후 로컬 hosts 파일에 다음 항목을 추가합니다. 이 저장소의 스크립트가 hosts 파일을 변경하지는 않습니다.

```text
127.0.0.1 kfp.internal
```

그런 다음 한 터미널에서 연결을 유지합니다.

```bash
kubectl port-forward --namespace ingress service/practical-mlops-lab-traefik 8080:80
```

브라우저에서 `http://kfp.internal:8080`으로 접속합니다. Service 이름은 Helm 릴리스 이름을 따릅니다. 위 명령은 기본 `clusterName: practical-mlops-lab`을 기준으로 합니다. `kubectl get service -n ingress`로 실제 이름을 확인할 수 있습니다.

Pod 간 연결에는 Kubernetes Service DNS를 사용합니다. 로컬 hosts 설정은 Pod나 EKS 노드의 DNS 설정을 바꾸지 않습니다. TensorBoard와 GitLab의 도메인은 해당 서비스를 구성할 때 추가하며, 현재는 서버나 Ingress를 만들지 않았습니다.

## Storage and Cost

SeaweedFS가 KFP 아티팩트를 저장하고, 학습 데이터를 공유하는 PVC는 학습 파이프라인 단계에서 추가합니다. 원본과 분할본은 버전별 경로로 구분합니다. 최종 가중치, 데이터 manifest와 보고서는 실행별 아티팩트로 남깁니다.

`lab-gp3`는 회수 정책이 `Delete`입니다. PVC를 삭제하면 기반 볼륨도 삭제 대상이므로 필요한 모델과 기록을 먼저 내보냅니다. 클러스터 내부 저장소를 사용해도 EC2, EKS 제어 평면, EBS와 네트워크 비용은 발생합니다. 워커를 내려도 EKS 제어 평면과 남은 EBS의 과금은 계속되므로 실습 종료 시 보관할 데이터와 제거할 리소스를 함께 확인합니다.

## Validation

클러스터 없이 로컬 차트를 렌더링할 수 있습니다.

```bash
helm lint apps/argocd/root --set gitopsRepoUrl=https://example.invalid/practical-mlops.git
helm template lab apps/argocd/root --set gitopsRepoUrl=https://example.invalid/practical-mlops.git
helm lint apps/workloads/internal-access
terraform -chdir=infra/terraform/eks fmt -check
```

렌더링 성공은 AWS 권한, 볼륨 바인딩이나 실제 파이프라인 성공을 보장하지 않습니다. 환경 구성 후 순서대로 확인합니다. 챕터 정리 문서는 [docs/](docs/)에서 관리합니다.
