"""models/zscore.py — Mô hình dài hạn: Z-score trên baseline.

Dùng khi service có ít nhất HISTORY_MIN_POINTS (mặc định 200) datapoints.

Thuật toán:
  z = (cpu_hiện_tại - μ_lịch_sử) / σ_lịch_sử
  idle nếu z < zscore_threshold (mặc định -2.0)

Ý nghĩa: CPU đang thấp hơn 2 độ lệch chuẩn so với baseline của chính service.
"""

import numpy as np


def classify(
    cpu_series: list[float],
    zscore_threshold: float = -2.0,
) -> dict:
    """
    Phân loại idle cho batch service dài hạn.

    Args:
        cpu_series:        Danh sách % CPU theo thời gian (chronological order).
        zscore_threshold:  Ngưỡng z-score âm để kết luận bất thường.

    Returns:
        {
          "is_idle": bool,
          "cpu_avg": float,   # μ của toàn bộ chuỗi
          "z_score": float,   # z-score của điểm cuối (hiện tại)
        }
    """
    if len(cpu_series) < 2:
        return {"is_idle": False, "cpu_avg": float(cpu_series[0]) if cpu_series else 0.0, "z_score": 0.0}

    arr = np.array(cpu_series, dtype=float)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=0))  # population std — nhất quán với baseline

    # Nếu std ≈ 0 (CPU hoàn toàn phẳng) thì service không bất thường
    if std < 1e-9:
        return {"is_idle": False, "cpu_avg": round(mean, 2), "z_score": 0.0}

    cpu_current = float(arr[-1])
    z = (cpu_current - mean) / std
    is_idle = z < zscore_threshold

    return {
        "is_idle": is_idle,
        "cpu_avg": round(mean, 2),
        "z_score": round(z, 4),
    }
