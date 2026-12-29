"""Unit tests for settings, context propagation and sensitive-data masking."""

from __future__ import annotations

from gogo_travel.core.context import bind_context, get_request_id, get_session_id, get_user_id, snapshot
from gogo_travel.core.masking import mask_text, mask_value
from gogo_travel.core.settings import Settings


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.app_name == "yichun-agent"
    assert settings.port == 8605
    assert settings.direct_dispatch_enabled is False
    assert settings.agent_max_iterations == 6


def test_settings_env_override(monkeypatch) -> None:
    monkeypatch.setenv("GOGO_PORT", "9001")
    monkeypatch.setenv("GOGO_DIRECT_DISPATCH_ENABLED", "true")
    settings = Settings(_env_file=None)
    assert settings.port == 9001
    assert settings.direct_dispatch_enabled is True


def test_context_binding_restores_state() -> None:
    with bind_context(request_id="req-1", session_id="s-1", user_id="u-1"):
        assert get_request_id() == "req-1"
        assert get_session_id() == "s-1"
        assert get_user_id() == "u-1"
        snap = snapshot()
        assert snap.session_id == "s-1"
    assert get_request_id() == ""
    assert get_session_id() == ""
    assert get_user_id() == ""


def test_mask_phone_and_id_card() -> None:
    text = "联系 13800000001，身份证 110101199001011234"
    masked = mask_text(text)
    assert "13800000001" not in masked
    assert "138****0001" in masked
    assert "110101199001011234" not in masked


def test_mask_email_and_api_key() -> None:
    masked = mask_text("email zhangsan@example.com key sk-abcdef1234567890 password=mysecret")
    assert "zhangsan@example.com" not in masked
    assert "zh***@example.com" in masked
    assert "sk-abcdef1234567890" not in masked
    assert "mysecret" not in masked


def test_mask_value_recursive() -> None:
    payload = {"phone": "13800000001", "nested": {"password": "p@ss"}, "note": "call 13900000002"}
    masked = mask_value(payload)
    assert masked["phone"] == "***"
    assert masked["nested"]["password"] == "***"
    assert "13900000002" not in masked["note"]
