"""Extract raw text from uploaded resume files (PDF / DOCX / TXT)."""
import io
import re
import pdfplumber
import docx


def extract_text(filename: str, file_bytes: bytes) -> str:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""

    try:
        if ext == "pdf":
            if not file_bytes.startswith(b"%PDF"):
                raise ValueError("This file is not a valid PDF.")
            return _extract_pdf(file_bytes)
        if ext == "docx":
            if not file_bytes.startswith(b"PK"):
                raise ValueError("This file is not a valid DOCX document.")
            return _extract_docx(file_bytes)
        if ext == "txt":
            return file_bytes.decode("utf-8", errors="ignore")
    except ValueError:
        raise
    except Exception as exc:  # damaged, encrypted or unusual files
        raise ValueError("Couldn't open this file. It may be damaged or password-protected; "
                         "try exporting it again as PDF or DOCX.") from exc

    raise ValueError("Unsupported file type. Please upload a PDF, DOCX, or TXT resume.")


def _extract_pdf(file_bytes: bytes) -> str:
    text_parts = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text_parts.append(page_text)
    text = "\n".join(text_parts)
    # glyphs without a text mapping (bullets, icons) come out as "(cid:127)"
    return re.sub(r"\(cid:\d+\)", "•", text).strip()


def _extract_docx(file_bytes: bytes) -> str:
    document = docx.Document(io.BytesIO(file_bytes))
    paragraphs = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.append(cell.text)
    return "\n".join(paragraphs).strip()
