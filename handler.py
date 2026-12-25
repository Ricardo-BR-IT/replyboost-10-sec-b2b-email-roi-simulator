# handler.py
import json
import math
import hashlib
import hmac
import re
import datetime
import decimal
import statistics
import urllib.parse
from typing import Dict, Any, Optional
from decimal import Decimal, ROUND_HALF_EVEN

# In‑memory simulation store (tenant_id -> list of simulations)
SIMULATIONS: Dict[str, list] = {}

# --------------------------------------------------------------------------- #
# Helper utilities
# --------------------------------------------------------------------------- #

def _validate_payload(payload: Dict[str, Any]) -> None:
    """Ensure payload contains required keys with correct types."""
    required = {
        "subject_length": int,
        "personalization_tokens": int,
        "send_time": str,
        "industry": str,
        "target_company_size": str,
        "previous_open_rate": (int, float),
        "email_length_words": int,
    }
    for key, typ in required.items():
        if key not in payload:
            raise ValueError(f"Missing key: {key}")
        if not isinstance(payload[key], typ):
            raise ValueError(f"Invalid type for {key}: expected {typ}")

def _mod11_checksum(number: str) -> int:
    """Calculate Mod‑11 checksum for CPF/CNPJ."""
    weights = list(range(2, 10)) + list(range(2, 10))
    total = sum(int(d) * w for d, w in zip(reversed(number), weights))
    return (11 - (total % 11)) % 11

def _crc16_ccitt(data: bytes) -> int:
    """CRC‑16‑CCITT (0x1021) calculation."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc

def _hmac_verify(message: bytes, key: bytes, signature: str) -> bool:
    """Verify HMAC‑SHA256 signature."""
    expected = hmac.new(key, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

def _prepare_sync_payload(tenant_ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return payload for authenticated chrome_extension sync if token exists."""
    token = tenant_ctx.get("access_token")
    if not token:
        return None
    return {
        "url": "https://chrome.google.com/webstore/api/extension",
        "headers": {"Authorization": f"Bearer {token}"},
        "method": "POST",
    }

# --------------------------------------------------------------------------- #
# Action implementations
# --------------------------------------------------------------------------- #

def _calculate_reply_rate(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Heuristic calculation of reply rate and ROI using Decimal for precision."""
    prev_open = Decimal(str(payload["previous_open_rate"]))
    base_rate = prev_open * Decimal("0.5")

    sl = payload["subject_length"]
    if sl < 30:
        base_rate *= Decimal("0.9")
    elif sl > 60:
        base_rate *= Decimal("0.85")

    base_rate *= Decimal("1") + Decimal("0.02") * Decimal(str(payload["personalization_tokens"]))

    send_hour = int(payload["send_time"].split(":")[0])
    if 8 <= send_hour <= 10:
        base_rate *= Decimal("1.05")

    industry = payload["industry"].lower()
    industry_multipliers = {"saas": Decimal("1.1"), "finance": Decimal("1.0"), "retail": Decimal("0.95")}
    base_rate *= industry_multipliers.get(industry, Decimal("1.0"))

    size = payload["target_company_size"]
    size_multipliers = {"50-200": Decimal("1.08"), "200-500": Decimal("1.05")}
    base_rate *= size_multipliers.get(size, Decimal("1.0"))

    base_rate = max(Decimal("0"), min(Decimal("1"), base_rate))

    reply_rate = float(base_rate.quantize(Decimal("0.001"), rounding=ROUND_HALF_EVEN))
    estimated_revenue = float((base_rate * Decimal("200") * Decimal("5")).quantize(Decimal("0.1"), rounding=ROUND_HALF_EVEN))

    return {
        "reply_rate": reply_rate,
        "estimated_weekly_revenue": estimated_revenue,
        "breakdown": {
            "base_rate": float(base_rate.quantize(Decimal("0.001"), rounding=ROUND_HALF_EVEN)),
            "subject_length_factor": sl,
            "personalization_factor": payload["personalization_tokens"],
            "send_time_factor": send_hour,
            "industry_factor": industry,
            "company_size_factor": size,
        },
    }

def _save_simulation(payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Persist simulation data in memory."""
    tenant_id = tenant_ctx.get("tenant_id", "anonymous")
    SIMULATIONS.setdefault(tenant_id, []).append(payload)
    return {"status": "saved", "tenant_id": tenant_id, "count": len(SIMULATIONS[tenant_id])}

def _fetch_weekly_trends(tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Return static trend data (could be replaced with real analytics)."""
    today = datetime.date.today()
    return {
        "average_reply_rate": 0.12,
        "average_open_rate": 0.25,
        "industry_breakdown": {"saas": 0.14, "finance": 0.10, "retail": 0.09},
        "last_updated": today.isoformat(),
    }

# --------------------------------------------------------------------------- #
# Main dispatcher
# --------------------------------------------------------------------------- #

def execute_action(action: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Execute supported actions with validation and domain logic."""
    if action not in {"calculate_reply_rate", "save_simulation", "fetch_weekly_trends"}:
        return {"status": "unknown_action"}
    _validate_payload(payload)
    if action == "calculate_reply_rate":
        result = _calculate_reply_rate(payload)
    elif action == "save_simulation":
        result = _save_simulation(payload, tenant_ctx)
    else:  # fetch_weekly_trends
        result = _fetch_weekly_trends(tenant_ctx)
    sync = _prepare_sync_payload(tenant_ctx)
    if sync:
        result["sync"] = sync
    return result

# --------------------------------------------------------------------------- #
# Webhook handler
# --------------------------------------------------------------------------- #

def handle_webhook(event_type: str, payload: Dict[str, Any], tenant_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Process chrome_extension webhook events and trigger actions."""
    handled = False
    response = {"handled": False, "event_type": event_type}
    try:
        if event_type in {"invoice.payment_failed", "PAYMENT_OVERDUE"}:
            sim_payload = {
                "subject_length": 50,
                "personalization_tokens": 2,
                "send_time": "09:00",
                "industry": "Finance",
                "target_company_size": "200-500",
                "previous_open_rate": 0.20,
                "email_length_words": 100,
            }
            response.update(execute_action("calculate_reply_rate", sim_payload, tenant_ctx))
            handled = True
        elif event_type in {"orders/paid", "order.created"}:
            response.update(execute_action("save_simulation", payload, tenant_ctx))
            handled = True
        elif event_type == "orders/weekly_trends":
            response.update(execute_action("fetch_weekly_trends", payload, tenant_ctx))
            handled = True
    except Exception as e:
        response["error"] = str(e)
    response["handled"] = handled
    return response