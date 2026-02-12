# -*- coding: utf-8 -*-
import os
import uuid
import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import pyodbc

# ---------- DB connection ----------
DRIVER = "{ODBC Driver 17 for SQL Server}"
SERVER = ".,1477"
DB     = "ElTadawy2025"
USER   = "sa"
PASS   = "123"
CONN_STRING = (
    f"DRIVER={DRIVER};SERVER={SERVER};DATABASE={DB};"
    f"UID={USER};PWD={PASS};TrustServerCertificate=yes;Connection Timeout=8"
)

MAIN_GUID_ADMISSION   = "710B78C2-77FD-4EDE-9879-E32543D28690"
PHARMACY_GROUPS_MAIN  = "50179C85-D2E4-435E-82E0-61F012321D37"
STORE_PHARMACY_GUID   = "3E02B874-AB5B-43CA-8496-73ABD9D4AF7F"

def get_conn():
    try:
        return pyodbc.connect(CONN_STRING, autocommit=False, timeout=8)
    except Exception as ex:
        logging.error("DB connect error: %s", ex)
        return None

# ---------- Generic helpers ----------
def _table_cols(cur, table):
    cur.execute("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", (f"dbo.{table}",))
    return {r[0].lower(): r[0] for r in cur.fetchall()}

def _pick(cols_map, *candidates):
    for c in candidates:
        if c and c.lower() in cols_map:
            return cols_map[c.lower()]
    return None

def _safe_str(x):
    return "" if x is None else str(x)

# ---------- Auth ----------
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
        return {"UsGuide": str(r.UsGuide), "UserName": r.UserName} if r else None
    except Exception as ex:
        logging.error("auth_user error: %s", ex)
        return None
    finally:
        try: cn.close()
        except: pass

# ---------- ACL-driven fetch for Pharmacy windows (tbl084 via tbl081/tbl125) ----------
def fetch_user_pharmacy_windows(user_guide: str):
    cn = get_conn()
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT 
                t84.CardGuide AS CardGuide,
                COALESCE(t84.CardName, t84.LatinName) AS WindowName,
                t84.LatinName
            FROM dbo.TBL084 t84
            INNER JOIN dbo.TBL081 t81 ON t81.LatinName = t84.LatinName
            INNER JOIN dbo.TBL125 a  ON t81.CardGuide = a.Category05
            WHERE a.MainGuide = ?
            ORDER BY WindowName
        """, (user_guide,))
        return [{"CardGuide": str(r.CardGuide), "Name": _safe_str(r.WindowName), "LatinName": _safe_str(r.LatinName)} for r in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_user_pharmacy_windows error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ---------- ACL-driven voucher types (TBL009 via TBL125.Voucher02) ----------
def fetch_user_voucher_types(user_guide: str):
    """
    يرجّع قائمة السندات التي يراها المستخدم من TBL009،
    ويحاول ربطها بـ TBL038.TypeGuide عن طريق عمود TypeGuide في TBL009 إن وجد
    أو بمطابقة LatinName.
    """
    cn = get_conn()
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT t9.CardGuide, t9.EntryName, t9.LatinName
            FROM dbo.TBL009 t9
            INNER JOIN dbo.TBL125 a ON t9.CardGuide = a.Voucher02
            WHERE a.MainGuide = ?
            ORDER BY t9.EntryName;
        """, (user_guide,))
        rows = cur.fetchall()
        out = []
        # discover columns
        cols9 = _table_cols(cur, "TBL009")
        col_typeguide_009 = _pick(cols9, "TypeGuide","VoucherType","TypeID")
        for r in rows:
            typeguide = None
            if col_typeguide_009:
                try:
                    # fetch typeguide from same row (need a second query by CardGuide)
                    cur2 = cn.cursor()
                    cur2.execute(f"SELECT {col_typeguide_009} FROM dbo.TBL009 WITH(NOLOCK) WHERE CardGuide = ?", (r.CardGuide,))
                    rr = cur2.fetchone()
                    if rr and rr[0]: typeguide = str(rr[0])
                except:
                    typeguide = None
            if not typeguide:
                # fallback: match LatinName with TBL038
                try:
                    cur2 = cn.cursor()
                    cur2.execute("""
                        SELECT TOP 1 TypeGuide FROM dbo.TBL038 WITH(NOLOCK) WHERE LatinName = ?
                    """, (getattr(r,"LatinName",None),))
                    rr = cur2.fetchone()
                    typeguide = str(rr[0]) if rr and rr[0] else None
                except:
                    typeguide = None
            out.append({
                "Voucher09": str(r.CardGuide),
                "EntryName": _safe_str(r.EntryName),
                "TypeGuide": typeguide
            })
        return out
    except Exception as ex:
        logging.error("fetch_user_voucher_types error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ---------- Accounts allowed for user (TBL004 via TBL125.User_Accounts) ----------
def fetch_user_accounts(user_guide: str):
    cn = get_conn()
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT t4.CardGuide, t4.CardCode, COALESCE(t4.AccountName, t4.LatinName) AS AccountName
            FROM dbo.TBL004 t4
            INNER JOIN dbo.TBL125 a ON t4.CardGuide = a.User_Accounts
            WHERE a.MainGuide = ?
            ORDER BY AccountName
        """, (user_guide,))
        return [{
            "CardGuide": str(r.CardGuide),
            "CardCode": _safe_str(r.CardCode),
            "AccountName": _safe_str(r.AccountName)
        } for r in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_user_accounts error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ---------- Pharmacy: patients & items ----------
def search_patients(token: str):
    cn = get_conn()
    if not cn:
        return []
    try:
        like = f"%{token}%"
        cur = cn.cursor()
        cur.execute("""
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
        """, (MAIN_GUID_ADMISSION, like, like, like))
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
    except Exception as ex:
        logging.error("get_project_name error: %s", ex)
        return ""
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
    except Exception as ex:
        logging.error("get_costcenter_name error: %s", ex)
        return ""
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
    except Exception as ex:
        logging.error("get_doctor_name error: %s", ex)
        return ""
    finally:
        try: cn.close()
        except: pass

def search_items(token: str):
    cn = get_conn()
    if not cn: return []
    try:
        like = f"%{token}%"
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP 30
                T7.CardGuide,
                COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                CAST(ISNULL(T7.EndUserPrice,0) AS float) AS EndUserPrice
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE
                T7.GroupGuid IN (SELECT CardGuide FROM dbo.TBL006 WITH(NOLOCK) WHERE MainGuide = ?)
                AND (
                    (T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                    OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?
                )
            ORDER BY ItemName;
        """, (PHARMACY_GROUPS_MAIN, like, like, like))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_items error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ---------- Archive 085/093 save (ISSUE / RETURN) ----------
