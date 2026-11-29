# Monitoring and Explainability

## From Serving to Monitoring

10장에서는 학습한 모델을 API로 제공하는 방법을 살펴봤다. 배포 뒤 요청이 실패하면 메트릭으로 영향 범위를 파악하고 로그에서 개별 요청을 추적한다. API가 정상인데 예측 결과가 달라졌다면 입력과 예측의 분포를 비교하고, 정답을 확보한 표본에서 모델의 성능을 다시 평가한다. 개별 예측을 조사할 때는 모델이 어떤 입력에 반응했는지도 살펴본다.

| 관점 | 확인할 내용 | 관찰 수단 |
| --- | --- | --- |
| 서비스 운영 | 요청 수, 오류율, 지연 시간, CPU와 메모리 사용량 | Prometheus, Grafana, Alertmanager |
| 개별 요청 | 오류가 발생한 경로, 모델 버전, 오류 전후의 동작 | 구조화 로그, Alloy, Loki |
| 데이터와 모델 품질 | 입력과 예측의 분포, 정답을 확보한 뒤 측정한 모델 성능 | 드리프트 검사와 오프라인 평가 |
| 설명 가능성 | 이미지의 활성화 영역, 추천을 뒷받침하는 이웃 평점 | Eigen-CAM, 설명 가능한 행렬 분해 |

