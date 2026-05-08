"""
threshold_engine.py — Chọn mô hình phù hợp và phân loại batch service.

Logic chọn mô hình:
  len(cpu_series) < HISTORY_MIN_POINTS (200)  →  EWMA + Linear Slope
  len(cpu_series) >= HISTORY_MIN_POINTS       →  Z-score

Lưu ý: "history" ở đây là dữ liệu trong window hiện tại từ CloudWatch,
không phải lịch sử tích luỹ nhiều ngày.
"""

import logging

from config import get_config
from models import ewma_slope, zscore

logger = logging.getLogger(__name__)


def classify_batch_service(service_name: str, cpu_series: list[float]) -> dict:
    """
    Phân loại một batch/worker service là idle hay không.

    Args:
        service_name: Tên service (chỉ dùng cho logging).
        cpu_series:   Chuỗi CPU % chronological từ CloudWatch.

    Returns:
        {
          "is_idle": bool,
          "model":   "ewma_slope" | "zscore",
          "cpu_avg": float,
          "slope":   float,   # chỉ có khi model = ewma_slope
          "z_score": float,   # chỉ có khi model = zscore
        }
    """
    cfg = get_config()
    n_points = len(cpu_series)

    if n_points < cfg["history_min_points"]:
        logger.debug(
            "Service '%s': %d points → using ewma_slope model", service_name, n_points
        )
        result = ewma_slope.classify(
            cpu_series,
            alpha=cfg["ewma_alpha"],
            cpu_threshold=cfg["cpu_avg_threshold"],
            slope_threshold=cfg["slope_threshold"],
        )
        return {
            "is_idle": result["is_idle"],
            "model": "ewma_slope",
            "cpu_avg": result["cpu_avg"],
            "slope": result["slope"],
        }
    else:
        logger.debug(
            "Service '%s': %d points → using zscore model", service_name, n_points
        )
        result = zscore.classify(
            cpu_series,
            zscore_threshold=cfg["zscore_threshold"],
        )
        return {
            "is_idle": result["is_idle"],
            "model": "zscore",
            "cpu_avg": result["cpu_avg"],
            "z_score": result["z_score"],
        }