def _table_has_cols(cur, table_name, cols):
    cur.execute("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", (f"dbo.{table_name}",))
    existing = {r[0].lower() for r in cur.fetchall()}
    return [c for c in cols if c.lower() in existing]

def _next_cardnumber(cur, typeguide):
    cur.execute("""
        SELECT ISNULL(MAX(CardNumber), 0) + 1
        FROM dbo.TBL085 WITH (UPDLOCK, HOLDLOCK)
        WHERE TypeGuide = ?
    """, (typeguide,))
    r = cur.fetchone()
    return int(r[0]) if r and r[0] is not None else None

def _billnumber_for_invoice(cur, invoice_guide):
    cur.execute("SELECT TOP 1 BillNumber FROM dbo.TBL022 WITH (NOLOCK) WHERE CardGuide = ?", (invoice_guide,))
    r = cur.fetchone()
    return int(r[0]) if r and r[0] is not None else None

def _insert_085_header(cur, *, typeguide, store_guid, invoice_guide, user_guide, notes, total_sum):
    archive_guid = str(uuid.uuid4())
    base_cols = ["CardGuide", "TypeGuide", "InvoiceGuide", "Store", "Notes", "DateValue02", "UserGuide"]
    optional_cols = ["NumberValue", "CardNumber", "NumberValue01"]
    cols085 = base_cols + _table_has_cols(cur, "TBL085", optional_cols)
    placeholders = ", ".join("?" for _ in cols085)
    sql085 = f"INSERT INTO dbo.TBL085 ({', '.join(cols085)}) VALUES ({placeholders});"
    vals085 = [archive_guid, typeguide, invoice_guide, store_guid, notes or "", datetime.now(), user_guide]
    if "NumberValue" in cols085:
        vals085.append(float(total_sum))
    if "CardNumber" in cols085:
        vals085.append(_next_cardnumber(cur, typeguide))
    if "NumberValue01" in cols085:
        vals085.append(_billnumber_for_invoice(cur, invoice_guide))
    cur.execute(sql085, vals085)
    return archive_guid

