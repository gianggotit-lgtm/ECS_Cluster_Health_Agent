"""models/ewma_slope.py — Mô hình ngắn hạn: EWMA + Linear Slope.

Dùng khi service có ít hơn HISTORY_MIN_POINTS datapoints CPU.

Thuật toán:
  1. Làm mịn noise bằng EWMA:  S_t = α·x_t + (1-α)·S_{t-1}
  2. Fit linear regression trên chuỗi EWMA → slope
  3. idle nếu cpu_avg < cpu_threshold VÀ slope < slope_threshold
"""

import numpy as np


def classify(
    cpu_series: list[float],
    alpha: float = 0.3,
    cpu_threshold: float = 15.0,
    slope_threshold: float = -0.05,
) -> dict:
    """
    Phân loại idle cho batch service ngắn hạn.

    Args:
        cpu_series:      Danh sách % CPU theo thời gian (chronological order).
        alpha:           Hệ số làm mịn EWMA (0 < α < 1).
        cpu_threshold:   Ngưỡng CPU trung bình (%).
        slope_threshold: Ngưỡng slope âm để xác nhận xu hướng giảm.

    Returns:
        {
          "is_idle": bool,
          "cpu_avg": float,   # trung bình % CPU gốc
          "slope":   float,   # hệ số góc của đường fit EWMA
        }
    """
    if not cpu_series:
        return {"is_idle": False, "cpu_avg": 0.0, "slope": 0.0}

    # ── Bước 1: EWMA smoothing ────────────────────────────────────────────
    ewma: list[float] = []
    s = cpu_series[0]
    for x in cpu_series:
        s = alpha * x + (1.0 - alpha) * s
        ewma.append(s)

    # ── Bước 2: Linear regression trên chuỗi EWMA ────────────────────────
    t = np.arange(len(ewma), dtype=float)
    slope = float(np.polyfit(t, ewma, 1)[0])

    # ── Bước 3: Kết luận ──────────────────────────────────────────────────
    cpu_avg = float(np.mean(cpu_series))
    is_idle = cpu_avg < cpu_threshold and slope < slope_threshold

    return {
        "is_idle": is_idle,
        "cpu_avg": round(cpu_avg, 2),
        "slope": round(slope, 6),
    }
