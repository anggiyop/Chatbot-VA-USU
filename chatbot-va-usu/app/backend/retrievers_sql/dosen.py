import mysql.connector
from typing import List, Dict

def search_dosen(conn, keyword: str, limit: int = 3) -> List[Dict]:
    cur = conn.cursor(dictionary=True)

    sql = """
        SELECT d.nama_dosen, d.nidn, p.nama_prodi, f.nama_fakultas
        FROM dosen d
        LEFT JOIN dosen_prodi dp ON d.id = dp.dosen_id
        LEFT JOIN prodi p ON dp.prodi_id = p.id
        LEFT JOIN fakultas f ON p.fakultas_id = f.id
        WHERE d.nama_dosen LIKE %s
        LIMIT %s
    """
    cur.execute(sql, (f"%{keyword}%", limit))
    rows = cur.fetchall()

    cur.close()
    return rows
