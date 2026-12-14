"""Tests for the Streamlit version (streamlit_app.py + services.py). Offline: AI_PROVIDER=demo."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
APP = os.path.join(ROOT, "streamlit_app.py")
RESUME = (b"Ayesha Khan\nayesha.khan@example.com | +92 300 1234567\n"
          b"Frontend developer with 3 years of experience building React and JavaScript apps.\n"
          b"Skills: React, JavaScript, HTML5, CSS3, Git, REST APIs\nBS Computer Science, University of the Punjab\n")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_PROVIDER", "demo")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "pw-123")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for m in ("database", "models", "ai_engine", "skills", "resume_parser", "services", "seed_data"):
        sys.modules.pop(m, None)
    yield tmp_path


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(APP, default_timeout=60)


def _screen(job_title="Frontend Developer", name="cv.txt", data=RESUME):
    import services
    from database import SessionLocal
    from models import Job
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.title == job_title).one()
        return services.screen_and_store(db, job, name, data).id
    finally:
        db.close()


def test_candidate_page_seeds_jobs_and_shows_them(env):
    at = _app().run()
    assert not at.exception, at.exception
    assert any("Demo mode" in w.value for w in at.warning)
    assert {m.label: m.value for m in at.metric} == {"Resumes screened": "0", "Open roles": "3"}
    assert any("Frontend Developer" in o for o in at.selectbox(key="job_pick").options)


def test_screening_service_stores_hybrid_result_and_safe_file(env):
    _app().run()                                              # creates and seeds the database
    cid = _screen(name="../../evil.txt")
    from database import SessionLocal
    from models import Candidate
    c = SessionLocal().get(Candidate, cid)
    assert c.name == "Ayesha Khan" and c.skill_coverage == 86 and c.recommendation in ("Strong Fit", "Possible Fit")
    assert os.listdir(os.path.join(env, "uploads")) == [c.resume_filename] and ".." not in c.resume_filename


@pytest.mark.parametrize("name,data,msg", [("cv.exe", b"x" * 50, "Unsupported"), ("cv.txt", b"", "empty"),
                                           ("cv.txt", b"short", "Couldn't read text"),
                                           ("cv.pdf", b"not a pdf " * 10, "not a valid PDF")])
def test_screening_service_rejects_bad_files(env, name, data, msg):
    _app().run()
    with pytest.raises(ValueError, match=msg):
        _screen(name=name, data=data)


def test_recruiter_login_dashboard_candidates_and_status(env):
    _app().run()
    _screen()
    at = _app().run()
    at.sidebar.radio(key="nav").set_value("Recruiter").run()
    at.text_input(key="login_user").set_value("admin")
    at.text_input(key="login_pwd").set_value("wrong")
    at.button[0].click().run()
    assert any("Invalid" in e.value for e in at.error)
    at.text_input(key="login_pwd").set_value("pw-123")
    at.button[0].click().run()
    assert not at.exception, at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Resumes screened"] == "1" and metrics["Job postings"] == "3"
    sb = at.selectbox(key="cand_job")
    sb.select_index(sb.options.index("Frontend Developer")).run()
    from database import SessionLocal
    from models import Candidate
    assert not at.exception, at.exception
    cid = SessionLocal().query(Candidate).one().id
    at.selectbox(key=f"status_{cid}").set_value("Shortlisted").run()
    assert SessionLocal().get(Candidate, cid).status == "Shortlisted"


def test_recruiter_can_post_a_job(env):
    at = _app().run()
    at.sidebar.radio(key="nav").set_value("Recruiter").run()
    at.text_input(key="login_user").set_value("admin")
    at.text_input(key="login_pwd").set_value("pw-123")
    at.button[0].click().run()
    at.text_input(key="new_job_title").set_value("Data Analyst")
    at.text_area(key="new_job_desc").set_value("SQL dashboards and reporting")
    at.text_input(key="new_job_skills").set_value("SQL, Power BI")
    at.button(key="new_job_save").click().run()
    assert not at.exception, at.exception
    from database import SessionLocal
    from models import Job
    assert SessionLocal().query(Job).filter(Job.title == "Data Analyst").one().required_skills == "SQL, Power BI"


def test_recruiter_panel_disabled_without_password(env, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    at = _app().run()
    at.sidebar.radio(key="nav").set_value("Recruiter").run()
    assert any("disabled" in w.value for w in at.warning)


def test_csv_export_is_injection_safe(env):
    import services

    class C:
        name, email, phone, match_score, ai_score, skill_coverage = "=cmd()", "a@b.c", "+923", 80, 80, 50
        recommendation, status, experience_years, matched_skills, missing_skills, created_at = (
            "Strong Fit", "New", 2.0, "SQL", "", None)
    text = services.candidates_csv([C()])
    assert text.startswith("﻿") and "'=cmd()" in text and "'+923" in text
