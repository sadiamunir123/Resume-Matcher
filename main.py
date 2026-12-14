import csv
import hmac
import io
import logging
import os
import re
import secrets
import time
import uuid
from collections import defaultdict, deque

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.templating import Jinja2Templates  # noqa: E402
from sqlalchemy import func  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from starlette.middleware.sessions import SessionMiddleware  # noqa: E402

import ai_engine  # noqa: E402
import resume_parser  # noqa: E402
from database import DATA_DIR, get_db, init_db  # noqa: E402
from models import STATUSES, Candidate, Job  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("resumematch")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "8")) * 1024 * 1024
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(32)
if not os.getenv("SESSION_SECRET"):
    log.warning("SESSION_SECRET is not set: using a random one (logins reset when the app restarts).")
if not ADMIN_PASSWORD:
    log.warning("ADMIN_PASSWORD is not set: the recruiter panel is disabled until you set it.")
DEMO_MODE = ai_engine.PROVIDER == "demo"

init_db()

app = FastAPI(title="ResumeMatch AI", docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax",
                   https_only=os.getenv("HTTPS_ONLY", "0") == "1", max_age=60 * 60 * 8)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = request.session["csrf"] = secrets.token_urlsafe(24)
    return token


templates.env.globals.update(csrf_token=csrf_token, demo_mode=DEMO_MODE, statuses=STATUSES)
templates.env.filters["csv_items"] = lambda text: [s.strip() for s in (text or "").split(",") if s.strip()]


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def check_csrf(request: Request, token: str) -> None:
    expected = request.session.get("csrf")
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(400, "Form expired. Go back, reload the page and try again.")


def require_admin(request: Request):
    if not request.session.get("is_admin"):
        raise HTTPException(status_code=303, headers={"Location": "/admin/login"})
    return True


async def admin_form(request: Request, _=Depends(require_admin)):
    """Admin POST: logged in + valid CSRF token."""
    form = await request.form()
    check_csrf(request, str(form.get("csrf_token", "")))
    return True


def page(request: Request, name: str, status_code: int = 200, **context):
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def get_or_404(db: Session, model, obj_id: int):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, "Not found")
    return obj


# ---------------------------------------------------------------- public site
@app.get("/healthz")
def healthz():
    return JSONResponse({"status": "ok", "provider": ai_engine.PROVIDER})


@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    jobs = db.query(Job).filter(Job.is_active == 1).order_by(Job.created_at.desc()).all()
    avg_ms = db.query(func.avg(Candidate.processing_ms)).scalar()       # measured, not a marketing number
    return page(request, "index.html", jobs=jobs, total_screened=db.query(Candidate).count(),
                avg_seconds=round(avg_ms / 1000, 1) if avg_ms else None)


def _active_job(db: Session, job_id: int) -> Job:
    job = get_or_404(db, Job, job_id)
    if not job.is_active:
        raise HTTPException(404, "This job is closed.")
    return job


@app.get("/jobs/{job_id}/apply", response_class=HTMLResponse)
def apply_page(request: Request, job_id: int, db: Session = Depends(get_db)):
    return page(request, "upload.html", job=_active_job(db, job_id), error=None)


def _extension(filename: str) -> str:
    name = os.path.basename((filename or "").replace("\\", "/"))
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


APPLY_LIMIT_PER_HOUR = int(os.getenv("APPLY_LIMIT_PER_HOUR", "20"))   # protects your AI quota on a public demo
_applies: dict[str, deque] = defaultdict(deque)


def _rate_limited(ip: str) -> bool:
    q = _applies[ip]
    while q and q[0] < time.time() - 3600:
        q.popleft()
    if APPLY_LIMIT_PER_HOUR and len(q) >= APPLY_LIMIT_PER_HOUR:
        return True
    q.append(time.time())
    return False


