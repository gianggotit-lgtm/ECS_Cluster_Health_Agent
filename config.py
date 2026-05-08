"""
config.py — Đọc toàn bộ cấu hình từ Lambda environment variables.

Tất cả giá trị đều có default hợp lý; chỉ CLUSTER_NAME là bắt buộc
(được truyền qua event payload, không qua env var).
"""

import os


def get_config() -> dict:
    """Trả về dict cấu hình đọc từ environment variables."""
    return {
        # ── EWMA + Slope model (short-term, < HISTORY_MIN_POINTS) ─────────
        "cpu_avg_threshold": float(os.environ.get("CPU_AVG_THRESHOLD", "15.0")),
        "slope_threshold": float(os.environ.get("SLOPE_THRESHOLD", "-0.05")),
        "ewma_alpha": float(os.environ.get("EWMA_ALPHA", "0.3")),

        # ── Z-score model (long-term, >= HISTORY_MIN_POINTS) ──────────────
        "zscore_threshold": float(os.environ.get("ZSCORE_THRESHOLD", "-2.0")),
        "history_min_points": int(os.environ.get("HISTORY_MIN_POINTS", "200")),

        # ── Output ────────────────────────────────────────────────────────
        # Ghi file JSON local (ghi đè mỗi lần chạy) — dùng khi test trên Ubuntu
        # Ví dụ: /home/ubuntu/ecs-scan-report.json
        "local_report_path": os.environ.get("LOCAL_REPORT_PATH", "/home/giangotit/ecs-report.json"),

        # S3 bucket để lưu scan report JSON — dùng khi deploy Lambda
        "report_bucket": os.environ.get("REPORT_BUCKET", ""),

        # Slack webhook URL (tuỳ chọn)
        "slack_webhook_url": os.environ.get("SLACK_WEBHOOK_URL", ""),
    }