def _insert_093_lines(cur, archive_guid, items):
    preferred_cols = ["MainGuide", "Item01", "NumberValue", "NumberValue3", "NumberValue2"]
    existing_cols093 = _table_has_cols(cur, "TBL093", preferred_cols)
    need = {"MainGuide", "Item01"}
    if not need.issubset(set(existing_cols093)):
        raise Exception("أعمدة أساسية مفقودة في TBL093 (MainGuide/Item01).")
    qty_col   = "NumberValue"  if "NumberValue"  in existing_cols093 else None
    total_col = "NumberValue3" if "NumberValue3" in existing_cols093 else None
    price_col = "NumberValue2" if "NumberValue2" in existing_cols093 else None
    if not (qty_col and total_col and price_col):
        missing = [n for n, v in [("NumberValue(Qty)", qty_col), ("NumberValue3(Total)", total_col), ("NumberValue2(Price)", price_col)] if v is None]
        raise Exception("أعمدة غير موجودة في TBL093: " + ", ".join(missing))
    sql093 = f"INSERT INTO dbo.TBL093 (MainGuide, Item01, {qty_col}, {total_col}, {price_col}) VALUES (?, ?, ?, ?, ?);"
    for it in items:
        cur.execute(sql093, (archive_guid, it["guid"], float(it["qty"]), float(it["total"]), float(it["price"])))

