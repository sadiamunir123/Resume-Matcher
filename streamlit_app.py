"""ResumeMatch AI - Streamlit version (deploys on Streamlit Community Cloud).

Uses the same engine as the FastAPI app: ai_engine.py (Gemini / Claude / demo + hybrid score),
skills.py, resume_parser.py and the same database tables.

Run locally:   streamlit run streamlit_app.py
Settings:      .streamlit/secrets.toml (Streamlit Cloud: App settings > Secrets) or environment variables.
"""
from __future__ import annotations

import hmac
import os
import time
from html import escape

import streamlit as st

# ---------------------------------------------------------------- settings (before importing the engine)
SETTINGS = ("AI_PROVIDER", "GEMINI_API_KEY", "GEMINI_MODEL", "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "AI_WEIGHT",
            "ADMIN_USERNAME", "ADMIN_PASSWORD", "DATABASE_URL", "DATA_DIR", "MAX_UPLOAD_MB", "APPLY_LIMIT_PER_HOUR")
try:
    for _k in SETTINGS:
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
except Exception:                                   # no secrets file: environment variables / .env only
    pass
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import ai_engine  # noqa: E402
import services  # noqa: E402
from database import DATABASE_URL, SessionLocal, init_db  # noqa: E402
from models import STATUSES, Candidate, Job  # noqa: E402

st.set_page_config(page_title="ResumeMatch AI", page_icon="📄", layout="wide")

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
APPLY_LIMIT_PER_HOUR = int(os.getenv("APPLY_LIMIT_PER_HOUR", "20"))
DEMO = ai_engine.PROVIDER == "demo"
COLORS = {"Strong Fit": "#45e0c4", "Possible Fit": "#f2b84b", "Not a Fit": "#f2685c"}


@st.cache_resource
def _setup(database_url: str) -> bool:
    """Create / upgrade the tables once per server, and add sample jobs to an empty database."""
    init_db()
    db = SessionLocal()
    try:
        if db.query(Job).count() == 0:
            import importlib

            importlib.import_module("seed_data")              # adds the 3 sample jobs
    finally:
        db.close()
    return True


_setup(DATABASE_URL)

st.markdown("""
<style>
.block-container {max-width: 1150px; padding-top: 2rem;}
.rm-chip {display:inline-block; padding:3px 11px; margin:3px 5px 3px 0; border-radius:999px; font-size:0.85rem;
          font-family: ui-monospace, monospace; border:1px solid rgba(255,255,255,0.12);}
.rm-match {background: rgba(69,224,196,0.12); color:#45e0c4; border-color: rgba(69,224,196,0.35);}
.rm-miss {background: rgba(242,104,92,0.10); color:#f2685c; border-color: rgba(242,104,92,0.35);}
.rm-plain {background: rgba(255,255,255,0.04); color:#c9d1e3;}
.rm-score {font-size:3.4rem; font-weight:700; line-height:1;}
.rm-badge {display:inline-block; padding:4px 14px; border-radius:999px; font-weight:600; font-size:0.9rem;}
.rm-card {padding:18px 20px; border-radius:14px; border:1px solid rgba(255,255,255,0.08);
          background: rgba(255,255,255,0.02); margin-bottom: 14px;}
.rm-muted {color:#93a0b8; font-size:0.9rem;}
</style>
""", unsafe_allow_html=True)


def chips(text: str | None, kind: str = "plain", empty: str = "—") -> None:
    items = [s.strip() for s in (text or "").split(",") if s.strip()]
    if not items:
        st.markdown(f"<span class='rm-muted'>{escape(empty)}</span>", unsafe_allow_html=True)
        return
    mark = {"match": "✓ ", "miss": "✕ "}.get(kind, "")
    st.markdown("".join(f"<span class='rm-chip rm-{kind}'>{mark}{escape(s)}</span>" for s in items),
                unsafe_allow_html=True)


