"""
app/backend/orchestrator.py

Orchestrator multi-domain untuk chatbot Asisten Mahasiswa:
- SOP: RAG (Qdrant) + (opsional) full langkah SOP dari DB (dokumen_chunk)
- DOSEN / KALENDER / FAQ / PRODI / FAKULTAS: SQL langsung (tanpa LLM)

Catatan:
- Pastikan import di app.py menggunakan relative import:
  from .orchestrator import handle_user_query
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import logging
import os
import re

import mysql.connector
from dotenv import load_dotenv

from .rag_pipeline import RAGPipeline, RetrievedChunk
from .intent_classifier import classify_intent


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

load_dotenv()

logger = logging.getLogger("orchestrator")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s - %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "asisten_mhs")

rag_pipeline = RAGPipeline()


def get_mysql_conn():
    return mysql.connector.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
    )


# ---------------------------------------------------------------------------
# Helpers: keyword extraction (agar LIKE tidak pakai kalimat penuh)
# ---------------------------------------------------------------------------

def _extract_after_word(q: str, word: str) -> str:
    q = (q or "").strip()
    m = re.search(rf"\b{re.escape(word)}\b\s+(.+)$", q, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip(" ?!.:,;\"'")
    return ""


def extract_dosen_keyword(q: str) -> str:
    cand = _extract_after_word(q, "dosen")
    if cand:
        return cand
    # fallback: token terakhir (biasanya nama)
    tokens = re.findall(r"[A-Za-z]+", (q or ""))
    return tokens[-1] if tokens else (q or "")


def extract_kalender_keyword(q: str) -> str:
    """
    Kalender lebih aman pakai keyword yang lebih "isi" dari query.
    Contoh: 'kapan krs semester genap?' -> 'krs semester genap'
    """
    x = (q or "").lower()
    for stop in ["kapan", "tanggal", "jadwal", "info", "informasi", "kalender akademik", "kalender"]:
        x = x.replace(stop, " ")
    x = re.sub(r"\s+", " ", x).strip(" ?!.:,;\"'")
    return x or (q or "")


def extract_prodi_keyword(q: str) -> str:
    cand = _extract_after_word(q, "prodi")
    if cand:
        return cand
    cand = _extract_after_word(q, "program studi")
    if cand:
        return cand
    cand = _extract_after_word(q, "jurusan")
    if cand:
        return cand
    return (q or "").strip()


def extract_fakultas_keyword(q: str) -> str:
    cand = _extract_after_word(q, "fakultas")
    return cand or (q or "").strip()


# ---------------------------------------------------------------------------
# SOP: deteksi pertanyaan langkah/proses
# ---------------------------------------------------------------------------

STEP_KEYWORDS = [
    "langkah",
    "proses",
    "mekanisme",
    "prosedur",
    "tahapan",
    "alur",
    "apa yang harus dilakukan",
    "apa saja yang harus dilakukan",
    "tata cara",
    "bagaimana cara",
]


def is_step_question(user_query: str) -> bool:
    q_lower = (user_query or "").lower()
    return any(kw in q_lower for kw in STEP_KEYWORDS)


def fetch_step_chunks_for_sop(sop_id: int) -> List[Dict[str, Any]]:
    """
    Ambil seluruh langkah SOP dari dokumen_chunk untuk sop_id tertentu.
    Filter bagian: 'langkah' / 'sistem, mekanisme, dan prosedur'
    """
    conn = get_mysql_conn()
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT
            dc.id AS chunk_id,
            dc.dokumen_id,
            dc.sop_id,
            dc.isi_chunk,
            dc.bagian,
            dc.no_urut,
            dc.halaman,
            s.judul_sop
        FROM dokumen_chunk dc
        LEFT JOIN sop s ON dc.sop_id = s.id
        WHERE dc.sop_id = %s
          AND LOWER(dc.bagian) IN ('langkah', 'sistem, mekanisme, dan prosedur')
        ORDER BY dc.no_urut ASC, dc.halaman ASC, dc.id ASC
    """
    cur.execute(sql, (sop_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def build_full_step_context_from_db(
    sop_id: int,
    fallback_judul_sop: Optional[str] = None,
) -> Dict[str, Any]:
    rows = fetch_step_chunks_for_sop(sop_id)
    if not rows:
        return {"context": "", "sources": []}

    judul_sop = rows[0].get("judul_sop") or fallback_judul_sop or "SOP"

    lines: List[str] = []
    lines.append(
        f"SOP: {judul_sop}\n"
        f"Bagian: Sistem, Mekanisme, dan Prosedur (Langkah-langkah pelayanan)\n"
    )
    for idx, row in enumerate(rows, start=1):
        isi = (row.get("isi_chunk") or "").strip()
        if isi:
            lines.append(f"Langkah {idx}: {isi}")

    context = "\n".join(lines)

    sources: List[Dict[str, Any]] = []
    for row in rows:
        sources.append(
            {
                "chunk_id": row.get("chunk_id"),
                "dokumen_id": row.get("dokumen_id"),
                "sop_id": row.get("sop_id"),
                "judul_sop": row.get("judul_sop") or judul_sop,
                "bagian": row.get("bagian"),
                "no_urut": row.get("no_urut"),
                "halaman": row.get("halaman"),
            }
        )

    return {"context": context, "sources": sources}


def build_sop_context(user_query: str) -> Dict[str, Any]:
    # 1) RAG retrieve
    chunks: List[RetrievedChunk] = rag_pipeline.retrieve_sop_context(user_query, top_k=5)
    if not chunks:
        return {"context": "", "sources": []}

    # 2) sources default dari RAG
    default_sources: List[Dict[str, Any]] = [
        {
            "chunk_id": c.chunk_id,
            "dokumen_id": c.dokumen_id,
            "sop_id": c.sop_id,
            "judul_sop": c.judul_sop,
            "bagian": c.bagian,
            "no_urut": c.no_urut,
            "halaman": c.halaman,
        }
        for c in chunks
    ]
    default_context: str = rag_pipeline.build_context_string(chunks, max_chars=4000)

    # 3) Jika pertanyaan langkah/proses, coba ambil full langkah dari DB
    first = chunks[0]
    if first.sop_id is not None and is_step_question(user_query):
        full_step = build_full_step_context_from_db(
            sop_id=first.sop_id,
            fallback_judul_sop=first.judul_sop,
        )
        if full_step["context"]:
            return full_step

    return {"context": default_context, "sources": default_sources}


# ---------------------------------------------------------------------------
# SQL Retrievers
# ---------------------------------------------------------------------------

def _sql_search_dosen(conn, keyword: str, limit: int = 8) -> List[Dict[str, Any]]:
    """
    Sesuaikan kolom dengan tabel dosen Anda:
    nama_dosen, nip, nidn, email, alamat_kantor, link_dosen
    + join opsional dosen_prodi -> prodi -> fakultas
    """
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT
            d.id AS dosen_id,
            d.nama_dosen,
            d.nip,
            d.nidn,
            d.email,
            d.alamat_kantor,
            d.link_dosen,
            dp.jabatan,
            dp.is_homebase,
            p.nama_prodi,
            f.nama_fakultas
        FROM dosen d
        LEFT JOIN dosen_prodi dp ON dp.dosen_id = d.id
        LEFT JOIN prodi p ON p.id = dp.prodi_id
        LEFT JOIN fakultas f ON f.id = p.fakultas_id
        WHERE d.nama_dosen LIKE %s
           OR d.nidn LIKE %s
           OR d.nip LIKE %s
           OR d.email LIKE %s
        ORDER BY dp.is_homebase DESC, d.nama_dosen ASC
        LIMIT %s
    """
    like = f"%{keyword}%"
    cur.execute(sql, (like, like, like, like, limit))
    rows = cur.fetchall()
    cur.close()
    return rows


def _sql_search_kalender(conn, keyword: str, limit: int = 8) -> List[Dict[str, Any]]:
    """
    Penting: sesuai schema Anda, kolomnya 'nama_agenda' (bukan nama_kegiatan).
    """
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT
            tahun_ajaran,
            semester,
            kategori,
            nama_agenda,
            tanggal_mulai,
            tanggal_selesai,
            keterangan,
            link
        FROM kalender_akademik
        WHERE nama_agenda LIKE %s
           OR keterangan LIKE %s
           OR kategori LIKE %s
        ORDER BY tanggal_mulai ASC
        LIMIT %s
    """
    like = f"%{keyword}%"
    cur.execute(sql, (like, like, like, limit))
    rows = cur.fetchall()
    cur.close()
    return rows


def _sql_search_faq(conn, query: str, limit: int = 3) -> List[Dict[str, Any]]:
    """
    Penting: sesuai schema Anda, kolomnya 'kategori' (bukan jenis_faq).
    """
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT kategori, segmen_pengguna, pertanyaan, jawaban
        FROM faq
        WHERE MATCH(pertanyaan, jawaban)
        AGAINST (%s IN NATURAL LANGUAGE MODE)
        LIMIT %s
    """
    cur.execute(sql, (query, limit))
    rows = cur.fetchall()
    cur.close()
    return rows


def _sql_search_prodi(conn, keyword: str, limit: int = 8) -> List[Dict[str, Any]]:
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT
            p.id AS prodi_id,
            p.nama_prodi,
            f.nama_fakultas
        FROM prodi p
        LEFT JOIN fakultas f ON f.id = p.fakultas_id
        WHERE p.nama_prodi LIKE %s
        ORDER BY p.nama_prodi ASC
        LIMIT %s
    """
    like = f"%{keyword}%"
    cur.execute(sql, (like, limit))
    rows = cur.fetchall()
    cur.close()
    return rows


def _sql_search_fakultas(conn, keyword: str, limit: int = 8) -> List[Dict[str, Any]]:
    cur = conn.cursor(dictionary=True)
    sql = """
        SELECT
            id AS fakultas_id,
            nama_fakultas
        FROM fakultas
        WHERE nama_fakultas LIKE %s
        ORDER BY nama_fakultas ASC
        LIMIT %s
    """
    like = f"%{keyword}%"
    cur.execute(sql, (like, limit))
    rows = cur.fetchall()
    cur.close()
    return rows


def _build_context_from_rows(intent: str, rows: List[Dict[str, Any]]) -> str:
    if not rows:
        if intent == "DOSEN":
            return "Data dosen tidak ditemukan."
        if intent == "KALENDER":
            return "Data kalender akademik tidak ditemukan."
        if intent == "FAQ":
            return "Jawaban FAQ tidak ditemukan."
        if intent == "PRODI":
            return "Data prodi tidak ditemukan."
        if intent == "FAKULTAS":
            return "Data fakultas tidak ditemukan."
        return "Data tidak ditemukan."

    if intent == "FAQ":
        top = rows[0]
        jawaban = (top.get("jawaban") or "").strip()
        if jawaban:
            return jawaban
        return "Jawaban FAQ ditemukan, tetapi kosong."

    if intent == "KALENDER":
        lines = ["Berikut informasi kalender akademik yang relevan:"]
        for r in rows:
            lines.append(
                f"- {r.get('nama_agenda')} "
                f"({r.get('tanggal_mulai')} s.d {r.get('tanggal_selesai')})"
                + (f" | {r.get('keterangan')}" if r.get("keterangan") else "")
                + (f" | Link: {r.get('link')}" if r.get("link") else "")
            )
        return "\n".join(lines)

    if intent == "DOSEN":
        lines = ["Berikut data dosen yang relevan:"]
        for r in rows:
            homebase = "Ya" if r.get("is_homebase") in (1, True) else "Tidak"
            lines.append(
                "--------------------\n"
                f"Nama: {r.get('nama_dosen')}\n"
                f"NIP: {r.get('nip')}\n"
                f"NIDN: {r.get('nidn')}\n"
                f"Email: {r.get('email')}\n"
                f"Alamat Kantor: {r.get('alamat_kantor')}\n"
                f"Link Dosen: {r.get('link_dosen')}\n"
                f"Jabatan: {r.get('jabatan')}\n"
                f"Homebase: {homebase}\n"
                f"Prodi: {r.get('nama_prodi')}\n"
                f"Fakultas: {r.get('nama_fakultas')}"
            )
        return "\n".join(lines)

    if intent == "PRODI":
        lines = ["Berikut data prodi yang relevan:"]
        for r in rows:
            lines.append(f"- {r.get('nama_prodi')} (Fakultas: {r.get('nama_fakultas')})")
        return "\n".join(lines)

    if intent == "FAKULTAS":
        lines = ["Berikut data fakultas yang relevan:"]
        for r in rows:
            lines.append(f"- {r.get('nama_fakultas')}")
        return "\n".join(lines)

    return "Data ditemukan, tetapi belum ada formatter untuk intent ini."


# ---------------------------------------------------------------------------
# Main entry (dipanggil app.py)
# ---------------------------------------------------------------------------

def handle_user_query(user_query: str) -> Dict[str, Any]:
    user_query = (user_query or "").strip()
    if not user_query:
        return {"intent": "UNKNOWN", "context": "", "sources": []}

    intent = classify_intent(user_query)

    # ---- SQL intents ----
    if intent in ("DOSEN", "KALENDER", "FAQ", "PRODI", "FAKULTAS"):
        conn = get_mysql_conn()
        try:
            if intent == "DOSEN":
                key = extract_dosen_keyword(user_query)
                rows = _sql_search_dosen(conn, key, limit=8)

            elif intent == "KALENDER":
                key = extract_kalender_keyword(user_query)
                rows = _sql_search_kalender(conn, key, limit=8)

            elif intent == "PRODI":
                key = extract_prodi_keyword(user_query)
                rows = _sql_search_prodi(conn, key, limit=8)

            elif intent == "FAKULTAS":
                key = extract_fakultas_keyword(user_query)
                rows = _sql_search_fakultas(conn, key, limit=8)

            else:  # FAQ
                # FAQ lebih bagus pakai pertanyaan utuh (fulltext)
                rows = _sql_search_faq(conn, user_query, limit=3)

                # Jika FAQ tidak ketemu, jatuhkan ke SOP agar tetap menjawab
                if not rows:
                    sop_data = build_sop_context(user_query)
                    return {"intent": "SOP", "context": sop_data["context"], "sources": sop_data["sources"]}

            context = _build_context_from_rows(intent, rows)
            return {"intent": intent, "context": context, "sources": []}

        finally:
            conn.close()

    # ---- SOP fallback ----
    sop_data = build_sop_context(user_query)
    return {"intent": "SOP", "context": sop_data["context"], "sources": sop_data["sources"]}