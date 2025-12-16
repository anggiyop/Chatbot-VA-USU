from typing import List, Dict

def search_faq(conn, query: str, limit: int = 3) -> List[Dict]:
    cur = conn.cursor(dictionary=True)

    sql = """
        SELECT pertanyaan, jawaban
        FROM faq
        WHERE MATCH(pertanyaan, jawaban)
        AGAINST (%s IN NATURAL LANGUAGE MODE)
        LIMIT %s
    """
    cur.execute(sql, (query, limit))
    rows = cur.fetchall()

    cur.close()
    return rows
