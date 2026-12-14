"""Screening and export logic shared by the Streamlit app (streamlit_app.py).

The FastAPI app (main.py) has the same steps inline; both store exactly the same data in the same tables.
"""
from __future__ import annotations

import csv
import io
import os
import uuid

import ai_engine
import resume_parser
from database import DATA_DIR
from models import Candidate, Job

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "8")) * 1024 * 1024
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}


class UploadError(ValueError):
    """A problem the candidate can fix (shown as a friendly message)."""


def extension(filename: str) -> str:
    name = os.path.basename((filename or "").replace("\\", "/"))
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def screen_and_store(db, job: Job, filename: str, file_bytes: bytes) -> Candidate:
    """Validate the file, extract text, screen it with the configured AI and save the candidate."""
    if not job or not job.is_active:
        raise UploadError("This job is closed.")
    ext = extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError("Unsupported file type. Please upload a PDF, DOCX or TXT resume.")
    if not file_bytes:
        raise UploadError("The file is empty.")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise UploadError(f"File is too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
    text = resume_parser.extract_text(f"resume.{ext}", file_bytes)       # ValueError -> shown to the user
    if not text or len(text.strip()) < 30:
        raise UploadError("Couldn't read text from that file (a scanned image?). "
                          "Try a text-based PDF or DOCX export.")
    result = ai_engine.screen_resume(text, job.title, job.description, job.required_skills,
                                     job.min_experience or 0)
    stored = f"{uuid.uuid4().hex}.{ext}"                                 # never the uploaded name
    with open(os.path.join(UPLOAD_DIR, stored), "wb") as f:
        f.write(file_bytes)
    c = Candidate(
        job_id=job.id, name=result["name"], email=result["email"], phone=result["phone"],
        resume_filename=stored, resume_text=text, skills=", ".join(result["skills"]),
        experience_years=result["experience_years"], education=result["education"],
        experience_summary=result["experience_summary"], match_score=result["match_score"],
        ai_score=result["ai_score"], skill_coverage=result["skill_coverage"],
        matched_skills=", ".join(result["matched_skills"]), missing_skills=", ".join(result["missing_skills"]),
        ai_summary=result["ai_summary"], recommendation=result["recommendation"], provider=result["provider"],
        processing_ms=result["processing_ms"],
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def resume_path(c: Candidate) -> str | None:
    path = os.path.join(UPLOAD_DIR, os.path.basename(c.resume_filename or ""))
    return path if c.resume_filename and os.path.isfile(path) else None


def remove_file(name: str | None) -> None:
    path = os.path.join(UPLOAD_DIR, os.path.basename(name or ""))
    if name and os.path.isfile(path):
        os.remove(path)


def delete_candidate(db, c: Candidate) -> None:
    name = c.resume_filename
    db.delete(c)
    db.commit()
    remove_file(name)


def delete_job(db, job: Job) -> None:
    files = [c.resume_filename for c in job.candidates]
    db.delete(job)
    db.commit()
    for f in files:
        remove_file(f)


def csv_safe(value) -> str:
    """Stop spreadsheet formula injection (cells starting with = + - @)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def candidates_csv(candidates: list[Candidate]) -> str:
    buf = io.StringIO()
    buf.write("﻿")                                                   # Excel opens UTF-8 correctly
    w = csv.writer(buf)
    w.writerow(["Name", "Email", "Phone", "Match Score", "AI Score", "Skill Coverage %", "Recommendation", "Status",
                "Experience (yrs)", "Matched Skills", "Missing Skills", "Applied On"])
    for c in candidates:
        w.writerow([csv_safe(v) for v in (
            c.name, c.email, c.phone, c.match_score, c.ai_score, c.skill_coverage, c.recommendation, c.status,
            c.experience_years, c.matched_skills, c.missing_skills,
            c.created_at.strftime("%Y-%m-%d") if c.created_at else "")])
    return buf.getvalue()
