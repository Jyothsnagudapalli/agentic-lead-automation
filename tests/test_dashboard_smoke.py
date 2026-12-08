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


def test_lead_simulator_preserves_submission_id_and_idempotency(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import db as db_mod
    from app.database.tables import Base, FollowUpTable, LeadTable

    db_file = tmp_path / "sim_idem.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine, future=True)

    def _test_init_db(target_engine=None):
        Base.metadata.create_all(bind=target_engine or test_engine)

    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(db_mod, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(db_mod, "init_db", _test_init_db)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    at = AppTest.from_file(str(APP_PATH), default_timeout=20)
    at.run()
    assert not at.exception

    # Navigate to Lead Simulator
    at.sidebar.radio[0].set_value("Lead Simulator")
    at.run()
    assert not at.exception

    # Load Hot Lead preset
    at.selectbox[0].set_value("Hot Lead (Website)")
    at.run()
    assert not at.exception

    initial_event_id = at.session_state["sim_event_id"]
    assert initial_event_id.startswith("sim-")

    # 1. First submission processes normally
    submit_btn = next(b for b in at.button if b.label == "Run Lead Workflow")
    submit_btn.click()
    at.run()
    assert not at.exception
    assert at.session_state["sim_event_id"] == initial_event_id
    first_res = at.session_state["last_sim_result"]
    assert first_res["idempotent_replay"] is False

    with TestSessionLocal() as s:
        assert s.query(LeadTable).count() == 1
        assert s.query(FollowUpTable).count() == 1

    # 2. Second submission without changing ID sends exact same ID -> idempotent replay
    submit_btn = next(b for b in at.button if b.label == "Run Lead Workflow")
    submit_btn.click()
    at.run()
    assert not at.exception
    assert at.session_state["sim_event_id"] == initial_event_id
    second_res = at.session_state["last_sim_result"]
    assert second_res["idempotent_replay"] is True
    assert second_res["routing_action"] == "IDEMPOTENT_REPLAY_SKIPPED"
    assert second_res["lead"]["lead_id"] == first_res["lead"]["lead_id"]

    with TestSessionLocal() as s:
        assert s.query(LeadTable).count() == 1
        assert s.query(FollowUpTable).count() == 1

    # 3. Clicking "Generate New Submission ID" creates a new ID and processes as a new event
    regen_btn = next(b for b in at.button if b.label == "Generate New Submission ID")
    regen_btn.click()
    at.run()
    assert not at.exception
    new_event_id = at.session_state["sim_event_id"]
    assert new_event_id != initial_event_id

    submit_btn = next(b for b in at.button if b.label == "Run Lead Workflow")
    submit_btn.click()
    at.run()
    assert not at.exception
    third_res = at.session_state["last_sim_result"]
    assert third_res["idempotent_replay"] is False
    assert third_res["routing_action"] != "IDEMPOTENT_REPLAY_SKIPPED"

    test_engine.dispose()