요청 성공률은 서비스 수준 지표(SLI)다. 한 달 동안 평가 대상 요청의 99.9% 이상이 성공해야 한다는 기준은 서비스 수준 목표(SLO)다. 이때 [오류 예산](https://sre.google/workbook/implementing-slos/)은 요청의 0.1%이므로, 한 달에 10만 건을 평가하면 실패를 최대 100건까지 허용한다. 지표를 정할 때는 어떤 요청을 평가 대상에 포함하고 어떤 응답을 실패로 셀지도 정한다. SLA는 고객과 맺는 서비스 수준 약정이다.

## Scraping Kubernetes Applications

Prometheus는 애플리케이션의 `/metrics` 엔드포인트를 주기적으로 읽는다. BentoML은 이 경로에서 서비스 메트릭을 제공한다. NGINX OSS의 경우 exporter가 `stub_status`를 읽어 [Prometheus 형식의 메트릭](https://github.com/nginx/nginx-prometheus-exporter#exported-metrics)으로 변환한다. exporter를 NGINX와 같은 Pod에 사이드카로 두면 루프백 주소로 `stub_status`에 접근할 수 있다. Prometheus는 exporter의 기본 포트 `9113`에서 `/metrics`를 읽는다.

```mermaid
flowchart LR
    NGINX["NGINX stub_status"] --> EXPORTER["NGINX Prometheus Exporter"]
    EXPORTER -->|"9113의 /metrics"| PROM["Prometheus"]
    MONITOR["ServiceMonitor와 Service 포트"] -->|"수집 대상 설정"| PROM
    PROM -->|"PromQL"| GRAFANA["Grafana"]
    PROM -->|"firing 알림 전달"| ALERT["Alertmanager"]
```

Prometheus Operator의 [`ServiceMonitor`와 `PodMonitor`](https://prometheus-operator.dev/docs/getting-started/design/)는 Prometheus가 메트릭을 읽을 대상을 지정한다. ServiceMonitor는 레이블로 Service를 고르고, `endpoints[].port`에 적은 Service 포트 이름으로 수집할 엔드포인트를 찾는다. PodMonitor는 레이블로 Pod를 직접 고르고, `podMetricsEndpoints[].port`에 Pod에 선언한 포트 이름을 지정한다.

Bitnami NGINX 차트의 [메트릭 설정](https://github.com/bitnami/charts/blob/main/bitnami/nginx/README.md#metrics-parameters)에서 `metrics.enabled`를 켜면 exporter를 포함해 배포할 수 있고, `metrics.serviceMonitor.enabled`를 켜면 ServiceMonitor도 생성한다. 아래 값은 NGINX와 Prometheus가 서로 다른 네임스페이스에 있을 때 사용할 구성 예시다. 차트 버전을 고정하고 렌더링 결과에서 실제 Service 이름, 포트 이름과 ServiceMonitor의 대상 네임스페이스를 확인한다.

```yaml
metrics:
  enabled: true
  service:
    port: 9113
  serviceMonitor:
    enabled: true
    namespace: monitoring
    interval: 10s
```

수집 대상이 나타나지 않으면 Prometheus가 ServiceMonitor를 선택했는지부터 확인한다. Prometheus의 `serviceMonitorSelector`와 `serviceMonitorNamespaceSelector`는 ServiceMonitor를 고르는 조건이다. ServiceMonitor의 `selector`와 `namespaceSelector`는 수집할 Service를 고르는 조건이다. 두 선택 조건에 맞으면 [Service와 EndpointSlice를 점검](https://prometheus-operator.dev/docs/platform/troubleshooting/#troubleshooting-servicemonitor-changes)하고 포트 이름이 일치하는지 확인한다.

이 저장소의 `kube-prometheus-stack` 차트를 현재 값으로 렌더링하면 ServiceMonitor의 레이블 조건은 비어 있고, PodMonitor와 PrometheusRule에는 릴리스 이름과 일치하는 `release` 레이블 조건이 붙는다. 실습에서는 모니터와 규칙을 추가하기 전에 배포된 Prometheus의 선택 조건을 확인한다.

`default` 네임스페이스의 `nginx` Service가 메트릭 포트 `9113`을 제공한다면, 아래 명령으로 수집 경로를 확인한다. 포트 포워딩을 실행한 채 다른 터미널에서 `http://127.0.0.1:9113/metrics`를 조회한다.

```bash
kubectl -n monitoring get servicemonitor nginx -o yaml
kubectl -n default get endpointslice -l kubernetes.io/service-name=nginx
kubectl -n default port-forward svc/nginx 9113:9113
```

Operator는 선택한 ServiceMonitor를 바탕으로 수집 설정을 생성한다. config reloader는 변경을 감지해 Prometheus에 새 설정을 읽도록 요청한다. Prometheus UI의 Service Discovery에서는 발견된 대상을, Targets에서는 마지막 수집 결과를 확인한다. 설정 반영 시간은 Operator의 재조정 시점과 메트릭 수집 주기에 따라 달라진다. 설정에 표시되는 `serviceMonitor/monitoring/nginx/0` 같은 잡 이름과 PromQL의 `job` 레이블은 서로 다를 수 있다. 쿼리에는 Targets의 레이블 값을 사용한다.

`up`은 Prometheus가 exporter의 메트릭을 읽었는지, `nginx_up`은 exporter가 NGINX의 상태를 읽었는지를 나타낸다. `up=1`인데 `nginx_up=0`이면 exporter가 사용하는 `stub_status` 경로와 그 경로의 응답을 확인한다. 사용자 요청이 정상인지 보려면 NGINX Service나 Ingress로 HTTP 요청을 보낸다. 복제본을 늘렸을 때는 Targets에 각 Pod가 나타나는지 확인하고, Pod별 초당 요청 수를 더해 서비스 전체의 초당 요청 수를 구한다.

NGINX OSS의 [`stub_status` 통계](https://nginx.org/en/docs/http/ngx_http_stub_status_module.html)는 전체 HTTP 요청 수와 연결 상태를 제공한다. 상태 조회나 프로브도 같은 서버에 들어오면 요청 수에 포함될 수 있다. 응답 코드별 오류율이나 요청 지연 시간은 애플리케이션 메트릭이나 접근 로그 등에서 별도로 구한다.

## Querying and Visualizing Metrics

[Prometheus 메트릭 타입](https://prometheus.io/docs/concepts/metric_types/)에 따라 쿼리가 답할 수 있는 질문이 달라진다. 누적 요청 수는 구간당 증가율로 바꾸고, 현재 상태를 나타내는 값은 그대로 읽는다. 요청 지연 시간처럼 분포가 필요한 관측값은 히스토그램으로 수집한다.

| 타입 | 저장하는 값 | 읽는 방법 |
| --- | --- | --- |
| Counter | 프로세스 재시작 등으로 리셋될 수 있는 누적값 | `rate()`로 초당 평균 증가량, `increase()`로 구간 증가량 계산 |
| Gauge | 현재 연결 수나 사용 메모리처럼 오르내리는 값 | 시점 값이나 구간의 평균 및 최댓값 비교 |
| Histogram | 관측값의 분포, 합계와 개수. 클래식 형식은 누적 버킷 사용 | 경계가 같은 버킷을 합쳐 분위수 추정 |
| Summary | 관측값의 합계와 개수, 설정에 따라 클라이언트가 계산한 분위수 | 인스턴스별 분위수를 그대로 읽고, 전체 평균은 합계와 개수로 계산 |

PromQL의 [시계열 선택자](https://prometheus.io/docs/prometheus/latest/querying/basics/)에는 일치와 불일치 조건인 `=`, `!=`, 정규식 조건인 `=~`, `!~`를 쓸 수 있다. 중괄호 안의 여러 조건을 모두 만족하는 시계열을 고른다. Instant vector는 평가 시점의 값 하나를 시계열별로 선택한다. Range vector는 각 시계열에서 `[5m]` 같은 구간의 샘플을 고른다. 샘플 수는 실제 수집 시점과 누락 여부에 따라 달라진다. `offset`은 선택 시점을 옮기고, `@`는 평가에 사용할 시각을 고정한다.

아래에서 빈 줄로 나뉜 쿼리를 각각 실행한다. NGINX에 같은 이름의 Service가 여러 개라면 `namespace`나 `service` 레이블을 추가해 범위를 좁힌다.

```promql
node_memory_Active_bytes{instance=~"192[.]168[.]1[.][0-9]+:9100"} / 1024 / 1024

nginx_connections_active

sum(nginx_up)

sum by (namespace, service) (rate(nginx_http_requests_total[5m]))

topk(5, sum by (namespace, pod) (
  container_memory_working_set_bytes{container!="", container!="POD"}
)) / 1024 / 1024
```

`sum(nginx_up)`은 NGINX 상태 수집에 성공한 시계열 수다. Pod마다 시계열이 하나라면 성공한 Pod 수로 읽을 수 있다. 카운터는 시계열별로 `rate()`를 구한 뒤 합산해야 프로세스마다 일어나는 리셋을 반영할 수 있다. `irate()`는 마지막 두 샘플로 순간 변화율을 구하고, `rate()`는 구간 전체를 기준으로 평균 변화율을 구한다. [PromQL 함수 명세](https://prometheus.io/docs/prometheus/latest/querying/functions/)에서 입력 조건과 리셋 처리 방식을 확인할 수 있다.

비교 연산은 기본적으로 조건을 만족한 시계열만 남긴다. `bool`을 붙이면 비교가 참이면 1, 거짓이면 0을 반환한다. 집합 연산 `and`, `or`, `unless`는 레이블이 일치하는 시계열을 기준으로 교집합, 합집합, 차집합을 구한다. [`and` 연산](https://prometheus.io/docs/prometheus/latest/querying/operators/#logical-set-binary-operators)은 양쪽에 일치하는 시계열이 있을 때 왼쪽 값을 유지한다. 아래 쿼리는 준비된 Pod 가운데 메모리 사용량이 512 MiB를 넘는 Pod의 사용량을 바이트 단위로 반환한다.

```promql
(
  sum by (namespace, pod) (
    container_memory_working_set_bytes{container!="", container!="POD"}
  ) > 536870912
)
and on (namespace, pod)
(kube_pod_status_ready{condition="true"} == 1)
```

`sum by`는 남길 레이블을, `sum without`은 제거할 레이블을 지정한다. `count by (namespace) (kube_deployment_status_replicas_available)`는 가용 복제본 지표가 있는 Deployment 시계열 수를 센다. 가용 복제본 자체의 합계는 `sum by (namespace)`로 계산한다. `quantile()`은 입력 시계열의 값들에서 분위수를 계산하고, `histogram_quantile()`은 히스토그램으로 관측값의 분위수를 추정한다.

Grafana에는 Prometheus를 데이터 소스로 연결한다. Explore에서 쿼리 결과와 레이블을 확인한 뒤 [시각화 유형](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/)을 고른다.

| 패널 | 예시 | 해석할 때 확인할 내용 |
| --- | --- | --- |
| Time series | NGINX 초당 요청 수, BentoML 지연 시간 | 배포나 트래픽 변화 전후의 추세 |
| Bar chart | 네임스페이스별 Deployment 수 | Instant 쿼리로 같은 시점의 범주를 비교 |
| Stat | NGINX Deployment의 목표 복제본 수 | `kube_deployment_spec_replicas`와 실제 가용 복제본 수를 각각 표시 |
| Gauge | 노드별 CPU가 유휴 상태가 아니었던 시간의 비율 | `1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))`에 100을 곱해 백분율로 표시 |
| Table | `node_os_info`의 노드와 OS 정보 | Instant 쿼리 결과에서 읽을 레이블과 필드만 표시 |

Grafana의 [대시보드 변수](https://grafana.com/docs/grafana/latest/datasources/prometheus/template-variables/)를 연결하면 선택한 `namespace`에 속하는 Pod만 목록에 표시할 수 있다. 여러 값을 선택하는 변수는 패널 쿼리에서 정규식 매처 `=~`와 함께 쓴다. CPU와 메모리 패널에서는 `namespace`, `pod`, `resource`를 맞춰 요청량(requests)과 한도(limits)를 각각 조회한다. 카운터의 변화율을 계산할 때는 수집 주기를 반영하는 Grafana의 `$__rate_interval`을 사용할 수 있다.

커뮤니티의 [NGINX exporter 대시보드 12708](https://grafana.com/grafana/dashboards/12708-nginx/)는 exporter 연결 상태와 요청량 패널을 구성할 때 참고할 수 있다. 가져온 뒤에는 데이터 소스와 쿼리의 레이블이 실제 Targets의 값과 맞는지 확인한다. 교재의 BentoDeployment 대시보드도 Yatai 전용 변수나 이전 메트릭 이름을 사용하는 패널을 같은 방식으로 점검해야 한다.

## Monitoring BentoML and Model Outputs

클래스 기반 Service의 [BentoML 기본 메트릭](https://docs.bentoml.org/en/latest/build-with-bentoml/observability/metrics.html#default-metrics)으로 전체 요청 수, 처리 중인 요청 수와 응답 시간을 볼 수 있다. 요청률은 `bentoml_service_request_total`에서 계산하고, 응답 시간의 분위수는 `bentoml_service_request_duration_seconds_bucket`에서 추정한다. `endpoint`와 `http_response_code`로 경로와 상태 코드를 고를 수 있다. 이전 대시보드에 `bentoml_api_server_request_total` 같은 이름이 남아 있다면, 실제 `/metrics` 응답과 Prometheus의 레이블을 보고 쿼리를 수정한다.

YOLO Pod에 `app.kubernetes.io/name: yolo-bento` 레이블이 있고 BentoML 포트 이름이 `http`라면, 아래 PodMonitor를 사용해 해당 Pod에서 메트릭을 읽을 수 있다. `jobLabel`에 지정한 Pod 레이블의 값은 Prometheus의 `job` 레이블이 된다. Prometheus가 특정 레이블의 PodMonitor만 선택하도록 설정했다면 해당 레이블을 `metadata.labels`에 추가한다.

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PodMonitor
metadata:
  name: yolo-bento
  namespace: monitoring
spec:
  namespaceSelector:
    matchNames: [ch11-serving]
  selector:
    matchLabels:
      app.kubernetes.io/name: yolo-bento
  jobLabel: app.kubernetes.io/name
  podMetricsEndpoints:
    - port: http
      path: /metrics
      interval: 15s
```

아래 쿼리는 10장에서 설계한 `/inference`와 `/render`의 요청률과 p95 응답 시간을 비교한다. 앞의 PodMonitor처럼 수집 대상에 `namespace="ch11-serving"`과 `job="yolo-bento"` 레이블이 있다고 가정한다.

```promql
sum by (endpoint) (rate(bentoml_service_request_total{
  namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render"
}[5m]))

histogram_quantile(0.95, sum by (endpoint, le) (
  rate(bentoml_service_request_duration_seconds_bucket{
    namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render"
  }[5m])
))
```

5xx 오류율은 초당 5xx 응답 수를 초당 전체 요청 수로 나눠 구한다. 아래 쿼리는 집계할 수 있는 요청이 있고 5xx 응답이 없으면 0%를 표시한다. 요청률이 0이거나 같은 경로의 요청 카운터 중 샘플이 하나뿐인 시계열이 있으면 그 경로의 결과를 비운다. `rate()`에는 같은 시계열의 샘플이 두 개 이상 필요하다.

```promql
100 * (
  sum by (endpoint) (rate(bentoml_service_request_total{
    namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render",
    http_response_code=~"5.."
  }[5m]))
  or on (endpoint)
  0 * sum by (endpoint) (rate(bentoml_service_request_total{
    namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render"
  }[5m]))
) / (
  sum by (endpoint) (rate(bentoml_service_request_total{
    namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render"
  }[5m])) > 0
)
unless on (endpoint) (
  count_over_time(bentoml_service_request_total{
    namespace="ch11-serving", job="yolo-bento", endpoint=~"/inference|/render"
  }[5m]) < 2
)
```

객체 탐지의 신뢰도를 히스토그램으로 기록할 때는 관측 단위를 정한다. `/inference`가 반환한 상자마다 `observe()`를 호출하면, 탐지한 상자가 많은 이미지가 분포에 더 많이 반영된다. 상자가 하나도 없으면 신뢰도 기록을 건너뛰고 별도 카운터에 요청을 집계한다. 클래식 히스토그램의 `le="0.6"` 버킷은 신뢰도가 0.6 이하인 관측의 누적 개수다.

```promql
histogram_quantile(0.9, sum by (le) (
  rate(object_detection_confidence_bucket{namespace="ch11-serving", job="yolo-bento"}[5m])
))
```

이 쿼리는 최근 5분간 기록한 신뢰도의 90번째 백분위수(p90)를 추정한다. 신뢰도가 낮은 탐지의 비중과 상자가 하나도 나오지 않은 요청의 비율을 함께 본다. 정답 레이블을 확보하면 정밀도, 재현율과 mAP를 계산한다.

추천 서비스에서는 `ranked_movies` 필드의 전달 여부를 카운터의 레이블로 기록할 수 있다. 빈 목록을 보낸 경우와 필드를 생략한 경우가 각각 무엇을 뜻하는지 먼저 정한다. 메트릭 레이블은 전달 여부처럼 값의 종류가 적은 항목에 사용하고, 사용자 ID와 영화 ID는 제외한다.

## Collecting and Querying Logs

메트릭에서 이상이 발생한 시간대를 찾아 로그로 어떤 요청이 실패했는지 확인한다. 애플리케이션은 요청 경로, 상태 코드, 모델 버전과 요청 ID를 구조화된 로그로 표준 출력에 남긴다. 유효한 이미지에서 객체를 찾지 못한 경우는 정상 응답으로 처리한다. 이미지 파싱이나 추론에 실패한 경우에는 오류 종류와 원인을 찾는 데 필요한 정보를 기록한다. 신분증 원본과 렌더링한 이미지는 일반 요청 로그에서 제외한다.

```mermaid
flowchart LR
    APP["BentoML Pod의 표준 출력"] --> ALLOY["Grafana Alloy 로그 수집"]
    ALLOY --> LOKI["Loki에 저장"]
    LOKI --> GRAFANA["Grafana Explore에서 LogQL 조회"]
```

Kubernetes에서는 [Alloy](https://grafana.com/docs/loki/latest/send-data/alloy/)가 Pod 로그를 읽어 Loki로 보낸다. Loki는 스트림의 레이블에 인덱스를 만들고 로그 본문은 청크로 저장한다. `namespace`나 애플리케이션 이름처럼 값의 종류가 적은 필드를 레이블로 쓰고, 요청 ID는 로그 본문에서 검색한다. Alloy가 `namespace`와 `app` 레이블을 붙이고 서비스가 JSON 로그를 남긴다면 아래 LogQL로 특정 요청을 찾을 수 있다.

```logql
{namespace="ch11-serving", app="yolo-bento"} | json | request_id="example-request-id"
```

## Alerting and Notification Routing

Prometheus는 [알림 규칙](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)의 PromQL을 주기적으로 평가한다. 쿼리가 시계열을 반환하면 해당 레이블 집합의 알림이 활성화된다. `for`를 지정하면 알림은 처음에 `pending` 상태가 되고, 조건이 지정한 시간 동안 유지되면 `firing`으로 바뀐다. Operator를 쓰는 환경에서는 규칙을 `PrometheusRule`에 작성하고, Prometheus의 `ruleSelector`와 `ruleNamespaceSelector`가 그 규칙을 고르도록 맞춘다.

`up == 0`은 Prometheus가 찾은 대상에서 마지막 메트릭 수집에 실패했다는 뜻이다. 배포를 삭제하거나 필터를 바꾸면 `up` 시계열 자체가 사라질 수 있다. `absent(up{...})`는 필터에 맞는 시계열이 하나도 없을 때 값 1을 반환한다. 복제본이 여러 개면 대상 하나가 사라져도 나머지 복제본의 시계열이 있는 동안에는 알림이 활성화되지 않는다.

아래는 `namespace="ch11-serving"`, `job="yolo-bento"`인 대상을 감시하는 규칙이다. `job`은 Monitor의 `jobLabel`과 실제 대상 레이블을 확인한 뒤 맞춘다. `ruleSelector`가 레이블을 요구하면 예시의 `metadata.labels`에 추가한다.

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: yolo-serving
  namespace: monitoring
spec:
  groups:
    - name: yolo-serving
      rules:
        - alert: YoloScrapeFailed
          expr: up{namespace="ch11-serving", job="yolo-bento"} == 0
          for: 1m
          labels:
            severity: warning
          annotations:
            summary: "YOLO 메트릭 수집 실패 ({{ $labels.instance }})"
        - alert: YoloTargetsMissing
          expr: absent(up{namespace="ch11-serving", job="yolo-bento"})
          for: 1m
          labels:
            severity: warning
          annotations:
            summary: "YOLO 수집 대상이 조회되지 않음"
```

이 규칙은 메트릭 수집 경로의 이상을 알린다. 사용자 요청에 영향이 있는지는 API 오류율과 대표 추론 요청의 응답으로 확인한다. 대상이 사라진 뒤 `absent()`가 결과를 반환하는 시점은 시계열 만료와 규칙 평가 주기에 따라 달라진다. 일정 구간에 샘플이 하나도 없었는지 확인하려면 `absent_over_time()`을 쓴다.

`firing` 상태의 알림은 [Alertmanager](https://prometheus.io/docs/alerting/latest/alertmanager/)로 전달된다. Alertmanager는 `severity`와 서비스명 같은 레이블로 수신처를 정하고, 관련 알림을 묶어 보낸다. 일시 중지나 억제 규칙도 적용할 수 있다. [이 저장소의 모니터링 설정](../apps/addons/monitoring/values.yaml)에서는 Alertmanager가 꺼져 있다. 알림을 보내려면 Alertmanager를 켜고 수신처를 구성한다.

[AlertmanagerConfig](https://prometheus-operator.dev/docs/developer/alerting/#using-alertmanagerconfig-resources)로 수신처를 설정하면 Alertmanager가 그 리소스를 선택해야 한다. 기본 `OnNamespace` 전략에서는 AlertmanagerConfig의 네임스페이스와 알림의 `namespace` 레이블이 같아야 한다. 예를 들어 `ch11-serving`의 알림을 Slack으로 보내려면 그 네임스페이스에 수신 설정을 두고 웹훅 URL은 Secret으로 참조한다.

## Detecting Data Drift

[6장의 드리프트 검사](chapter6.md#data-drift-and-model-quality)를 이미지와 추천 데이터로 확장한다. 비교 대상은 모델 버전에 연결된 기준 데이터와 일정 기간 수집한 운영 데이터다. 지표 계산 방식과 전처리를 맞추고, 표본 수, 수집 기간과 제외 규칙을 함께 기록한다. 입력이나 예측 분포의 변화는 원인을 조사할 신호다. 입력과 정답의 관계 변화나 실제 성능 저하는 정답이 확보된 표본에서 평가한다.

### Object Detection

이미지는 밝기, 대비, 해상도와 종횡비처럼 비교할 수 있는 속성으로 요약한다. [Deepchecks의 `ImagePropertyDrift`](https://docs.deepchecks.com/stable/vision/auto_checks/train_test_validation/plot_image_property_drift.html)는 두 `VisionData`에서 같은 속성을 계산해 분포를 비교한다. 교재에서 원본 이미지와 밝기만 바꾼 복사본을 비교했을 때, 밝기의 Kolmogorov-Smirnov 드리프트 점수는 약 0.619였고 면적과 종횡비는 0이었다. 이 점수는 두 표본의 분포 차이를 나타낸다.

운영 중에는 이미지 속성, 탐지한 객체 수와 신뢰도를 모델 버전과 함께 기록한다. 카메라나 해상도별로 나눠 보면 전체 분포에서 드러나지 않는 변화도 찾을 수 있다. 어두운 이미지에서 이상이 감지되면 정답 레이블이 있는 저조도 표본으로 탐지 성능을 평가한다. 원본 이미지가 필요하면 평가에 쓰는 표본만 보관하고, 접근 권한과 보관 기간을 정한다.

### Movie Recommendation

교재의 [추천 드리프트 노트북](https://github.com/practical-mlops/movie-recommender-project/blob/fa280c2d42702f6947b86d94c65f61ab410e664b/data_drift/drift.ipynb)은 일부 영화의 평점을 올린 뒤 학습된 잠재 요인의 변화를 비교한다. 예제의 평점 변경 함수는 전달받은 DataFrame을 직접 수정한다. 이후 두 모델이 모두 수정된 데이터로 학습하므로 이 실행으로는 평점 변화의 영향을 분리하기 어렵다. 비교하려면 원본을 보존하고 복사본의 평점만 바꾼 뒤, 난수 시드와 학습 조건을 맞춘다.

별도로 학습한 임베딩은 좌표별로 비교하기 어렵다. 예를 들어 내적으로 평점을 예측하는 행렬 분해에서 사용자와 영화 벡터를 같은 방식으로 회전하면 예측 점수는 유지되고 좌표별 분포는 달라진다. 교재 노트북의 모델은 두 벡터를 원소별로 곱한 뒤 신경망으로 평점을 예측한다. 버전 간 변화는 같은 사용자와 후보 집합에서 예측 점수와 순위로 비교한다. 운영에서는 평점과 클릭이 수집된 조건과 영화별 노출량을 함께 보고, 추천 뒤 사용자 반응을 확보하면 추천 품질을 평가한다.

## Explaining Predictions

모델 자체를 해석할 때는 선형 모델의 계수나 결정 트리의 분기 조건을 살펴본다. 사후 설명은 학습이 끝난 모델에 분석 기법을 적용한다. 설명을 제시할 때는 전체 모델의 경향을 다루는지, 특정 이미지나 추천 하나를 다루는지 밝힌다.

### Eigen-CAM for Object Detection

[Eigen-CAM](https://arxiv.org/abs/2008.00299)은 합성곱 계층 활성화의 주성분을 구해 이미지의 어느 영역에서 반응이 강한지 히트맵으로 표시한다. 추론과 같은 방식으로 이미지를 전처리한 뒤 대상 계층의 활성화를 추출하고, 만든 히트맵을 원본 이미지에 겹친다. 이 작업에는 모델 재학습이나 기울기 역전파가 필요하지 않다.

신분증 탐지에서는 카드 영역과 배경 중 어느 곳에서 강한 활성화가 나타나는지 비교할 수 있다. 모서리나 얼굴에 강한 반응이 보이면 해당 영역을 가린 이미지나 얼굴 없는 카드에서도 탐지 성능을 확인한다. 기본 Eigen-CAM은 특정 경계 상자나 클래스 점수에 대한 인과적 기여를 직접 계산하지 않으므로, 히트맵은 추가 검증이 필요한 입력을 찾는 데 사용한다.

### Explainable Matrix Factorization for Recommendation

[설명 가능한 행렬 분해(EMF)](https://gdac.uqam.ca/WWW2016-Proceedings/companion/p5.pdf)는 사용자와 아이템의 잠재 벡터를 학습할 때 설명 가능성 점수를 가중치로 쓰는 항을 더한다. 이웃 사용자의 평점에서 설명 근거를 만들기 쉬운 사용자와 아이템 쌍의 벡터가 가까워지도록 유도한다. 교재 저장소의 [EMF 구현](https://github.com/practical-mlops/movie-recommender-project/blob/main/explainability/model/emf.py)은 유사 사용자를 고른 뒤 기준 점수 이상인 평점을 합산하고 정규화해 가중치를 만든다.

추천 결과에 붙이는 설명은 해당 영화를 평가한 이웃의 평점을 집계한다. 예를 들어 `{3: 1, 4: 4, 5: 4}`는 그 영화를 평가한 이웃 9명 중 8명이 4점 이상을 줬다는 뜻이다. 이웃의 평점이 없으면 설명을 비워 둔다. 교재 예시의 `expl_reg_term=0.0`은 학습에서 설명 가능성 항의 가중치를 0으로 둔다. 추천 뒤에 표시하는 이웃 평점은 이 설정과 별도로 계산한다.
