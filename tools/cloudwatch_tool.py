"""
tools/cloudwatch_tool.py — Tool 2: Lấy CPU time-series từ Amazon CloudWatch.

Truy vấn metric CPUUtilization (namespace AWS/ECS) cho một ECS service
trong khoảng thời gian đúng 1 tuần (7 ngày) tính từ thời điểm hiện tại.

Constraint CloudWatch:
  - Tối đa 1440 datapoints / response
  - 7 ngày × 24 giờ × 60 phút / 10 phút = 1008 datapoints → nằm trong giới hạn
  → Period cố định 600 giây (10 phút/datapoint)
"""

import logging
from datetime import datetime, timezone, timedelta

import boto3

logger = logging.getLogger(__name__)

# Cửa sổ thời gian cố định: 1 tuần
_WINDOW_MINUTES: int = 10_080       # 7 * 24 * 60

# Granularity: 10 phút/datapoint → 1008 pts/tuần, trong giới hạn CW 1440
_PERIOD_SECONDS: int = 600


def get_cpu_metrics(
    cluster: str,
    service_name: str,
) -> list[float]:
    """
    Lấy chuỗi giá trị CPUUtilization (%) trong 1 tuần gần nhất.

    Datapoints được sắp xếp chronological (cũ → mới) trước khi trả về.

    Args:
        cluster:      Tên ECS cluster.
        service_name: Tên ECS service (không phải ARN).

    Returns:
        Danh sách float % CPU, tối đa ~1008 điểm.
        Trả về [] nếu CloudWatch không có dữ liệu.
    """
    client = boto3.client("cloudwatch")
    end_time   = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=_WINDOW_MINUTES)

    resp = client.get_metric_statistics(
        Namespace="AWS/ECS",
        MetricName="CPUUtilization",
        Dimensions=[
            {"Name": "ClusterName", "Value": cluster},
            {"Name": "ServiceName", "Value": service_name},
        ],
        StartTime=start_time,
        EndTime=end_time,
        Period=_PERIOD_SECONDS,
        Statistics=["Average"],
    )

    datapoints = sorted(resp.get("Datapoints", []), key=lambda d: d["Timestamp"])
    cpu_series = [dp["Average"] for dp in datapoints]

    logger.debug(
        "CPU metrics for '%s/%s': %d points over 7 days (period=%ds)",
        cluster, service_name, len(cpu_series), _PERIOD_SECONDS,
    )
    return cpu_series