def save_issue_to_archive_and_post(invoice_guide: str, items: list, user_guide: str, notes: str = "", issue_typeguide: str = None) -> bool:
    """حفظ/ترحيل صرف صيدلية: typeguide ديناميكي إن مرَّرته؛ وإلا نستعمل نافذة الصيدلية الافتراضية عبر ACL."""
    if not items: return False
    cn = get_conn()
    if not cn: return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        # لو لم يُمرّر typeguide، نستخدم أول نافذة صرف من fetch_user_pharmacy_windows؟
        if not issue_typeguide:
            # fallback بسيط: استخدم LatinName مطابقة TypeGuide لو موجودة (قد لا تكون متوفرة)
            pass
        archive_guid = _insert_085_header(
            cur,
            typeguide=issue_typeguide or "FDA98776-52A9-4859-BA5F-EDBE6CED8280",  # fallback
            store_guid=STORE_PHARMACY_GUID,
            invoice_guide=invoice_guide,
            user_guide=user_guide,
            notes=notes,
            total_sum=total_sum
        )
        _insert_093_lines(cur, archive_guid, items)
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception as _e:
            # إن لم توجد SP لا نكسر العملية
            logging.warning("SP_Addpharmacyservices missing or failed: %s", _e)
        cn.commit()
        return True
    except Exception as ex:
        logging.error("save_issue error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

def save_pharm_return(invoice_guide: str, items: list, user_guide: str, notes: str = "مرتجع صيدلية (Flet)", return_typeguide: str = None) -> bool:
    if not items: return False
    cn = get_conn()
    if not cn: return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = _insert_085_header(
            cur,
            typeguide=return_typeguide or "0B612886-F4FA-4ED3-8CA0-5F74BECFB169",  # fallback
            store_guid=STORE_PHARMACY_GUID,
            invoice_guide=invoice_guide,
            user_guide=user_guide,
            notes=notes,
            total_sum=total_sum
        )
        _insert_093_lines(cur, archive_guid, items)
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception as _e:
            logging.warning("SP_Addpharmacyservices missing or failed: %s", _e)
        cn.commit()
        return True
    except Exception as ex:
        logging.error("save_pharm_return error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

# ---------- Voucher Save (Python-side implementation) ----------
def _proc_exists(cur, name: str) -> bool:
    cur.execute("SELECT 1 FROM sys.objects WHERE type='P' AND name = ?", (name,))
    return cur.fetchone() is not None

def save_voucher_py(doc_no: str, doc_date: datetime, type_guide: str, card_guide: str,
                    currency: str, exch_rate: float, notes: str, created_by: str,
                    lines: list):
    """
    حفظ/ترحيل سند مالي بدون TVP (تنفيذ منطقي مماثل للإجراء المخزن).
    كل عنصر داخل lines: dict(AccountGuide, Debit, Credit, LineNotes, CostCenterGuide, ProjectGuide, RefNo)
    """
    if not lines:
        raise Exception("لا توجد أسطر سند.")
    total_debit  = sum(float(l.get("Debit", 0) or 0) for l in lines)
    total_credit = sum(float(l.get("Credit", 0) or 0) for l in lines)
    if round(total_debit, 4) != round(total_credit, 4):
        raise Exception("السند غير متوازن (المدين لا يساوي الدائن).")
    cn = get_conn()
    if not cn: raise Exception("فشل الاتصال بقاعدة البيانات.")
    try:
        cur = cn.cursor()
        # تحققّات
        cur.execute("IF NOT EXISTS (SELECT 1 FROM dbo.TBL009 WITH (READUNCOMMITTED) WHERE CardGuide = ?) SELECT 0 ELSE SELECT 1", (card_guide,))
        if cur.fetchone()[0] != 1: raise Exception("CardGuide غير موجود في TBL009.")
        cur.execute("IF NOT EXISTS (SELECT 1 FROM dbo.TBL038 WITH (READUNCOMMITTED) WHERE TypeGuide = ?) SELECT 0 ELSE SELECT 1", (type_guide,))
        if cur.fetchone()[0] != 1: raise Exception("TypeGuide غير موجود في TBL038.")
        cur.execute("IF EXISTS (SELECT 1 FROM dbo.TBL010 WITH (READUNCOMMITTED) WHERE DocNo = ? AND TypeGuide = ?) SELECT 1 ELSE SELECT 0", (doc_no, type_guide))
        if cur.fetchone()[0] == 1: raise Exception("رقم المستند موجود مسبقًا لنفس النوع.")

        main_guid = str(uuid.uuid4())
        # إدخال الأسطر في TBL010
        line_no = 0
        for l in lines:
            line_no += 1
            cur.execute("""
                INSERT INTO dbo.TBL010
                (MainGuide, LineNo, DocNo, DocDate, TypeGuide, CardGuide, AccountGuide, Debit, Credit,
                 Currency, ExchRate, Notes, LineNotes, CostCenterGuide, ProjectGuide, RefNo, CreatedBy, CreatedAt)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE())
            """, (
                main_guid, line_no, doc_no, doc_date,
                type_guide, card_guide,
                l.get("AccountGuide"), float(l.get("Debit",0) or 0), float(l.get("Credit",0) or 0),
                currency or "EGP", float(exch_rate or 1.0),
                notes, l.get("LineNotes"),
                l.get("CostCenterGuide"), l.get("ProjectGuide"), l.get("RefNo"),
                created_by
            ))

        # الترحيل إلى TBL012
        line_no = 0
        for l in lines:
            line_no += 1
            cur.execute("""
                INSERT INTO dbo.TBL012
                (MainGuide, LineNo, DocDate, TypeGuide, CardGuide, AccountGuide, Debit, Credit,
                 Currency, ExchRate, Notes, CreatedBy, CreatedAt)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE())
            """, (
                main_guid, line_no, doc_date, type_guide, card_guide,
                l.get("AccountGuide"), float(l.get("Debit",0) or 0), float(l.get("Credit",0) or 0),
                currency or "EGP", float(exch_rate or 1.0),
                l.get("LineNotes") or notes, created_by
            ))

        cn.commit()
        return {"Status":"OK", "MainGuide": main_guid, "DocNo": doc_no, "TotalDebit": total_debit, "TotalCredit": total_credit}
    except Exception as ex:
        try: cn.rollback()
        except: pass
        raise
    finally:
        try: cn.close()
        except: pass

def save_voucher(doc_no: str, doc_date: datetime, voucher09: str, type_guide: str, card_guide: str,
                 currency: str, exch_rate: float, notes: str, created_by: str, lines: list):
    """
    يحاول استخدام الإجراء المخزن إن كان موجودًا (TVP)، وإلا fallback إلى التنفيذ البايثوني.
    مبدئيًا ننفّذ النسخة البايثونية لأن TVP عبر pyodbc يحتاج إعداد خاص.
    """
    # Fallback مباشر:
    return save_voucher_py(doc_no, doc_date, type_guide, card_guide, currency, exch_rate, notes, created_by, lines)