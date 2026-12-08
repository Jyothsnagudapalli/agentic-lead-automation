"""Streamlit dashboard smoke test using streamlit.testing.v1.AppTest."""

from pathlib import Path

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parent.parent / "dashboard" / "streamlit_app.py"


def test_streamlit_dashboard_loads_and_gemini_fallback_button(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    at = AppTest.from_file(str(APP_PATH), default_timeout=20)
    at.run()
    assert not at.exception

    # Navigate to Settings page via sidebar radio
    nav_radio = at.sidebar.radio[0]
    nav_radio.set_value("Settings")
    at.run()
    assert not at.exception

    # Click "Test Gemini Connection" button and verify fallback diagnostic renders without error
    test_btn = next(b for b in at.button if b.label == "Test Gemini Connection")
    test_btn.click()
    at.run()
    assert not at.exception
    assert any("deterministic_fallback" in w.value for w in at.warning)
    assert len(at.json) >= 1
