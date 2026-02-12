# -*- coding: utf-8 -*-
import pyodbc
import logging
import uuid
from datetime import datetime
from decimal import Decimal

from db_core import CONN_STR, get_conn

# ====== ثوابت مطلوبة (من مشروعك القديم) ======
MAIN_GUID_ADMISSION   = "710B78C2-77FD-4EDE-9879-E32543D28690"  # تذاكر دخول
PHARMACY_GROUPS_MAIN  = "50179C85-D2E4-435E-82E0-61F012321D37"  # جذر مجموعات الصيدلية
TYPEGUID_PHARM_ISSUE  = "FDA98776-52A9-4859-BA5F-EDBE6CED8280"  # TypeGuide صرف
TYPEGUID_PHARM_RETURN = "0B612886-F4FA-4ED3-8CA0-5F74BECFB169"  # TypeGuide مرتجع
STORE_PHARMACY_GUID   = "3E02B874-AB5B-43CA-8496-73ABD9D4AF7F"  # مخزن الصيدلية

# ---------------------------------------------
# اتّصال مختصر
def _cn():
    try:
        return get_conn(CONN_STR)
    except Exception as ex:
        logging.error("DB connect error: %s", ex)
        return None

# ---------------------------------------------
# بحث التذاكر (مرضى داخلي غير مقفلة)
def search_patients(token: str):
    cn = _cn()
    if not cn:
        return []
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

# ---------------------------------------------
def get_project_name_by_t22_id(t22_id: int) -> str:
    cn = _cn()
    if not cn:
        return ""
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
        logging.error("get_project_name_by_t22_id error: %s", ex)
        return ""
    finally:
        try: cn.close()
        except: pass

def get_costcenter_name_by_t22_id(t22_id: int) -> str:
    cn = _cn()
    if not cn:
        return ""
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
        logging.error("get_costcenter_name_by_t22_id error: %s", ex)
        return ""
    finally:
        try: cn.close()
        except: pass

def get_doctor_name_by_t22_id(t22_id: int) -> str:
    cn = _cn()
    if not cn:
        return ""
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
        logging.error("get_doctor_name_by_t22_id error: %s", ex)
        return ""
    finally:
        try: cn.close()
        except: pass

# ---------------------------------------------
# بحث أصناف الصيدلية
def search_items(token: str):
    cn = _cn()
    if not cn:
        return []
    try:
        like = f"%{token}%"
        sql = """
            SELECT TOP 30
                T7.CardGuide,
                COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                CAST(ISNULL(T7.EndUserPrice,0) AS float) AS EndUserPrice
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE
                T7.GroupGuid IN (
                    SELECT CardGuide FROM dbo.TBL006 WITH(NOLOCK) WHERE MainGuide = ?
                )
                AND (
                    (T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                    OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?
                )
            ORDER BY ItemName;
        """
        cur = cn.cursor()
        cur.execute(sql, (PHARMACY_GROUPS_MAIN, like, like, like))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_items error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ---------------------------------------------
# Helpers for 085/093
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

    vals085 = [
        archive_guid,
        typeguide,
        invoice_guide,
        store_guid,
        notes or "",
        datetime.now(),
        user_guide
    ]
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
        raise Exception("أعمدة غير موجودة في TBL093: الكمية/الإجمالي/السعر")

    sql093 = f"""
        INSERT INTO dbo.TBL093 (MainGuide, Item01, {qty_col}, {total_col}, {price_col})
        VALUES (?, ?, ?, ?, ?);
    """
    for it in items:
        cur.execute(sql093, (
            archive_guid,
            it["guid"],
            float(it["qty"]),
            float(it["total"]),
            float(it["price"])
        ))

# ---------------------------------------------
# حفظ صرف/مرتجع عبر 085/093 + استدعاء الإجراء
def save_issue_to_archive_and_post(invoice_guide: str, items: list, user_guide: str, notes: str = "") -> bool:
    if not items:
        return False
    cn = _cn()
    if not cn:
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = _insert_085_header(
            cur,
            typeguide=TYPEGUID_PHARM_ISSUE,
            store_guid=STORE_PHARMACY_GUID,
            invoice_guide=invoice_guide,
            user_guide=user_guide,
            notes=notes,
            total_sum=total_sum
        )
        _insert_093_lines(cur, archive_guid, items)
        # ترحيل خدمات الصيدلية
        cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        cn.commit()
        logging.info("PHARM ISSUE saved: %s", archive_guid)
        return True
    except Exception as ex:
        logging.error("save_issue error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

def save_pharm_return(invoice_guide: str, items: list, user_guide: str, notes: str = "مرتجع صيدلية (Flet)") -> bool:
    if not items:
        return False
    cn = _cn()
    if not cn:
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = _insert_085_header(
            cur,
            typeguide=TYPEGUID_PHARM_RETURN,
            store_guid=STORE_PHARMACY_GUID,
            invoice_guide=invoice_guide,
            user_guide=user_guide,
            notes=notes,
            total_sum=total_sum
        )
        _insert_093_lines(cur, archive_guid, items)
        cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        cn.commit()
        logging.info("PHARM RETURN saved: %s", archive_guid)
        return True
    except Exception as ex:
        logging.error("save_pharm_return error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

# ---------------------------------------------
# تقرير مُلخّص الصرف السابق لنفس التذكرة (لأجل شاشة المرتجع)
def get_issue_lines_summary(invoice_guide: str):
    cn = _cn()
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute(
            """
            ;WITH Issued AS (
                SELECT Q.Item01 AS ItemGuid,
                       CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS IssuedQty,
                       CAST(ISNULL(MAX(Q.NumberValue2),0) AS float) AS Price
                FROM dbo.TBL085 H WITH(NOLOCK)
                JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                GROUP BY Q.Item01
            ),
            Returned AS (
                SELECT Q.Item01 AS ItemGuid,
                       CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS ReturnedQty
                FROM dbo.TBL085 H WITH(NOLOCK)
                JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                GROUP BY Q.Item01
            ),
            LastIssue AS (
                SELECT Q.Item01 AS ItemGuid,
                       H.CardNumber,
                       H.DateValue02 AS IssueDate,
                       ROW_NUMBER() OVER (PARTITION BY Q.Item01 ORDER BY H.CardNumber DESC) AS rn
                FROM dbo.TBL085 H WITH(NOLOCK)
                JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
            )
            SELECT T7.CardGuide,
                   COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                   CAST(ISNULL(I.Price,0) AS float) AS Price,
                   CAST(ISNULL(I.IssuedQty,0) AS float) AS IssuedQty,
                   CAST(ISNULL(R.ReturnedQty,0) AS float) AS PrevReturnedQty,
                   LI.CardNumber AS LastIssueCardNo,
                   LI.IssueDate AS LastIssueDate
            FROM Issued I
            LEFT JOIN Returned R ON R.ItemGuid = I.ItemGuid
            LEFT JOIN LastIssue LI ON LI.ItemGuid = I.ItemGuid AND LI.rn = 1
            LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = I.ItemGuid
            ORDER BY ItemName;
            """,
            (invoice_guide, TYPEGUID_PHARM_ISSUE,
             invoice_guide, TYPEGUID_PHARM_RETURN,
             invoice_guide, TYPEGUID_PHARM_ISSUE)
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("get_issue_lines_summary error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass
