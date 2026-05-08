"""
tools/elb_tool.py — Tool 3: Lấy tổng request count từ ALB target group.

Truy vấn metric RequestCountPerTarget (namespace AWS/ApplicationELB) trong
khoảng thời gian đúng 1 tuần (7 ngày) tính từ thời điểm hiện tại.

Period = 604800 giây (= đúng 1 tuần) → CloudWatch trả về 1 datapoint duy nhất
là tổng request trong toàn bộ tuần.

Lưu ý dimension:
  ARN:  arn:aws:elasticloadbalancing:<region>:<account>:targetgroup/<name>/<id>
  Dim:  targetgroup/<name>/<id>   (phần sau dấu ":" cuối cùng)
"""

import logging
from datetime import datetime, timezone, timedelta

import boto3

logger = logging.getLogger(__name__)

# Cửa sổ thời gian cố định: 1 tuần
_WINDOW_MINUTES: int  = 10_080          # 7 * 24 * 60
_WINDOW_SECONDS: int  = 604_800         # 7 * 24 * 3600


def _extract_tg_dimension(target_group_arn: str) -> str:
    """
    Chuyển đổi target group ARN → dimension value cho CloudWatch.

    Ví dụ:
        Input:  arn:aws:elasticloadbalancing:ap-southeast-1:123456:targetgroup/my-tg/abc123
        Output: targetgroup/my-tg/abc123
    """
    return target_group_arn.split(":")[-1]


def get_request_count(target_group_arn: str) -> float:
    """
    Lấy tổng số RequestCountPerTarget trong 1 tuần gần nhất.

    Period = 604800s (1 tuần) → CloudWatch trả về đúng 1 datapoint = tổng cộng.

    Args:
        target_group_arn: ARN đầy đủ của ALB target group.

    Returns:
        Tổng request count (float). Trả về 0.0 nếu không có datapoint.
    """
    client = boto3.client("cloudwatch")
    end_time   = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=_WINDOW_MINUTES)

    tg_dim = _extract_tg_dimension(target_group_arn)

    resp = client.get_metric_statistics(
        Namespace="AWS/ApplicationELB",
        MetricName="RequestCountPerTarget",
        Dimensions=[
            {"Name": "TargetGroup", "Value": tg_dim},
        ],
        StartTime=start_time,
        EndTime=end_time,
        Period=_WINDOW_SECONDS,     # 1 datapoint = tổng cả tuần
        Statistics=["Sum"],
    )

    datapoints = resp.get("Datapoints", [])
    if not datapoints:
        logger.debug("No request count data for TG '%s' over 7 days", tg_dim)
        return 0.0

    total = sum(dp["Sum"] for dp in datapoints)
    logger.debug("Request count for TG '%s': %.1f over 7 days", tg_dim, total)
    return total
