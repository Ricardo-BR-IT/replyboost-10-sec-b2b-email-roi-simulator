# test_handler.py
import pytest
from handler import execute_action, handle_webhook, SIMULATIONS


def _clear_simulations():
    SIMULATIONS.clear()


def test_calculate_reply_rate_default_payload():
    payload = {
        "subject_length": 45,
        "personalization_tokens": 3,
        "send_time": "09:00",
        "industry": "SaaS",
        "target_company_size": "50-200",
        "previous_open_rate": 0.22,
        "email_length_words": 120,
    }
    tenant_ctx = {"tenant_id": "t1", "access_token": "token123"}
    result = execute_action("calculate_reply_rate", payload, tenant_ctx)

    assert result["reply_rate"] == 0.145
    assert result["estimated_weekly_revenue"] == 145.4
    br = result["breakdown"]
    assert br["base_rate"] == 0.145
    assert br["subject_length_factor"] == 45
    assert br["personalization_factor"] == 3
    assert br["send_time_factor"] == 9
    assert br["industry_factor"] == "saas"
    assert br["company_size_factor"] == "50-200"
    assert "sync" in result
    assert result["sync"]["headers"]["Authorization"] == "Bearer token123"


def test_secondary_actions_edge_cases():
    _clear_simulations()
    # Edge case for calculate_reply_rate
    payload_low = {
        "subject_length": 10,
        "personalization_tokens": 0,
        "send_time": "23:00",
        "industry": "Unknown",
        "target_company_size": "Unknown",
        "previous_open_rate": 0.0,
        "email_length_words": 50,
    }
    tenant_ctx = {"tenant_id": "t2"}
    res_low = execute_action("calculate_reply_rate", payload_low, tenant_ctx)
    assert res_low["reply_rate"] == 0.0
    assert res_low["estimated_weekly_revenue"] == 0.0
    assert "sync" not in res_low

    # Save simulation
    payload_sim = {
        "subject_length": 30,
        "personalization_tokens": 1,
        "send_time": "10:00",
        "industry": "Finance",
        "target_company_size": "200-500",
        "previous_open_rate": 0.15,
        "email_length_words": 80,
    }
    res_save = execute_action("save_simulation", payload_sim, tenant_ctx)
    assert res_save["status"] == "saved"
    assert res_save["tenant_id"] == "t2"
    assert res_save["count"] == 1
    assert SIMULATIONS["t2"][0] == payload_sim

    # Fetch weekly trends
    res_trends = execute_action("fetch_weekly_trends", payload_sim, tenant_ctx)
    assert res_trends["average_reply_rate"] == 0.12
    assert "last_updated" in res_trends
    assert isinstance(res_trends["last_updated"], str)


def test_handle_webhook_invoice_payment_failed():
    _clear_simulations()
    tenant_ctx = {"tenant_id": "t3", "access_token": "tokenXYZ"}
    event_type = "invoice.payment_failed"
    payload = {}  # payload ignored for this event
    resp = handle_webhook(event_type, payload, tenant_ctx)

    assert resp["handled"] is True
    assert resp["event_type"] == event_type
    assert "reply_rate" in resp
    assert "estimated_weekly_revenue" in resp
    assert "sync" in resp
    assert resp["sync"]["headers"]["Authorization"] == "Bearer tokenXYZ"


def test_invalid_payload_and_unknown_action():
    _clear_simulations()
    tenant_ctx = {"tenant_id": "t4"}
    # Missing key
    bad_payload = {
        "subject_length": 40,
        "personalization_tokens": 2,
        "send_time": "11:00",
        "industry": "Retail",
        # "target_company_size" missing
        "previous_open_rate": 0.18,
        "email_length_words": 90,
    }
    with pytest.raises(ValueError, match="Missing key: target_company_size"):
        execute_action("calculate_reply_rate", bad_payload, tenant_ctx)

    # Wrong type
    bad_payload_type = bad_payload.copy()
    bad_payload_type["subject_length"] = "forty"
    with pytest.raises(ValueError, match="Invalid type for subject_length"):
        execute_action("calculate_reply_rate", bad_payload_type, tenant_ctx)

    # Unknown action
    res_unknown = execute_action("unknown_action", {}, tenant_ctx)
    assert res_unknown == {"status": "unknown_action"}

    # Webhook with unsupported event
    resp = handle_webhook("unknown.event", {}, tenant_ctx)
    assert resp["handled"] is False
    assert resp["event_type"] == "unknown.event"
    assert "error" not in resp