def show_result(c: Candidate, job: Job, recruiter: bool = False) -> None:
    """Score, breakdown, skills and profile of one screened resume."""
    color = COLORS.get(c.recommendation, "#93a0b8")
    left, right = st.columns([1, 3])
    with left:
        st.markdown(f"<div class='rm-score' style='color:{color}'>{c.match_score}%</div>"
                    f"<div class='rm-muted'>match</div>", unsafe_allow_html=True)
    with right:
        st.markdown(f"### {escape(c.name or 'Candidate')}")
        st.markdown(f"Applied for **{escape(job.title)}**" +
                    (f" on {c.created_at:%d %b %Y}" if recruiter and c.created_at else ""))
        st.markdown(f"<span class='rm-badge' style='background:{color}22; color:{color}'>{escape(c.recommendation or '')}"
                    f"</span>", unsafe_allow_html=True)
    st.progress(max(0, min(100, c.match_score or 0)) / 100)

    demo = (c.provider or "").startswith("demo")
    st.markdown("##### How this score was calculated")
    a, b, f = st.columns(3)
    a.metric("Keyword score" if demo else "AI fit score",
             f"{c.ai_score if c.ai_score is not None else c.match_score}%")
    b.metric("Required skills found in the resume",
             f"{c.skill_coverage}%" if c.skill_coverage is not None else "—")
    f.metric("Final match", f"{c.match_score}%")
    if c.skill_coverage is not None and not demo:
        st.caption("Final = 70% AI judgement + 30% skill coverage. Skill coverage is checked in code against the "
                   "resume text, so a skill only counts if the resume really mentions it.")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**AI summary**")
        st.write(c.ai_summary or "—")
        st.markdown("**Matched skills**")
        chips(c.matched_skills, "match", "No required skills found.")
        st.markdown("**Missing / gap skills**")
        chips(c.missing_skills, "miss", "No missing required skills.")
    with col2:
        st.markdown("**Extracted profile**")
        st.markdown(f"- **Email:** {escape(c.email or '—')}\n- **Phone:** {escape(c.phone or '—')}\n"
                    f"- **Experience:** {c.experience_years or 0:g} yrs\n- **Education:** {escape(c.education or '—')}")
        st.markdown("**Experience summary**")
        st.write(c.experience_summary or "—")
        st.markdown("**All detected skills**")
        chips(c.skills)
    if recruiter:
        st.caption(f"Screened by {c.provider or '—'}"
                   + (f" in {c.processing_ms / 1000:.1f} s" if c.processing_ms else ""))
        with st.expander("Full resume text"):
            st.text(c.resume_text or "")


def pick(label: str, options: dict, key: str):
    """Selectbox over {id: text}; returns the chosen id. Texts are made unique so they can be the options."""
    seen, texts = {}, {}
    for i, t in options.items():
        t = t if t not in seen else f"{t} (#{i})"
        seen[t] = i
        texts[i] = t
    choice = st.selectbox(label, list(texts.values()), key=key)
    return seen.get(choice)


# ---------------------------------------------------------------- candidate side
def _rate_limited() -> bool:
    now = time.time()
    hits = [t for t in st.session_state.get("applies", []) if t > now - 3600]
    st.session_state["applies"] = hits
    return bool(APPLY_LIMIT_PER_HOUR) and len(hits) >= APPLY_LIMIT_PER_HOUR


def candidate_page() -> None:
    st.markdown("## Match your resume to the job, instantly")
    st.markdown("<span class='rm-muted'>Pick an open role, upload a resume, and get a recruiter-style read: an AI fit "
                "score checked against the real skills in the resume, matched and missing skills, and a clear "
                "recommendation.</span>", unsafe_allow_html=True)
    db = SessionLocal()
    try:
        jobs = db.query(Job).filter(Job.is_active == 1).order_by(Job.created_at.desc()).all()
        screened = db.query(Candidate).count()
        m1, m2 = st.columns(2)
        m1.metric("Resumes screened", screened)
        m2.metric("Open roles", len(jobs))
        if not jobs:
            st.info("No open roles yet. Log in as a recruiter (sidebar) to post one.")
            return
        labels = {j.id: f"{j.title} · {j.location or 'Remote'} · {j.employment_type}" for j in jobs}
        job_id = pick("Open role", labels, "job_pick")
        job = db.get(Job, job_id)
        with st.container(border=True):
            st.markdown(f"**{escape(job.title)}** · {escape(job.department or 'General')} · "
                        f"{job.min_experience}+ yrs experience")
            st.write(job.description)
            st.markdown("**Required skills**")
            chips(job.required_skills)

        file = st.file_uploader(f"Your resume (PDF, DOCX or TXT, max {services.MAX_UPLOAD_BYTES // 2**20} MB)",
                                type=sorted(services.ALLOWED_EXTENSIONS), key="resume_file")
        st.caption("Your resume is stored only so the recruiter for this role can review it.")
        if st.button("Screen my resume with AI →", type="primary", disabled=file is None, key="screen_btn"):
            if _rate_limited():
                st.error("Too many resumes from this session in the last hour. Please try again later.")
            else:
                st.session_state["applies"].append(time.time())
                with st.spinner("The AI is reading your resume and scoring it against this role…"):
                    try:
                        c = services.screen_and_store(db, job, file.name, file.getvalue())
                        st.session_state["last_result"] = c.public_token
                    except (services.UploadError, ValueError) as exc:
                        st.error(str(exc))
                    except ai_engine.ScreeningError:
                        st.error("The AI could not screen this resume right now. Please try again in a minute.")
        token = st.session_state.get("last_result")
        if token:
            c = db.query(Candidate).filter(Candidate.public_token == token).first()
            if c:
                st.divider()
                st.success("Screening complete")
                show_result(c, c.job)
                st.caption("This score is an automated first screen to help recruiters prioritise, not a hiring decision.")
    finally:
        db.close()


