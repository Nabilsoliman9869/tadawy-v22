# -*- coding: utf-8 -*-
import pyodbc
import logging
from config import CONN_STR  # نستورد من config الموحد

def get_conn(conn_str: str = CONN_STR):
    try:
        return pyodbc.connect(conn_str, autocommit=False, timeout=8)
    except Exception as ex:
        logging.error("❌ DB connect error: %s", ex)
        return None

def auth_user(username: str, password: str):
    cn = get_conn()
    if not cn:
        return None
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 1 UsGuide, UserName
            FROM dbo.TBL013 WITH (NOLOCK)
            WHERE UserName = ? AND CAST(Notes AS nvarchar(MAX)) = ?;
        """, (username.strip(), password.strip()))
        r = cur.fetchone()
        if not r:
            return None
        return {"UsGuide": str(r.UsGuide), "UserName": r.UserName}
    except Exception as ex:
        logging.error("❌ auth_user error: %s", ex)
        return None
    finally:
        try: cn.close()
        except: pass