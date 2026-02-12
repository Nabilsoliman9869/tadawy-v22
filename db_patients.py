# db_patients.py
import logging
from db_core import get_conn
from config import CONN_STR, MAIN_GUID_ADMISSION

def auth_user(username: str, password: str):
    cn = get_conn(); 
    if not cn: return None
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 1 UsGuide, UserName
            FROM dbo.TBL013 WITH (NOLOCK)
            WHERE UserName=? AND CAST(Notes AS nvarchar(MAX))=?
        """, (username.strip(), password.strip()))
        r = cur.fetchone()
        return {"UsGuide": str(r.UsGuide), "UserName": r.UserName} if r else None
    finally:
        try: cn.close()
        except: pass

def search_patients(token: str):
    cn = get_conn(); 
    if not cn: return []
    try:
        like = f"%{token}%"
        sql = """
            SELECT TOP 20
                T22.ID,
                T22.CardGuide AS InvoiceGuide,
                T22.BillNumber,
                T22.BillDate,
                T22.Project     AS ProjectGuide,
                T22.CostCenter  AS CostCenterGuide,
                T22.DoctorGuide AS DoctorGuide,
                T16.AgentName   AS PatientName,
                CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) AS PatientFileNo
            FROM dbo.TBL022 AS T22 WITH(NOLOCK)
            JOIN dbo.TBL016 AS T16 WITH(NOLOCK) ON T16.CardGuide = T22.AgentGuide
            WHERE
                T22.MainGuide = ?
                AND ISNULL(T22.LockRelations, 0) = 0
                AND (
                    CAST(T22.BillNumber AS nvarchar(50)) LIKE ?
                    OR T16.AgentName LIKE ?
                    OR CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) LIKE ?
                )
            ORDER BY T22.BillDate DESC, T22.BillNumber DESC;
        """
        cur = cn.cursor()
        cur.execute(sql, (MAIN_GUID_ADMISSION, like, like, like))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_patients error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def get_project_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn()
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 1 P.ProjectName
            FROM dbo.TBL022 AS T22 WITH(NOLOCK)
            JOIN dbo.TBL049 AS P WITH(NOLOCK) ON P.CardGuide = T22.Project
            WHERE T22.ID = ?;
        """, (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass

def get_costcenter_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn()
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 1 C.CostCenter
            FROM dbo.TBL022 AS T22 WITH(NOLOCK)
            JOIN dbo.TBL005 AS C WITH(NOLOCK) ON C.CardGuide = T22.CostCenter
            WHERE T22.ID = ?;
        """, (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass

def get_doctor_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn()
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 1 D.AgentName
            FROM dbo.TBL022 AS T22 WITH(NOLOCK)
            JOIN dbo.TBL016 AS D WITH(NOLOCK) ON D.CardGuide = T22.DoctorGuide
            WHERE T22.ID = ?;
        """, (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass
