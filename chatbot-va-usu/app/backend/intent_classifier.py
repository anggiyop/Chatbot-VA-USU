# app/backend/intent_classifier.py
from __future__ import annotations

import re
from typing import Literal, Dict, List, Tuple

IntentType = Literal["SOP", "DOSEN", "KALENDER", "FAQ", "PRODI", "FAKULTAS", "UMUM"]

INTENT_KEYWORDS: Dict[IntentType, List[str]] = {
    # SOP (hindari keyword terlalu umum seperti "cara" agar tidak menelan intent lain)
    "SOP": [
        "sop", "standar pelayanan", "pelayanan",
        "persyaratan", "syarat",
        "mekanisme", "prosedur", "alur",
        "jangka waktu", "waktu penyelesaian", "lama proses", "estimasi",
        "biaya", "tarif",
        "produk layanan",
        "pengaduan", "keluhan", "komplain", "saran", "masukan",
    ],

    # DOSEN (sesuai kolom yang umum ada: nama_dosen, nidn, nip, email, link_dosen, alamat_kantor)
    "DOSEN": [
        "dosen", "nama dosen",
        "nidn", "nip",
        "email dosen", "kontak dosen",
        "profil dosen", "direktori dosen", "link dosen",
        "alamat kantor", "ruang dosen",
        "homebase", "jabatan", "kaprodi", "ketua prodi",
    ],

    # KALENDER AKADEMIK (sesuai data kalender_akademik: tahun_ajar, semester, kategori, nama_kegiatan, tanggal_mulai/selesai)
    "KALENDER": [
        "kalender akademik", "kalender",
        "jadwal", "agenda", "kegiatan",
        "tanggal", "mulai", "selesai", "deadline", "batas",
        "krs", "khs", "registrasi", "registrasi ulang", "pendaftaran ulang",
        "uts", "uas", "kuliah", "perkuliahan",
        "semester ganjil", "semester genap", "semester antara",
        "libur", "wisuda",
    ],

    # FAQ (berdasarkan pola tanya jawab + kata “faq”)
    "FAQ": [
        "faq", "tanya jawab", "pertanyaan",
        "apakah", "bolehkah", "bisakah", "bagaimana", "gimana",
        "kenapa", "mengapa", "berapa", "kapan", "dimana", "di mana",
    ],

    # PRODI & FAKULTAS
    "PRODI": ["prodi", "program studi", "jurusan", "jenjang", "akreditasi"],
    "FAKULTAS": ["fakultas", "fak ", "dekan", "dekanat"],

    "UMUM": [],
}


def _count_matches(q: str, keywords: List[str]) -> int:
    score = 0
    for kw in keywords:
        if kw in q:
            score += 2 if " " in kw else 1  # frasa diberi bobot lebih
    return score


def classify_intent_with_score(query: str) -> Tuple[IntentType, Dict[IntentType, int]]:
    q = (query or "").lower().strip()
    scores: Dict[IntentType, int] = {
        k: _count_matches(q, v) for k, v in INTENT_KEYWORDS.items()
    }

    # Prioritas tegas untuk menghindari “ketelan SOP”
    for intent in ("DOSEN", "KALENDER", "PRODI", "FAKULTAS"):
        if scores[intent] > 0:
            return intent, scores

    # FAQ biasanya broad; jika ada sinyal FAQ dan SOP tidak kuat, arahkan FAQ
    if scores["FAQ"] > 0 and scores["SOP"] == 0:
        return "FAQ", scores

    if scores["SOP"] > 0:
        return "SOP", scores

    return "UMUM", scores


def classify_intent(query: str) -> IntentType:
    intent, _ = classify_intent_with_score(query)
    return intent