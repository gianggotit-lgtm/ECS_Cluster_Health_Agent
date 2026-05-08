# AWS Setup — ECS Cluster Health Agent

Các bước cần thực hiện trên AWS **trước khi** chạy `python handler.py` hoặc deploy Lambda.

---

## Checklist tổng quan

- [ ] 1. Cấu hình AWS CLI credentials (local)
- [ ] 2. Tạo S3 bucket lưu scan report
- [ ] 3. Tạo IAM Policy
- [ ] 4. Tạo IAM User (local test) hoặc IAM Role (Lambda)
- [ ] 5. Tạo Slack Incoming Webhook (tuỳ chọn)
- [ ] 6. Set environment variables
- [ ] 7. Kiểm tra ECS cluster tồn tại

---

## Bước 1 — Cấu hình AWS CLI credentials (chạy local)

> Bỏ qua bước này nếu deploy lên Lambda (Lambda dùng IAM Role tự động).

```bash
aws configure
```

Nhập lần lượt:
```
AWS Access Key ID:     AKIA...
AWS Secret Access Key: xxxxxx
Default region name:   ap-southeast-1      ← đổi theo region của bạn
Default output format: json
```

Kiểm tra credentials hoạt động:
```bash
aws sts get-caller-identity
```

---

## Bước 2 — Tạo S3 Bucket lưu scan report

```bash
aws s3api create-bucket \
    --bucket ecs-health-agent-reports \
    --region ap-southeast-1 \
    --create-bucket-configuration LocationConstraint=ap-southeast-1
```

Bật versioning (tuỳ chọn, khuyến nghị):
```bash
aws s3api put-bucket-versioning \
    --bucket ecs-health-agent-reports \
    --versioning-configuration Status=Enabled
```

> **Lưu ý:** Tên bucket phải globally unique. Đổi `ecs-health-agent-reports` thành tên của bạn.

---

## Bước 3 — Tạo IAM Policy

Tạo file `ecs-agent-policy.json`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ECSRead",
      "Effect": "Allow",
      "Action": [
        "ecs:ListClusters",
        "ecs:DescribeClusters",
        "ecs:ListServices",
        "ecs:DescribeServices",
        "ecs:ListTasks",
        "ecs:DescribeTasks"
      ],
      "Resource": "*"
    },
    {
      "Sid": "CloudWatchRead",
      "Effect": "Allow",
      "Action": [
        "cloudwatch:GetMetricStatistics",
        "cloudwatch:ListMetrics"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ELBRead",
      "Effect": "Allow",
      "Action": [
        "elasticloadbalancing:DescribeTargetGroups",
        "elasticloadbalancing:DescribeLoadBalancers"
      ],
      "Resource": "*"
    },
    {
      "Sid": "S3ReportWrite",
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::ecs-health-agent-reports/*"
    }
  ]
}
```

Tạo policy trên AWS:
```bash
aws iam create-policy \
    --policy-name ECSHealthAgentPolicy \
    --policy-document file://ecs-agent-policy.json
```

Ghi lại Policy ARN trả về, dạng:
```
arn:aws:iam::<ACCOUNT_ID>:policy/ECSHealthAgentPolicy
```

---

## Bước 4A — IAM User (dành cho local test)

```bash
# Tạo user
aws iam create-user --user-name ecs-health-agent-local

# Gắn policy
aws iam attach-user-policy \
    --user-name ecs-health-agent-local \
    --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/ECSHealthAgentPolicy

# Tạo access key
aws iam create-access-key --user-name ecs-health-agent-local
```

Output trả về `AccessKeyId` và `SecretAccessKey` — dùng cho `aws configure` ở Bước 1.

---

## Bước 4B — IAM Role (dành cho Lambda deploy)

```bash
# Trust policy cho Lambda
cat > lambda-trust-policy.json << 'EOF'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Service": "lambda.amazonaws.com" },
    "Action": "sts:AssumeRole"
  }]
}
EOF

# Tạo role
aws iam create-role \
    --role-name ECSHealthAgentRole \
    --assume-role-policy-document file://lambda-trust-policy.json

# Gắn policy vừa tạo
aws iam attach-role-policy \
    --role-name ECSHealthAgentRole \
    --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/ECSHealthAgentPolicy

# Gắn thêm policy để Lambda ghi CloudWatch Logs
aws iam attach-role-policy \
    --role-name ECSHealthAgentRole \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

---

## Bước 5 — Tạo Slack Incoming Webhook (tuỳ chọn)

1. Truy cập [https://api.slack.com/apps](https://api.slack.com/apps)
2. Chọn **Create New App** → **From scratch**
3. Chọn workspace và đặt tên app (ví dụ: `ECS Health Agent`)
4. Vào **Incoming Webhooks** → bật ON → **Add New Webhook to Workspace**
5. Chọn channel nhận alert → **Allow**
6. Copy Webhook URL dạng:
   ```
   https://hooks.slack.com/services/T.../B.../xxxx
   ```

---

## Bước 6 — Set Environment Variables

### Chạy local (PowerShell)

```powershell
$env:REPORT_BUCKET      = "ecs-health-agent-reports"
$env:SLACK_WEBHOOK_URL  = "https://hooks.slack.com/services/..."   # tuỳ chọn

# Tuỳ chỉnh ngưỡng (có thể bỏ qua, dùng default)
$env:CPU_AVG_THRESHOLD  = "15.0"
$env:SLOPE_THRESHOLD    = "-0.05"
$env:ZSCORE_THRESHOLD   = "-2.0"
$env:EWMA_ALPHA         = "0.3"
$env:HISTORY_MIN_POINTS = "200"
```

### Chạy local (bash/zsh)

```bash
export REPORT_BUCKET="ecs-health-agent-reports"
export SLACK_WEBHOOK_URL="https://hooks.slack.com/services/..."   # tuỳ chọn
```

### Trên Lambda (console hoặc CLI)

```bash
aws lambda update-function-configuration \
    --function-name ecs-health-agent \
    --environment "Variables={
        REPORT_BUCKET=ecs-health-agent-reports,
        SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...,
        CPU_AVG_THRESHOLD=15.0,
        SLOPE_THRESHOLD=-0.05,
        ZSCORE_THRESHOLD=-2.0
    }"
```

---

## Bước 7 — Kiểm tra ECS Cluster tồn tại

```bash
# Liệt kê clusters hiện có
aws ecs list-clusters

# Verify cluster cụ thể
aws ecs describe-clusters --clusters prod-cluster
```

Đảm bảo cluster đang ở trạng thái `ACTIVE` trước khi chạy agent.

---

## Chạy thử (local)

Sau khi hoàn thành tất cả bước trên:

```bash
# Cài dependencies
pip install -r requirements.txt

# Chạy scan
python handler.py prod-cluster
```

Output mẫu khi thành công:
```json
{
  "cluster": "prod-cluster",
  "scanned_at": "2026-05-08T10:30:00Z",
  "total_services": 24,
  "idle_count": 2,
  "idle_services": [...],
  "s3_report_key": "scan-reports/prod-cluster/20260508T103000Z.json"
}
```

---

## Xác nhận report đã lên S3

```bash
aws s3 ls s3://ecs-health-agent-reports/scan-reports/prod-cluster/ --recursive
```
