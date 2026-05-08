"""
notifier.py — Lưu scan report và gửi Slack alert (tuỳ chọn).

Chế độ lưu report (ưu tiên theo thứ tự):
  1. LOCAL_REPORT_PATH set → ghi file JSON local, ghi đè mỗi lần chạy (dùng khi test)
  2. REPORT_BUCKET set    → upload JSON lên S3 (dùng khi deploy Lambda)
  3. Cả hai đều trống    → chỉ log warning, không lưu

Slack webhook là tuỳ chọn — chỉ gửi khi SLACK_WEBHOOK_URL được set.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import boto3
import requests

from config import get_config

logger = logging.getLogger(__name__)


# ── Report output ────────────────────────────────────────────────────────────

def save_report(report: dict) -> str | None:
    """
    Lưu scan report JSON theo chế độ phù hợp:
      - LOCAL_REPORT_PATH set → ghi file local (ghi đè)
      - REPORT_BUCKET set     → upload S3
      - Cả hai trống          → warning, bỏ qua

    Args:
        report: Dict scan report chuẩn (theo schema trong README).

    Returns:
        Đường dẫn file local hoặc S3 key đã lưu. None nếu bỏ qua.
    """
    cfg = get_config()
    local_path = cfg["local_report_path"]

    # ── Chế độ 1: Ghi file local (dùng khi test trên Ubuntu) ─────────────
    if local_path:
        return _save_local(report, local_path)

    # ── Chế độ 2: Upload S3 (dùng khi deploy Lambda) ─────────────────────
    bucket = cfg["report_bucket"]
    if bucket:
        return _save_s3(report, bucket)

    logger.warning("Neither LOCAL_REPORT_PATH nor REPORT_BUCKET is set — report not saved")
    return None


def _save_local(report: dict, path: str) -> str:
    """
    Ghi report JSON ra file local, ghi đè nếu đã tồn tại.

    Args:
        report: Dict scan report.
        path:   Đường dẫn file, ví dụ: /home/user/ecs-report.json

    Returns:
        Đường dẫn file đã ghi.
    """
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)  # tạo thư mục nếu chưa có

    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    logger.info("Scan report saved locally → %s", output_path.resolve())
    return str(output_path.resolve())


def _save_s3(report: dict, bucket: str) -> str:
    """
    Upload report JSON lên S3.
    Path: scan-reports/<cluster>/<YYYYMMDDTHHMMSSz>.json

    Returns:
        S3 key đã upload.
    """
    s3 = boto3.client("s3")
    cluster = report.get("cluster", "unknown")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    key = f"scan-reports/{cluster}/{timestamp}.json"

    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(report, indent=2, default=str),
        ContentType="application/json",
    )
    logger.info("Scan report uploaded → s3://%s/%s", bucket, key)
    return key


# ── Slack Webhook ─────────────────────────────────────────────────────────────

def send_slack(report: dict) -> None:
    """
    Gửi tóm tắt danh sách idle service lên Slack.

    Chỉ gửi khi SLACK_WEBHOOK_URL được set VÀ có ít nhất 1 idle service.
    Lỗi kết nối được bắt và log, không raise exception để không làm gián đoạn pipeline.

    Args:
        report: Dict scan report chuẩn.
    """
    cfg = get_config()
    webhook_url = cfg["slack_webhook_url"]
    if not webhook_url:
        return

    idle_services = report.get("idle_services", [])
    if not idle_services:
        return

    cluster = report["cluster"]
    idle_count = report["idle_count"]
    total = report["total_services"]

    lines = [
        f":red_circle: *ECS Idle Alert — `{cluster}`*",
        f"*{idle_count} idle* / {total} total services\n",
    ]

    for svc in idle_services:
        name = svc["service"]
        if svc["type"] == "web_idle":
            lines.append(f"  • `{name}` — *web_idle* | requests={svc['request_count']:.0f}")
        else:
            model = svc["model"]
            cpu = svc["cpu_avg"]
            if model == "ewma_slope":
                extra = f"slope={svc.get('slope', 'n/a')}"
            else:
                extra = f"z={svc.get('z_score', 'n/a')}"
            lines.append(f"  • `{name}` — *batch_idle* [{model}] | cpu={cpu}% {extra}")

    payload = {"text": "\n".join(lines)}

    try:
        resp = requests.post(webhook_url, json=payload, timeout=5)
        resp.raise_for_status()
        logger.info("Slack notification sent (%d idle services)", idle_count)
    except requests.RequestException as exc:
        logger.error("Failed to send Slack notification: %s", exc)
