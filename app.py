"""Start file for Hugging Face Spaces (free "Gradio" Space type) and for `python app.py` anywhere.

Hugging Face runs `python app.py` and shows whatever listens on port 7860. This file does not use
Gradio itself: it adds the sample jobs to an empty database and starts the FastAPI app with uvicorn.
"""
import os

import uvicorn

if __name__ == "__main__":
    import importlib

    importlib.import_module("seed_data")      # adds the 3 sample jobs only when the database is empty

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "7860")),
                proxy_headers=True, forwarded_allow_ips="*")
