"""
handler.py — Lambda entrypoint.

Nhận event từ EventBridge Scheduler (Scheduled scanner):
    { "mode": "scan", "cluster": "DEV-EC2-CLUSTER" }

Luồng xử lý:
  1. Validate event
  2. Gọi scanner.scan_cluster()
  3. Upload report lên S3 (notifier.save_report)
  4. Gửi Slack alert nếu có idle service (notifier.send_slack)
  5. Trả về HTTP-style response dict

Phần on-demand query ("mode": "query") để dành cho giai đoạn sau.
"""

import json
import logging

from notifier import save_report, send_slack
from scanner import scan_cluster

# ── Logging ───────────────────────────────────────────────────────────────────
# Lambda ghi log trực tiếp ra CloudWatch Logs.
# Format đơn giản — timestamp đã được Lambda tự inject.
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)


# ── Lambda handler ────────────────────────────────────────────────────────────

def lambda_handler(event: dict, context) -> dict:
    """
    AWS Lambda entry point.

    Args:
        event:   Payload từ EventBridge hoặc test invocation.
        context: Lambda context object (không dùng trực tiếp).

    Returns:
        Dict {"statusCode": int, "body": str (JSON)}.
    """
    logger.info("Received event: %s", json.dumps(event))

    mode = event.get("mode", "scan")

    # ── Scheduled scanner ─────────────────────────────────────────────────
    if mode == "scan":
        cluster = event.get("cluster", "").strip()
        if not cluster:
            logger.error("Missing 'cluster' in event payload")
            return {
                "statusCode": 400,
                "body": json.dumps({"error": "Missing required field: cluster"}),
            }

        # 1. Scan
        report = scan_cluster(cluster)

        # 2. Lưu report lên S3
        s3_key = save_report(report)
        if s3_key:
            report["s3_report_key"] = s3_key

        # 3. Gửi Slack alert nếu phát hiện idle service
        if report["idle_count"] > 0:
            send_slack(report)

        return {
            "statusCode": 200,
            "body": json.dumps(report, default=str),
        }

    # ── On-demand query (giai đoạn sau) ──────────────────────────────────
    elif mode == "query":
        logger.warning("on-demand query mode is not yet implemented")
        return {
            "statusCode": 501,
            "body": json.dumps({"error": "on-demand query mode not implemented yet"}),
        }

    # ── Unknown mode ──────────────────────────────────────────────────────
    else:
        logger.error("Unknown mode: '%s'", mode)
        return {
            "statusCode": 400,
            "body": json.dumps({"error": f"Unknown mode: {mode}"}),
        }


# ── Local development entrypoint ──────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    # Sử dụng: python handler.py <cluster-name>
    # Ví dụ:   python handler.py prod-cluster
    cluster_arg = sys.argv[1] if len(sys.argv) > 1 else "prod-cluster"
    test_event = {"mode": "scan", "cluster": cluster_arg}

    result = lambda_handler(test_event, context=None)
    print(json.dumps(json.loads(result["body"]), indent=2, ensure_ascii=False))
