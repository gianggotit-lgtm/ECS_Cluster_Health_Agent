"""
tools/ecs_tool.py — Tool 1: Tương tác với Amazon ECS API.

Cung cấp hai hàm chính:
  list_all_services(cluster)           → list[str]  (service ARNs)
  describe_services(cluster, arns)     → list[dict] (service objects)
"""

import logging
import boto3

logger = logging.getLogger(__name__)


def list_all_services(cluster: str) -> list[str]:
    """
    Lấy toàn bộ service ARN trong cluster, xử lý pagination tự động.

    Args:
        cluster: Tên hoặc ARN của ECS cluster.

    Returns:
        Danh sách service ARN (có thể rỗng nếu cluster trống).
    """
    client = boto3.client("ecs")
    arns: list[str] = []
    paginator = client.get_paginator("list_services")

    for page in paginator.paginate(cluster=cluster):
        arns.extend(page.get("serviceArns", []))

    logger.info("Found %d services in cluster '%s'", len(arns), cluster)
    return arns


def describe_services(cluster: str, service_arns: list[str]) -> list[dict]:
    """
    Describe danh sách services theo batch (tối đa 10 ARN / request — giới hạn AWS).

    Args:
        cluster:      Tên hoặc ARN của ECS cluster.
        service_arns: Danh sách service ARN cần describe.

    Returns:
        Danh sách dict service object từ AWS (field serviceName, loadBalancers, …).
    """
    if not service_arns:
        return []

    client = boto3.client("ecs")
    results: list[dict] = []

    for i in range(0, len(service_arns), 10):
        batch = service_arns[i : i + 10]
        resp = client.describe_services(cluster=cluster, services=batch)
        results.extend(resp.get("services", []))

    return results
