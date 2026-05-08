"""
scanner.py — Orchestrator: chạy pipeline 3 tools, phân loại từng service, trả về scan report.

Pipeline:
  Tool 1 (ecs_tool)        → list & describe tất cả services
  Tool 3 (elb_tool)        → nếu service có loadBalancers → lấy request count
  Tool 2 (cloudwatch_tool) → nếu service không có TG → lấy CPU time-series
  threshold_engine          → phân loại idle cho batch service
"""

import logging
from datetime import datetime, timezone

from threshold_engine import classify_batch_service
from tools import cloudwatch_tool, ecs_tool, elb_tool

logger = logging.getLogger(__name__)


def scan_cluster(cluster: str) -> dict:
    """
    Quét toàn bộ services trong ECS cluster và phân loại idle.

    Args:
        cluster: Tên ECS cluster cần quét.

    Returns:
        Scan report dict theo schema:
        {
          "cluster":        str,
          "scanned_at":     ISO-8601 timestamp,
          "total_services": int,
          "idle_count":     int,
          "idle_services":  list[dict],
        }
    """
    scanned_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    logger.info("Scanning cluster '%s' (window=7 days) …", cluster)

    # ── Tool 1: Lấy danh sách services ───────────────────────────────────────
    service_arns = ecs_tool.list_all_services(cluster)
    if not service_arns:
        logger.warning("No services found in cluster '%s'", cluster)
        return _build_report(cluster, scanned_at, total=0, idle_services=[])

    services = ecs_tool.describe_services(cluster, service_arns)
    logger.info("Describing %d services …", len(services))

    idle_services: list[dict] = []

    for svc in services:
        service_name: str = svc["serviceName"]

        # Bỏ qua service không có running task (tránh false positive)
        if svc.get("runningCount", 0) == 0:
            logger.debug("Skipping '%s' — no running tasks", service_name)
            continue

        # ── Xác định loại service ─────────────────────────────────────────
        load_balancers = svc.get("loadBalancers", [])
        target_group_arn: str | None = (
            load_balancers[0].get("targetGroupArn") if load_balancers else None
        )

        if target_group_arn:
            # ── Web/API service: xét request count ───────────────────────
            _handle_web_service(service_name, target_group_arn, idle_services)
        else:
            # ── Batch/Worker service: xét CPU utilization ─────────────────
            _handle_batch_service(cluster, service_name, idle_services)

    logger.info(
        "Scan complete — %d idle / %d total services",
        len(idle_services), len(services),
    )
    return _build_report(cluster, scanned_at, total=len(services), idle_services=idle_services)


# ── Private helpers ────────────────────────────────────────────────────────────

def _handle_web_service(
    service_name: str,
    target_group_arn: str,
    idle_services: list[dict],
) -> None:
    """Kiểm tra idle cho web/API service qua request count (7 ngày)."""
    try:
        request_count = elb_tool.get_request_count(target_group_arn)
    except Exception as exc:
        logger.error("Failed to get request count for '%s': %s", service_name, exc)
        return

    logger.debug("Service '%s' (web): request_count=%.1f", service_name, request_count)

    if request_count < 1:
        idle_services.append({
            "service": service_name,
            "type": "web_idle",
            "target_group": target_group_arn,
            "request_count": request_count,
        })
        logger.info("IDLE (web)  '%s' — requests=%.1f", service_name, request_count)


def _handle_batch_service(
    cluster: str,
    service_name: str,
    idle_services: list[dict],
) -> None:
    """Kiểm tra idle cho batch/worker service qua CPU utilization (7 ngày)."""
    try:
        cpu_series = cloudwatch_tool.get_cpu_metrics(cluster, service_name)
    except Exception as exc:
        logger.error("Failed to get CPU metrics for '%s': %s", service_name, exc)
        return

    if not cpu_series:
        logger.debug("No CPU data for '%s' — skipping", service_name)
        return

    result = classify_batch_service(service_name, cpu_series)

    logger.debug(
        "Service '%s' (batch/%s): cpu_avg=%.2f, is_idle=%s",
        service_name, result["model"], result["cpu_avg"], result["is_idle"],
    )

    if result["is_idle"]:
        entry: dict = {
            "service": service_name,
            "type": "batch_idle",
            "model": result["model"],
            "cpu_avg": result["cpu_avg"],
        }
        # Thêm metric đặc trưng của từng mô hình
        if result["model"] == "ewma_slope":
            entry["slope"] = result["slope"]
        else:
            entry["z_score"] = result["z_score"]

        idle_services.append(entry)
        logger.info(
            "IDLE (batch/%s) '%s' — cpu_avg=%.2f",
            result["model"], service_name, result["cpu_avg"],
        )


def _build_report(
    cluster: str,
    scanned_at: str,
    total: int,
    idle_services: list[dict],
) -> dict:
    """Xây dựng scan report dict theo schema trong README."""
    return {
        "cluster": cluster,
        "scanned_at": scanned_at,
        "total_services": total,
        "idle_count": len(idle_services),
        "idle_services": idle_services,
    }