@app.post("/jobs/{job_id}/apply", response_class=HTMLResponse)
async def apply_submit(request: Request, job_id: int, resume: UploadFile = File(...), db: Session = Depends(get_db)):
    job = _active_job(db, job_id)

    def fail(message: str, code: int = 400):
        return page(request, "upload.html", job=job, error=message, status_code=code)

    if _rate_limited(request.client.host if request.client else "?"):
        return fail("Too many resumes from your network in the last hour. Please try again later.", 429)

    ext = _extension(resume.filename)
    if ext not in ALLOWED_EXTENSIONS:
        return fail("Unsupported file type. Please upload a PDF, DOCX or TXT resume.")
    file_bytes = await resume.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        return fail(f"File is too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).", 413)
    if not file_bytes:
        return fail("The file is empty.")
    try:
        resume_text = await run_in_threadpool(resume_parser.extract_text, f"resume.{ext}", file_bytes)
    except ValueError as exc:
        return fail(str(exc))
    if not resume_text or len(resume_text.strip()) < 30:
        return fail("Couldn't read text from that file (a scanned image?). Try a text-based PDF or DOCX export.")

    try:
        result = await run_in_threadpool(ai_engine.screen_resume, resume_text, job.title, job.description,
                                         job.required_skills, job.min_experience or 0)
    except ai_engine.ScreeningError as exc:
        log.warning("Screening failed for job %s: %s", job.id, exc)
        return fail("The AI could not screen this resume right now. Please try again in a minute.", 502)

    stored_name = f"{uuid.uuid4().hex}.{ext}"            # never use the uploaded file name on disk
    with open(os.path.join(UPLOAD_DIR, stored_name), "wb") as f:
        f.write(file_bytes)

    candidate = Candidate(
        job_id=job.id, name=result["name"], email=result["email"], phone=result["phone"],
        resume_filename=stored_name, resume_text=resume_text,
        skills=", ".join(result["skills"]), experience_years=result["experience_years"],
        education=result["education"], experience_summary=result["experience_summary"],
        match_score=result["match_score"], ai_score=result["ai_score"], skill_coverage=result["skill_coverage"],
        matched_skills=", ".join(result["matched_skills"]), missing_skills=", ".join(result["missing_skills"]),
        ai_summary=result["ai_summary"], recommendation=result["recommendation"], provider=result["provider"],
        processing_ms=result["processing_ms"],
    )
    db.add(candidate)
    db.commit()
    log.info("Screened candidate %s for job %s: %s%% (%s, %d ms)", candidate.id, job.id, candidate.match_score,
             candidate.provider, candidate.processing_ms)
    return RedirectResponse(url=f"/result/{candidate.public_token}", status_code=303)


@app.get("/result/{token}", response_class=HTMLResponse)
def result_page(request: Request, token: str, db: Session = Depends(get_db)):
    candidate = db.query(Candidate).filter(Candidate.public_token == token).first()
    if not candidate:
        raise HTTPException(404, "Result not found")
    return page(request, "result.html", c=candidate, job=candidate.job)


# ------------------------------------------------------------------- admin
_attempts: dict[str, deque] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW_S = 5, 600


def _too_many(ip: str) -> bool:
    q = _attempts[ip]
    while q and q[0] < time.time() - WINDOW_S:
        q.popleft()
    return len(q) >= MAX_ATTEMPTS


@app.get("/admin/login", response_class=HTMLResponse)
def admin_login_page(request: Request):
    if request.session.get("is_admin"):
        return RedirectResponse("/admin/dashboard")
    return page(request, "admin/login.html", error=None if ADMIN_PASSWORD else
                "The recruiter panel is disabled: set ADMIN_PASSWORD in the environment.")


@app.post("/admin/login", response_class=HTMLResponse)
def admin_login_submit(request: Request, username: str = Form(...), password: str = Form(...),
                       csrf_token: str = Form("")):
    check_csrf(request, csrf_token)
    ip = request.client.host if request.client else "?"
    if _too_many(ip):
        return page(request, "admin/login.html", status_code=429,
                    error="Too many failed attempts. Try again in 10 minutes.")
    ok = bool(ADMIN_PASSWORD) and hmac.compare_digest(username.encode(), ADMIN_USERNAME.encode()) \
        and hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode())
    if ok:
        _attempts.pop(ip, None)
        request.session.clear()
        request.session["is_admin"] = True
        return RedirectResponse("/admin/dashboard", status_code=303)
    _attempts[ip].append(time.time())
    return page(request, "admin/login.html", status_code=401, error="Invalid username or password.")


