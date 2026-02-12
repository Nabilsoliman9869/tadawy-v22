# db_acl.py
def fetch_user_pharm_types(conn, us_guide: str):
    sql = """
        SELECT tbl084.cardguide AS CardGuide, tbl084.CardName, tbl084.LatinName
        FROM tbl084
        INNER JOIN tbl081 ON tbl081.LatinName = tbl084.LatinName
        INNER JOIN tbl125 ON tbl081.CardGuide = tbl125.Category05
        WHERE tbl125.MainGuide = ?
        ORDER BY tbl084.CardName
    """
    cur = conn.cursor()
    cur.execute(sql, (us_guide,))
    return [(str(r.CardGuide), r.CardName, r.LatinName) for r in cur.fetchall()]

def fetch_user_vouchers(conn, us_guide: str):
    sql = """
        SELECT tbl009.cardguide AS CardGuide, tbl009.EntryName
        FROM tbl009
        INNER JOIN tbl125 ON tbl009.CardGuide = tbl125.Voucher02
        WHERE tbl125.MainGuide = ?
        ORDER BY tbl009.EntryName
    """
    cur = conn.cursor()
    cur.execute(sql, (us_guide,))
    return [(str(r.CardGuide), r.EntryName) for r in cur.fetchall()]

def fetch_user_accounts(conn, us_guide: str):
    sql = """
        SELECT tbl004.cardguide AS CardGuide, tbl004.CardCode, tbl004.AccountName
        FROM tbl004
        INNER JOIN tbl125 ON tbl004.CardGuide = tbl125.User_Accounts
        WHERE tbl125.MainGuide = ?
        ORDER BY tbl004.AccountName
    """
    cur = conn.cursor()
    cur.execute(sql, (us_guide,))
    return [(str(r.CardGuide), r.CardCode, r.AccountName) for r in cur.fetchall()]

def fetch_stores_simple(conn):
    # يجلب أشهر أعمدة الاسم الممكنة
    cur = conn.cursor()
    cur.execute("""
        SELECT TOP 300
            CAST(COALESCE(CardGuide, ID, Guid) AS nvarchar(36)) AS Id,
            COALESCE(WarehouseName, LatinName, ArabicName, Name, ArName, EngName,
                     CAST(COALESCE(CardGuide, ID, Guid) AS nvarchar(36))) AS N
        FROM dbo.TBL008 WITH (NOLOCK)
        ORDER BY N
    """)
    return [(str(r.Id), r.N or str(r.Id)) for r in cur.fetchall()]