# ---------------------------------------------------------------- recruiter side
def login_box() -> None:
    st.markdown("## Recruiter login")
    if not ADMIN_PASSWORD:
        st.warning("The recruiter panel is disabled: set ADMIN_PASSWORD in the app secrets.")
        return
    fails = [t for t in st.session_state.get("login_fails", []) if t > time.time() - 600]
    st.session_state["login_fails"] = fails
    with st.form("login"):
        user = st.text_input("Username", key="login_user")
        pwd = st.text_input("Password", type="password", key="login_pwd")
        ok = st.form_submit_button("Log in →", type="primary")
    if ok:
        if len(fails) >= 5:
            st.error("Too many failed attempts. Try again in 10 minutes.")
        elif hmac.compare_digest(user.encode(), ADMIN_USERNAME.encode()) and \
                hmac.compare_digest(pwd.encode(), ADMIN_PASSWORD.encode()):
            st.session_state["is_admin"] = True
            st.rerun()
        else:
            fails.append(time.time())
            st.error("Invalid username or password.")


def overview_tab(db) -> None:
    from sqlalchemy import func

    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    counts = dict(db.query(Candidate.job_id, func.count(Candidate.id)).group_by(Candidate.job_id).all())
    avg = db.query(func.avg(Candidate.match_score)).scalar() or 0
    c = st.columns(4)
    c[0].metric("Job postings", len(jobs))
    c[1].metric("Resumes screened", db.query(Candidate).count())
    c[2].metric("Avg. match score", f"{float(avg):.1f}%")
    c[3].metric("Strong fits", db.query(Candidate).filter(Candidate.recommendation == "Strong Fit").count())
    st.markdown("#### Job postings")
    st.dataframe([{"Role": j.title, "Department": j.department, "Candidates": counts.get(j.id, 0),
                   "Status": "Open" if j.is_active else "Closed"} for j in jobs], hide_index=True,
                 width="stretch")
    recent = db.query(Candidate).order_by(Candidate.created_at.desc()).limit(8).all()
    st.markdown("#### Recently screened")
    if recent:
        st.dataframe([{"Candidate": r.name or "Unnamed", "Role": r.job.title, "Score": r.match_score,
                       "Recommendation": r.recommendation, "Status": r.status} for r in recent],
                     hide_index=True, width="stretch")
    else:
        st.caption("No resumes screened yet.")


def candidates_tab(db) -> None:
    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    if not jobs:
        st.info("Post a job first (Jobs tab).")
        return
    labels = {j.id: j.title + ("" if j.is_active else " (closed)") for j in jobs}
    job = db.get(Job, pick("Job", labels, "cand_job"))
    f1, f2, f3 = st.columns([3, 2, 2])
    q = f1.text_input("Search name, email or skill", key="cand_q")
    status = f2.selectbox("Status", ["All", *STATUSES], key="cand_status")
    min_score = f3.select_slider("Minimum score", options=[0, 50, 70, 80], key="cand_min")
    query = db.query(Candidate).filter(Candidate.job_id == job.id)
    if status != "All":
        query = query.filter(Candidate.status == status)
    if min_score:
        query = query.filter(Candidate.match_score >= min_score)
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        query = query.filter(Candidate.name.ilike(like) | Candidate.email.ilike(like) | Candidate.skills.ilike(like))
    cands = query.order_by(Candidate.match_score.desc()).all()
    top = st.columns([4, 1])
    top[0].markdown(f"**{len(cands)} candidate(s)**, ranked by score")
    top[1].download_button("⬇ Export CSV", services.candidates_csv(cands), file_name=f"job_{job.id}_candidates.csv",
                           mime="text/csv", disabled=not cands, key="csv_btn")
    if not cands:
        st.caption("No candidates match." if (q or status != "All" or min_score) else "No candidates yet.")
        return
    st.dataframe([{"Candidate": c.name or "Unnamed", "Email": c.email, "Score": c.match_score,
                   "Skills found %": c.skill_coverage, "Recommendation": c.recommendation,
                   "Experience (yrs)": c.experience_years, "Status": c.status,
                   "Applied": f"{c.created_at:%d %b %Y}" if c.created_at else ""} for c in cands],
                 hide_index=True, width="stretch")
    names = {c.id: f"{c.match_score}% · {c.name or 'Unnamed'} ({c.status})" for c in cands}
    cid = pick("Open candidate", names, "cand_pick")
    c = db.get(Candidate, cid)
    with st.container(border=True):
        a, b, d = st.columns([2, 2, 1])
        new_status = a.selectbox("Status", STATUSES, index=STATUSES.index(c.status) if c.status in STATUSES else 0,
                                 key=f"status_{c.id}")
        if new_status != c.status:
            c.status = new_status
            db.commit()
            st.toast(f"Status set to {new_status}")
        path = services.resume_path(c)
        if path:
            with open(path, "rb") as fh:
                b.download_button("⬇ Original resume", fh.read(),
                                  file_name=f"{(c.name or 'candidate').replace(' ', '_')}_resume.{services.extension(path)}",
                                  key=f"dl_{c.id}")
        else:
            b.caption("Original file not available (storage resets on free hosting).")
        if d.button("Delete", key=f"del_{c.id}"):
            st.session_state["confirm_delete"] = c.id
        if st.session_state.get("confirm_delete") == c.id:
            st.warning("Delete this candidate permanently?")
            if st.button("Yes, delete", type="primary", key=f"del_yes_{c.id}"):
                services.delete_candidate(db, c)
                st.session_state.pop("confirm_delete", None)
                st.rerun()
        show_result(c, job, recruiter=True)


