
# -*- coding: utf-8 -*-
import pyodbc
from .config import SERVER, DATABASE, USERNAME, PASSWORD, DRIVER, CONNECTION_TIMEOUT

CONN_STR = (
    f"DRIVER={DRIVER};SERVER={SERVER};DATABASE={DATABASE};"
    f"UID={USERNAME};PWD={PASSWORD};TrustServerCertificate=yes;"
    f"Connection Timeout={CONNECTION_TIMEOUT};"
)

def get_conn():
    try:
        return pyodbc.connect(CONN_STR, autocommit=False, timeout=CONNECTION_TIMEOUT)
    except pyodbc.Error as e:
        print("DB connection error:", e)
        return None
