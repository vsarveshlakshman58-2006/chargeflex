"""Priority queue, policy D: emergency first, then urgency + aging.

This is the same rule the ESP32 allocator will use. Each entry carries the
parts of its score so the app can show *why* someone is where they are.

  Emergency (approved ambulance on duty)  -> always above everyone, sooner ETA first
  Standard score = urgency + low_battery + aging
    urgency      kW needed to reach the target by the leave-by time (max 60)
    low_battery  extra points below 30 % charge (max 30)
    aging        AGING_PER_MIN points for every minute already waited, so nobody starves
"""
import time
from typing import Optional

from . import config

EMERGENCY_BASE = 1000.0


def score_booking(b: dict, now: Optional[int] = None) -> dict:
    now = now or int(time.time())
    waited_min = max(0, (now - b["created_at"]) / 60)
    if b["cls"] == "E":
        eta = max(0, b["eta"]) if b["eta"] is not None else 0
        return {"score": EMERGENCY_BASE - min(eta, 240), "emergency": True,
                "parts": {"emergency": EMERGENCY_BASE, "eta_min": eta}}
    leave_by = b["deadline"] or b["expires_at"]
    hours_left = max((leave_by - now) / 3600, 0.25)
    urgency = min(60.0, b["energy_kwh"] / hours_left)
    soc = max(0.0, min(100.0, float(b["soc"])))
    low_batt = max(0.0, 30 - soc)
    aging = config.AGING_PER_MIN * waited_min
    return {"score": round(urgency + low_batt + aging, 1), "emergency": False,
            "parts": {"urgency": round(urgency, 1), "low_battery": round(low_batt, 1), "aging": round(aging, 1)}}


def build_queue(bookings: list[dict], now: Optional[int] = None) -> list[dict]:
    """bookings: rows with status 'issued' at one station. Returns them ranked, position 1 = next."""
    ranked = []
    for b in bookings:
        s = score_booking(b, now)
        ranked.append({**b, **s})
    # Tier 0 = emergency (always ahead of standard regardless of SoC, urgency, or waiting time)
    ranked.sort(key=lambda e: (0 if e["emergency"] else 1, -e["score"], e["created_at"]))
    for i, e in enumerate(ranked, 1):
        e["position"] = i
    return ranked