@app.post("/admin/logout")
def admin_logout(request: Request, csrf_token: str = Form("")):
    check_csrf(request, csrf_token)
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/admin/dashboard", response_class=HTMLResponse)
def admin_dashboard(request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    counts = dict(db.query(Candidate.job_id, func.count(Candidate.id)).group_by(Candidate.job_id).all())
    avg_score = db.query(func.avg(Candidate.match_score)).scalar() or 0
    return page(request, "admin/dashboard.html",
                jobs=db.query(Job).order_by(Job.created_at.desc()).all(), counts=counts,
                total_candidates=db.query(Candidate).count(), avg_score=round(float(avg_score), 1),
                strong_fits=db.query(Candidate).filter(Candidate.recommendation == "Strong Fit").count(),
                recent=db.query(Candidate).order_by(Candidate.created_at.desc()).limit(8).all())


@app.get("/admin/jobs/new", response_class=HTMLResponse)
def admin_job_new(request: Request, _=Depends(require_admin)):
    return page(request, "admin/job_form.html", job=None)


def _job_fields(title, department, location, employment_type, min_experience, description, required_skills):
    title, description = title.strip(), description.strip()
    if not title or not description:
        raise HTTPException(400, "Title and description are required.")
    return dict(title=title[:200], department=department.strip()[:120], location=location.strip()[:120],
                employment_type=employment_type.strip()[:60] or "Full-time",
                min_experience=max(0, min(50, min_experience)), description=description[:20000],
                required_skills=required_skills.strip()[:2000])


@app.post("/admin/jobs/new")
def admin_job_create(title: str = Form(...), department: str = Form(""), location: str = Form(""),
                     employment_type: str = Form("Full-time"), min_experience: int = Form(0),
                     description: str = Form(...), required_skills: str = Form(""),
                     db: Session = Depends(get_db), _=Depends(admin_form)):
    db.add(Job(**_job_fields(title, department, location, employment_type, min_experience, description,
                             required_skills)))
    db.commit()
    return RedirectResponse("/admin/dashboard", status_code=303)


@app.get("/admin/jobs/{job_id}/edit", response_class=HTMLResponse)
def admin_job_edit_page(request: Request, job_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    return page(request, "admin/job_form.html", job=get_or_404(db, Job, job_id))


@app.post("/admin/jobs/{job_id}/edit")
def admin_job_edit_submit(job_id: int, title: str = Form(...), department: str = Form(""), location: str = Form(""),
                          employment_type: str = Form("Full-time"), min_experience: int = Form(0),
                          description: str = Form(...), required_skills: str = Form(""),
                          is_active: str = Form(None), db: Session = Depends(get_db), _=Depends(admin_form)):
    job = get_or_404(db, Job, job_id)
    for k, v in _job_fields(title, department, location, employment_type, min_experience, description,
                            required_skills).items():
        setattr(job, k, v)
    job.is_active = 1 if is_active else 0
    db.commit()
    return RedirectResponse("/admin/dashboard", status_code=303)


def _remove_file(name: str) -> None:
    path = os.path.join(UPLOAD_DIR, os.path.basename(name or ""))
    if name and os.path.isfile(path):
        os.remove(path)


@app.post("/admin/jobs/{job_id}/delete")
def admin_job_delete(job_id: int, db: Session = Depends(get_db), _=Depends(admin_form)):
    job = db.get(Job, job_id)
    if job:
        files = [c.resume_filename for c in job.candidates]
        db.delete(job)
        db.commit()
        for f in files:
            _remove_file(f)
    return RedirectResponse("/admin/dashboard", status_code=303)


@app.get("/admin/jobs/{job_id}/candidates", response_class=HTMLResponse)
def admin_job_candidates(request: Request, job_id: int, status: str = "", min_score: int = 0, q: str = "",
                         db: Session = Depends(get_db), _=Depends(require_admin)):
    job = get_or_404(db, Job, job_id)
    query = db.query(Candidate).filter(Candidate.job_id == job_id)
    if status in STATUSES:
        query = query.filter(Candidate.status == status)
    if min_score:
        query = query.filter(Candidate.match_score >= max(0, min(100, min_score)))
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        query = query.filter(Candidate.name.ilike(like) | Candidate.email.ilike(like) | Candidate.skills.ilike(like))
    return page(request, "admin/candidates.html", job=job,
                candidates=query.order_by(Candidate.match_score.desc()).all(),
                filters={"status": status, "min_score": min_score, "q": q})


@app.get("/admin/candidates/{candidate_id}", response_class=HTMLResponse)
def admin_candidate_detail(request: Request, candidate_id: int, db: Session = Depends(get_db),
                           _=Depends(require_admin)):
    c = get_or_404(db, Candidate, candidate_id)
    return page(request, "admin/candidate_detail.html", c=c, job=c.job)


@app.post("/admin/candidates/{candidate_id}/status")
def admin_candidate_status(candidate_id: int, status: str = Form(...), db: Session = Depends(get_db),
                           _=Depends(admin_form)):
    if status not in STATUSES:
        raise HTTPException(400, "Unknown status")
    c = get_or_404(db, Candidate, candidate_id)
    c.status = status
    db.commit()
    return RedirectResponse(f"/admin/candidates/{candidate_id}", status_code=303)


@app.post("/admin/candidates/{candidate_id}/delete")
def admin_candidate_delete(candidate_id: int, db: Session = Depends(get_db), _=Depends(admin_form)):
    c = db.get(Candidate, candidate_id)
    job_id = c.job_id if c else None
    if c:
        name = c.resume_filename
        db.delete(c)
        db.commit()
        _remove_file(name)
    return RedirectResponse(f"/admin/jobs/{job_id}/candidates" if job_id else "/admin/dashboard", status_code=303)


@app.get("/admin/candidates/{candidate_id}/resume")
def download_resume(candidate_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    c = get_or_404(db, Candidate, candidate_id)
    path = os.path.join(UPLOAD_DIR, os.path.basename(c.resume_filename or ""))
    if not c.resume_filename or not os.path.isfile(path):
        raise HTTPException(404, "File not found (uploads are lost on hosts without a persistent disk).")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", c.name or "candidate").strip("_") or "candidate"
    return FileResponse(path, filename=f"{safe}_resume.{_extension(c.resume_filename)}")


def _csv_safe(value) -> str:
    """Stop spreadsheet formula injection (cells starting with = + - @)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@app.get("/admin/jobs/{job_id}/export.csv")
def admin_export_csv(job_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    job = get_or_404(db, Job, job_id)
    candidates = db.query(Candidate).filter(Candidate.job_id == job_id).order_by(Candidate.match_score.desc()).all()
    buffer = io.StringIO()
    buffer.write("﻿")                                 # Excel opens UTF-8 correctly
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Email", "Phone", "Match Score", "AI Score", "Skill Coverage %", "Recommendation",
                     "Status", "Experience (yrs)", "Matched Skills", "Missing Skills", "Applied On"])
    for c in candidates:
        writer.writerow([_csv_safe(v) for v in (
            c.name, c.email, c.phone, c.match_score, c.ai_score, c.skill_coverage, c.recommendation, c.status,
            c.experience_years, c.matched_skills, c.missing_skills,
            c.created_at.strftime("%Y-%m-%d") if c.created_at else "")])
    buffer.seek(0)
    filename = (re.sub(r"[^A-Za-z0-9_-]+", "_", job.title).strip("_") or "job") + "_candidates.csv"
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.exception_handler(404)
async def not_found(request: Request, exc):
    detail = getattr(exc, "detail", "Not found")
    return page(request, "error.html", status_code=404, title="Not found", message=str(detail))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=True)
