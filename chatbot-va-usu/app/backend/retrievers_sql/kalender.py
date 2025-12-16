from typing import List, Dict

def search_kalender(conn, keyword: str, limit: int = 5) -> List[Dict]:
    cur = conn.cursor(dictionary=True)

    sql = """
        SELECT nama_kegiatan, tanggal_mulai, tanggal_selesai, keterangan
        FROM kalender_akademik
        WHERE nama_kegiatan LIKE %s
        ORDER BY tanggal_mulai ASC
        LIMIT %s
    """
    cur.execute(sql, (f"%{keyword}%", limit))
    rows = cur.fetchall()

    cur.close()
    return rows
