# ECS Cluster Health Agent

Hệ thống agent tự động giám sát ECS cluster trên AWS, phát hiện các service đang lãng phí tài nguyên (idle) thông qua mô hình toán học phân tích xu hướng — thay vì dùng ngưỡng cứng.

---

## Mục lục

- [Tổng quan](#tổng-quan)
- [Kiến trúc](#kiến-trúc)
- [Pipeline phân loại service](#pipeline-phân-loại-service)
- [Mô hình toán học](#mô-hình-toán-học)
- [Cấu trúc dự án](#cấu-trúc-dự-án)
- [Cài đặt & triển khai](#cài-đặt--triển-khai)
- [Cấu hình](#cấu-hình)
- [IAM Permissions](#iam-permissions)
- [Chế độ hoạt động](#chế-độ-hoạt-động)
- [Output & Alert](#output--alert)

---

## Tổng quan

Agent hoạt động theo hai chế độ song song trên cùng một codebase:

| Chế độ | Kích hoạt | Mục đích |
|---|---|---|
| **On-demand query** | API Gateway / người dùng gửi câu hỏi | Trả lời thông tin cluster bất kỳ lúc nào bằng ngôn ngữ tự nhiên | (Phần này sẽ thực hiện sau)
| **Scheduled scanner** | EventBridge Scheduler (định kỳ) | Quét toàn bộ cluster, phát hiện service idle, gửi alert | (Ưu tiên thực hiện phần này trước)

### Định nghĩa "idle"

Một service bị coi là idle khi nó **không phục vụ traffic và không thực hiện công việc có ý nghĩa**, cụ thể:

- **Web service / API** (có ALB target group): `request count < 1` trong window quét
- **Batch job / Worker** (không có target group): CPU utilization thấp **và** đang có xu hướng giảm tiếp theo mô hình toán học

---

## Kiến trúc

```
┌─ Trigger ──────────────────────────────────────────────────────────┐
│  EventBridge Scheduler  ──────────────────┐                        │
│  API Gateway (on-demand)  ────────────────┤                        │
└───────────────────────────────────────────┼────────────────────────┘
                                            ▼
┌─ Compute (Lambda / ECS Task) ──────────────────────────────────────┐
│                                                                     │
│   handler.py          ← entrypoint, phân biệt 2 chế độ            │
│   scanner.py          ← orchestrator, gọi 3 tools, merge kết quả  │
│   threshold_engine.py ← mô hình toán học, phân loại idle          │
│                                                                     │
│   tools/                                                            │
│   ├── ecs_tool.py          Tool 1 — ECS API                        │
│   ├── cloudwatch_tool.py   Tool 2 — CPU time-series                │
│   └── elb_tool.py          Tool 3 — Target group + request count   │
└─────────────────────────────────────────────────────────────────────┘
                            │
          ┌─────────────────┼──────────────────┐
          ▼                 ▼                  ▼
     DynamoDB/S3        SNS Topic          S3 Report
  (history, config)   (alert channel)    (JSON output)
```

### AWS Services sử dụng

| Service | Vai trò |
|---|---|
| **AWS Lambda** | Runtime cho agent |
| **Amazon ECS** | Nguồn dữ liệu — services, tasks |
| **Amazon CloudWatch** | Metrics — CPUUtilization, RequestCountPerTarget |
| **Amazon ELB / ALB** | Target groups — longest-match với service name |
| **Amazon EventBridge** | Scheduler định kỳ |
| **Amazon SNS** | Gửi alert khi phát hiện idle |
| **Amazon S3** | Lưu scan report JSON và CPU history |

---

## Pipeline phân loại service

Mỗi lần scan, agent thực hiện tuần tự theo pipeline sau:

```
Tool 1: Lấy danh sách ECS services
          │
          ▼
Tool 3: Tìm target group (xét trong mỗi ecs service kiểm tra xem nó có target group không)
          │
    ┌─────┴──────┐
    │            │
  Có TG        Không có TG
    │            │
    ▼            ▼
Xét request   Xét CPU utilization
count         (batch job / worker)
    │            │
req < 1    ┌────┴────┐
    │       │         │
    ▼    Ngắn hạn  Dài hạn
  Idle   (<200pts) (≥200pts)
           │         │
        EWMA +    Z-score
        slope     baseline
```

### Tìm target group — ECS service metadata

ECS service khi được tạo kèm ALB sẽ có thông tin target group gắn trực tiếp
vào field `loadBalancers` trong response của `describe_services`. Agent đọc
thẳng field này thay vì tìm kiếm theo tên.

```python
load_balancers   = svc.get("loadBalancers", [])
target_group_arn = load_balancers[0].get("targetGroupArn") if load_balancers else None
```

Nếu `target_group_arn` có giá trị → service là web/API, chuyển sang xét
request count. Nếu `None` → service là batch job/worker, chuyển sang xét
CPU utilization.

## Mô hình toán học

### Mô hình 1 — EWMA + Linear slope (service ngắn hạn)

Dùng cho service có ít hơn 200 datapoints lịch sử (tương đương < ~17 giờ nếu lấy mỗi 5 phút).

**Bước 1 — Làm mịn spike bằng EWMA:**
```
S_t = α × x_t + (1 - α) × S_{t-1}     (α = 0.3)
```

**Bước 2 — Tính slope qua Linear Regression:**
```
y = a×t + b   →   slope = a
```

**Kết luận:** `cpu_avg < threshold AND slope < -0.05` → idle

Slope âm có nghĩa đường thẳng fit qua các điểm CPU đang đi xuống. Service có CPU thấp nhưng slope dương (đang phục hồi) sẽ bị bỏ qua.

---

### Mô hình 2 — Z-score trên EWMA baseline (service dài hạn)

Dùng cho service có từ 200 datapoints lịch sử trở lên (≥ ~1 tuần).

**Thay vì so với ngưỡng tuyệt đối, Z-score hỏi:** *"CPU hiện tại thấp bất thường so với chính service này không?"*

```
z = (cpu_hiện_tại - μ_lịch_sử) / σ_lịch_sử
```

**Kết luận:** `z < -2.0` → CPU đang thấp hơn 2 độ lệch chuẩn so với baseline → idle

Điều này cho phép phát hiện service chạy bình thường ở 40% CPU mà đột ngột giảm xuống 5% — dù 5% thoạt nhìn không phải là thấp tuyệt đối.

---

## Cấu trúc dự án

```
ecs-health-agent/
├── handler.py              # Lambda entrypoint
├── scanner.py              # Orchestrator — gọi 3 tools, merge kết quả
├── threshold_engine.py     # Mô hình toán học, phân loại idle
├── config.py               # Đọc cấu hình từ environment variables
├── notifier.py             # Gửi SNS / Slack webhook
│
├── tools/
│   ├── ecs_tool.py         # Tool 1: list/describe services & tasks
│   ├── cloudwatch_tool.py  # Tool 2: CPU time-series từ CloudWatch
│   └── elb_tool.py         # Tool 3: longest-match TG + request count
│
├── models/
│   ├── ewma_slope.py       # Mô hình ngắn hạn
│   └── zscore.py           # Mô hình dài hạn
│
├── requirements.txt
└── README.md
```

---

## Cài đặt & triển khai

### Yêu cầu

- Python 3.12+
- AWS CLI đã cấu hình
- `numpy` (dependency duy nhất cho mô hình toán học)

### Cài đặt dependencies

```bash
pip install -r requirements.txt
```

`requirements.txt`:
```
boto3>=1.34
numpy>=1.26
requests>=2.31    # cho Slack webhook (tuỳ chọn)
```

### Deploy Lambda

```bash
# Đóng gói
zip -r agent.zip handler.py scanner.py threshold_engine.py \
    config.py notifier.py tools/ models/

# Upload lên Lambda
aws lambda update-function-code \
    --function-name ecs-health-agent \
    --zip-file fileb://agent.zip
```

### Thiết lập EventBridge Scheduler

```bash
aws scheduler create-schedule \
    --name ecs-agent-scan \
    --schedule-expression "rate(15 minutes)" \
    --target '{"Arn": "<LAMBDA_ARN>", "RoleArn": "<ROLE_ARN>",
               "Input": "{\"mode\": \"scan\", \"cluster\": \"prod-cluster\"}"}' \
    --flexible-time-window '{"Mode": "OFF"}'
```

---

## Cấu hình

Tất cả cấu hình lưu trong **Lambda environment variables** — không cần DynamoDB, không cần redeploy để thay đổi ngưỡng.

| Variable | Mặc định | Mô tả |
|---|---|---|
| `CLUSTER_NAME` | _(bắt buộc)_ | Tên ECS cluster cần quét |
| `SCAN_WINDOW_MINUTES` | `15` | Cửa sổ thời gian lấy metrics |
| `CPU_AVG_THRESHOLD` | `15.0` | Ngưỡng CPU trung bình (%) cho EWMA+slope |
| `SLOPE_THRESHOLD` | `-0.05` | Ngưỡng slope âm để xác nhận xu hướng giảm |
| `ZSCORE_THRESHOLD` | `-2.0` | Ngưỡng Z-score để xác nhận bất thường |
| `EWMA_ALPHA` | `0.3` | Hệ số làm mịn EWMA (0→1, cao hơn = nhạy hơn) |
| `HISTORY_MIN_POINTS` | `200` | Số điểm tối thiểu để dùng mô hình dài hạn |
| `HISTORY_BUCKET` | _(tuỳ chọn)_ | S3 bucket lưu CPU history theo service |
| `SNS_TOPIC_ARN` | _(tuỳ chọn)_ | ARN SNS topic để gửi alert |
| `SLACK_WEBHOOK_URL` | _(tuỳ chọn)_ | Slack webhook URL để gửi thông báo |

---

## IAM Permissions

Lambda execution role cần tối thiểu:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ecs:ListClusters", "ecs:DescribeClusters",
        "ecs:ListServices", "ecs:DescribeServices",
        "ecs:ListTasks",    "ecs:DescribeTasks"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "cloudwatch:GetMetricStatistics",
        "cloudwatch:ListMetrics"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "elasticloadbalancing:DescribeTargetGroups",
        "elasticloadbalancing:DescribeLoadBalancers"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": ["sns:Publish"],
      "Resource": "<SNS_TOPIC_ARN>"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::<HISTORY_BUCKET>/*"
    }
  ]
}
```

---

## Chế độ hoạt động

### Scheduled scanner

EventBridge gửi payload sau đến Lambda:

```json
{ "mode": "scan", "cluster": "prod-cluster" }
```

Handler nhận diện `mode=scan`, chạy `scanner.scan_cluster()`, gửi alert nếu phát hiện idle service.

### On-demand query

Người dùng gửi câu hỏi qua API Gateway:

```json
{ "query": "cluster hiện có bao nhiêu service đang chạy?" }
```

Handler gọi Claude API với tool calling, agent tự quyết định gọi tool nào để trả lời.

---

## Output & Alert

### Cấu trúc scan report

```json
{
  "cluster": "prod-cluster",
  "scanned_at": "2026-05-08T10:30:00Z",
  "total_services": 24,
  "idle_count": 3,
  "idle_services": [
    {
      "service": "api-payment-prod",
      "type": "web_idle",
      "target_group": "api-payment-prod-tg",
      "request_count": 0
    },
    {
      "service": "worker-report-gen",
      "type": "batch_idle",
      "model": "ewma_slope",
      "cpu_avg": 2.4,
      "slope": -0.18
    },
    {
      "service": "data-sync-legacy",
      "type": "batch_idle",
      "model": "zscore",
      "cpu_avg": 3.1,
      "z_score": -2.7
    }
  ]
}
```

### Alert SNS / Slack

Khi `idle_count > 0`, agent gửi thông báo tóm tắt danh sách service idle kèm loại (`web_idle` / `batch_idle`) và số liệu liên quan để team có thể điều tra hoặc dọn dẹp.
