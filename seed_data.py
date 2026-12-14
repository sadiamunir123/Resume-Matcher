"""Add sample job postings to an empty database so the site isn't empty the first time you open it.
Safe to run on every start (the Docker image and render.yaml do): it does nothing once jobs exist."""
from database import SessionLocal, init_db
from models import Job

init_db()
db = SessionLocal()

sample_jobs = [
    Job(
        title="Frontend Developer",
        department="Engineering",
        location="Remote",
        employment_type="Full-time",
        min_experience=1,
        description=(
            "We're looking for a Frontend Developer who loves building clean, "
            "responsive interfaces. You'll work closely with designers and "
            "backend engineers to ship user-facing features in React."
        ),
        required_skills="React, JavaScript, HTML, CSS, Tailwind, Git, REST APIs",
    ),
    Job(
        title="AI / Machine Learning Intern",
        department="AI Engineering",
        location="Lahore, PK / Remote",
        employment_type="Internship",
        min_experience=0,
        description=(
            "Join our AI team to help build and evaluate ML models. Great fit "
            "for students comfortable with Python who are learning classical ML "
            "and deep learning fundamentals."
        ),
        required_skills="Python, NumPy, Pandas, scikit-learn, Machine Learning basics, SQL",
    ),
    Job(
        title="Full-Stack Web Developer",
        department="Engineering",
        location="Remote",
        employment_type="Contract",
        min_experience=2,
        description=(
            "Build and maintain full-stack web applications end to end — "
            "from database design to deployment. Experience with modern "
            "no-code/low-code tools like Lovable plus real backend work is a plus."
        ),
        required_skills="FastAPI, React, PostgreSQL, Supabase, Vercel, Cloudflare, REST APIs",
    ),
]

# Only seed an empty database, so jobs a recruiter deleted do not come back on the next restart.
added = 0
if db.query(Job).count() == 0:
    db.add_all(sample_jobs)
    added = len(sample_jobs)
    db.commit()
print(f"Seeded {added} sample job(s). Total jobs in DB: {db.query(Job).count()}")
db.close()