def job_form(job: Job | None, key: str):
    with st.form(key):
        title = st.text_input("Job title", value=job.title if job else "", key=f"{key}_title")
        c1, c2, c3 = st.columns(3)
        department = c1.text_input("Department", value=job.department if job else "")
        location = c2.text_input("Location", value=job.location if job else "")
        types = ["Full-time", "Part-time", "Contract", "Internship"]
        etype = c3.selectbox("Type", types, index=types.index(job.employment_type) if job and job.employment_type in types else 0)
        min_exp = st.number_input("Minimum experience (years)", 0, 50, value=int(job.min_experience or 0) if job else 0)
        description = st.text_area("Description", value=job.description if job else "", height=140,
                                   key=f"{key}_desc")
        skills = st.text_input("Required skills (comma separated)", value=job.required_skills if job else "",
                               placeholder="React, JavaScript, SQL", key=f"{key}_skills")
        active = st.checkbox("Open for applications", value=bool(job.is_active) if job else True)
        submitted = st.form_submit_button("Save job", type="primary", key=f"{key}_save")
    if not submitted:
        return None
    if not title.strip() or not description.strip():
        st.error("Title and description are required.")
        return None
    return dict(title=title.strip()[:200], department=department.strip()[:120], location=location.strip()[:120],
                employment_type=etype, min_experience=int(min_exp), description=description.strip()[:20000],
                required_skills=skills.strip()[:2000], is_active=1 if active else 0)


def jobs_tab(db) -> None:
    mode = st.radio("Action", ["Post a new job", "Edit a job"], horizontal=True, key="job_mode")
    if mode == "Post a new job":
        data = job_form(None, "new_job")
        if data:
            db.add(Job(**data))
            db.commit()
            st.success(f"Job '{data['title']}' posted.")
        return
    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    if not jobs:
        st.info("No jobs yet.")
        return
    labels = {j.id: j.title + ("" if j.is_active else " (closed)") for j in jobs}
    job = db.get(Job, pick("Job", labels, "edit_job"))
    data = job_form(job, f"edit_{job.id}")
    if data:
        for k, v in data.items():
            setattr(job, k, v)
        db.commit()
        st.success("Job saved.")
    with st.expander("Danger zone"):
        if st.checkbox("I understand this deletes the job and all its candidates", key=f"ok_{job.id}") and \
                st.button("Delete job", key=f"deljob_{job.id}"):
            services.delete_job(db, job)
            st.rerun()


def recruiter_page() -> None:
    if not st.session_state.get("is_admin"):
        login_box()
        return
    head = st.columns([5, 1])
    head[0].markdown("## Recruiter dashboard")
    if head[1].button("Log out", key="logout"):
        st.session_state.pop("is_admin", None)
        st.rerun()
    db = SessionLocal()
    try:
        t1, t2, t3 = st.tabs(["Overview", "Candidates", "Jobs"])
        with t1:
            overview_tab(db)
        with t2:
            candidates_tab(db)
        with t3:
            jobs_tab(db)
    finally:
        db.close()


# ---------------------------------------------------------------- layout
with st.sidebar:
    st.markdown("### 📄 ResumeMatch AI")
    page = st.radio("Go to", ["Apply for a job", "Recruiter"], key="nav", label_visibility="collapsed")
    st.divider()
    st.caption("AI engine: " + ("offline demo (keyword matching)" if DEMO else ai_engine.PROVIDER.capitalize()))
    st.caption("FastAPI / Streamlit · SQLAlchemy · Gemini / Claude · hybrid AI + rule-based scoring")

if DEMO:
    st.warning("Demo mode: scores come from offline keyword matching, not from an AI model. "
               "Please use a sample or anonymised resume.", icon="⚠️")

if page == "Apply for a job":
    candidate_page()
else:
    recruiter_page()
