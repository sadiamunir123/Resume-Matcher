# Changes in v2

## Bugs fixed

| Problem in v1 | Fix |
|---|---|
| An AI reply with a text value (e.g. `"experience_years": "two"`) crashed the upload with a 500 error | Every field of the AI reply is validated and converted |
| A skills list returned as text was split into letters (`"Python"` → `P, y, t, h, o, n`) | Lists are parsed properly |
| A file name containing folders (e.g. `../cv.txt`) crashed the upload; the client's file name was used on disk | Files are saved as `<random>.pdf/.docx/.txt` |
| Closed jobs still accepted applications | Closed or missing jobs return 404 |
| Result pages were at `/result/1`, `/result/2`… so anyone could read other candidates' contact details | Results use a random private token |
| The minimum experience of a job was never sent to the AI | It is part of the prompt |
| The AI call blocked the server while it waited | It runs in a worker thread |
| Raw provider errors (sometimes with key details) were shown to candidates | A friendly message is shown; details go to the log |
| `google-generativeai` (deprecated SDK) | Replaced by `google-genai` |
| Deleting a job or candidate left the resume files on disk | The files are deleted too |
| "<30s avg. screen time" was a hard-coded number | It is the measured average |
| Stray empty folders named `{templates…` from a failed `mkdir` | Removed |

## Security

- **CSRF:** tokens on all admin forms; logout is now a POST.
- **Login:** constant-time password check, 5 attempts per 10 minutes, and the panel stays disabled
  until `ADMIN_PASSWORD` is set (no `admin123` fallback).
- **Session secret:** a random secret is used if `SESSION_SECRET` is missing, not a known default.
- **Headers and cookies:** security headers are set; cookies are `SameSite=Lax` and HTTPS-only
  when `HTTPS_ONLY=1`.
- **CSV export:** protected against formula injection, and written with a UTF-8 BOM so Excel opens
  it correctly.
- **Visitor limit:** each visitor IP can run a limited number of screenings per hour, which
  protects the AI quota.
- **Prompt injection:** the resume is treated as untrusted data inside tags, and the deterministic
  skill check caps manipulated scores.

## New features

- **Hybrid score:** AI score + skill coverage, shown on the result and candidate pages.
- **Demo mode:** `AI_PROVIDER=demo` works offline, without an API key.
- **Candidate list:** filters by status and minimum score, plus search by name, e-mail or skill.
- **Download names:** resume downloads are named after the candidate.
- **Deployment:** `/healthz` endpoint, Dockerfile, `render.yaml`, `DATA_DIR` and `DATABASE_URL`
  (Postgres) support, and automatic upgrades of old databases.
- **Tests:** 21 offline tests.
- **Samples and screenshots:** three fictional sample resumes, and screenshots in the README.
