"""
app.py

Backend API untuk chatbot:
- Endpoint /chat
- orchestrator: intent + context
- LLM (llama.cpp server) hanya untuk SOP

Tambahan (UI embedded):
- GET /ui/chat menampilkan halaman UI chatbot (HTML)
- /static untuk CSS/JS (served dari backend yang sama)
"""

from __future__ import annotations

from typing import Any, Dict

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from pydantic import BaseModel, root_validator
from dotenv import load_dotenv

from .orchestrator import handle_user_query
from .llm_client import generate_answer


load_dotenv()

app = FastAPI(
    title=os.getenv("APP_TITLE", "Asisten Mahasiswa - Chatbot SOP"),
    version=os.getenv("APP_VERSION", "0.1.0"),
)

allowed_origins = os.getenv("CORS_ALLOW_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# UI embedded configuration
# =========================
# Asumsi struktur:
# - package/app.py (file ini)
# - package/templates/chat.html
# - package/static/chat.css
# - package/static/chat.js
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# Mount static hanya jika foldernya ada (agar tidak error saat deploy awal)
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

templates = Jinja2Templates(directory=TEMPLATES_DIR)


class ChatRequest(BaseModel):
    message: str

    @root_validator(pre=True)
    def populate_message(cls, values):
        if "message" not in values:
            for key in ("query", "prompt", "text", "inputs"):
                if key in values and isinstance(values[key], str):
                    values["message"] = values[key]
                    break
        return values


class ChatResponse(BaseModel):
    answer: str
    intent: str


@app.post("/chat", response_model=ChatResponse)
def chat_endpoint(req: ChatRequest) -> ChatResponse:
    user_message = req.message.strip()

    result: Dict[str, Any] = handle_user_query(user_message)
    intent: str = result["intent"]
    context: str = result["context"]

    # Non-SOP: langsung return (tanpa LLM)
    NON_LLM_INTENTS = {"DOSEN", "KALENDER", "FAQ", "PRODI", "FAKULTAS"}

    if intent in NON_LLM_INTENTS:
        return ChatResponse(
            answer=context,
            intent=intent,
        )

    # SOP: pakai LLM (berdasarkan konteks RAG)
    system_prompt = (
        "Anda adalah asisten virtual untuk mahasiswa di lingkungan kampus. "
        "Jawab pertanyaan hanya berdasarkan konteks yang diberikan.\n\n"
        "Jika konteks berisi langkah-langkah SOP yang ditandai dengan huruf "
        "atau nomor (misalnya a., b., c. atau 1., 2., 3.), "
        "MAKA Anda WAJIB menuliskan SEMUA langkah tersebut secara berurutan "
        "tanpa menghilangkan satu pun, dan tanpa mengubah maknanya.\n"
        "Jika informasi tidak tersedia di konteks, katakan dengan jelas bahwa "
        "data tersebut tidak tersedia atau tidak diatur dalam SOP."
    )

    answer = generate_answer(
        system_prompt=system_prompt,
        context=context,
        user_query=user_message,
    )

    return ChatResponse(answer=answer, intent=intent)


# =========================
# UI endpoint (embedded)
# =========================
@app.get("/ui/chat", response_class=HTMLResponse)
def chat_ui(request: Request):
    """
    Menyajikan UI chatbot dari backend FastAPI yang sama.
    UI akan memanggil POST /chat.
    """
    # Jika Anda belum membuat templates/chat.html, berikan fallback sederhana:
    if not os.path.isfile(os.path.join(TEMPLATES_DIR, "chat.html")):
        return HTMLResponse(
            """
            <!doctype html>
            <html>
            <head><meta charset="utf-8"><title>Chat UI</title></head>
            <body>
              <h3>UI belum tersedia.</h3>
              <p>Buat file <code>templates/chat.html</code> dan <code>static/chat.css</code>, <code>static/chat.js</code>.</p>
              <p>Endpoint API tetap bisa dipakai di <code>POST /chat</code>.</p>
            </body>
            </html>
            """
        )

    return templates.TemplateResponse("chat.html", {"request": request})


@app.get("/")
def root():
    return {"status": "ok", "message": "Chatbot backend is running."}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.backend.app:app", host="0.0.0.0", port=8000)