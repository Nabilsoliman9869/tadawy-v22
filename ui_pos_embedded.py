# -*- coding: utf-8 -*-
"""
POS Tab with robust Print Button (3 fallbacks):
1) printing.py -> open_print_dialog(page, invoice_data) if available
2) Inline Flet preview dialog (and its "Print" button triggers actual print)
3) HTML print via data: URL (web) or temp file (desktop)

Works with old/new Flet namespaces (Colors/Icons vs colors/icons).
Tested with: Python 3.8+, Flet 0.20+
"""

import re
import uuid
import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

import os
import tempfile
import webbrowser
import html
import base64

import flet as ft
import pyodbc  # احتياطيًا للبيئة

from db_core import get_conn
from config import CONN_STR

# ------------------------------------------------------------
# إعدادات عامة + Logging
# ------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
def _log(msg: str):
    logging.info(f"[POS-PRINT] {msg}")

# اجعل ft.colors/ft.icons موجودين حتى لو المكتبة القديمة تستخدم Colors/Icons
if hasattr(ft, "Colors") and not hasattr(ft, "colors"):
    ft.colors = ft.Colors
if hasattr(ft, "Icons") and not hasattr(ft, "icons"):
    ft.icons = ft.Icons

# ------------------------------------------------------------
# أرقام وثوابت
# ------------------------------------------------------------
DIRECT_PRINT_ON_CLICK = True  # True: طباعة مباشرة بـ HTML fallback / False: حوار + printing.py إن توفر

Q2 = Decimal("0.01")
def q2(x: Decimal) -> Decimal:
    return Decimal(str(x)).quantize(Q2, rounding=ROUND_HALF_UP)

def dm(s) -> Decimal:
    try:
        return q2(Decimal(str(s)))
    except:
        return Decimal("0.00")

PCT_STEP = Decimal("0.1")
def _fmt_pct(v) -> str:
    s = str(v)
    return s.rstrip("0").rstrip(".")

def _parse_pct(val) -> Decimal:
    s = str(val or "").strip().replace(",", ".")
    if s == "":
        return Decimal("0.0")
    try:
        v = Decimal(s)
    except:
        v = Decimal("0.0")
    if v < 0:
        v = Decimal("0.0")
    if v > 100:
        v = Decimal("100.0")
    return v.quantize(PCT_STEP, rounding=ROUND_HALF_UP)

# كاش أعمدة
_TABLE_COLS_CACHE = {}

# أكواد طرق الدفع وحساب المطالبات
PAY_METHOD_CODES = {
    "CASH_MAIN":   "100201008",
    "CASH_SUB":    "1002001005",
    "Fawry":       "1002001004",
    "InstaPay":    "1002001006",
    "BankTrans":   "1002001007",
    "Visa":        "1002001003",
}
CLAIMS_CODE = "1002019"

# ------------------------------------------------------------
# أدوات عامة لقراءة قاعدة البيانات
# ------------------------------------------------------------
GUID_RE = re.compile(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}")

def _is_guid(s: str) -> bool:
    if not s:
        return False
    return bool(re.match(r"^[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}$", str(s).strip()))

def _extract_guid(s: str) -> str:
    if not s:
        return ""
    m = re.search(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}", str(s))
    return m.group(0) if m else ""

def _table_cols(cn, table):
    key = str(table).lower().strip()
    if key in _TABLE_COLS_CACHE:
        return _TABLE_COLS_CACHE[key]
    cur = cn.cursor()
    cur.execute("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", (f"dbo.{table}",))
    m = {r[0].lower(): r[0] for r in cur.fetchall()}
    _TABLE_COLS_CACHE[key] = m
    return m

def _pick(cols_map, *cands):
    for c in cands:
        if c and c.lower() in cols_map:
            return cols_map[c.lower()]
    return None

def _find_like(cols_map, endswith_token):
    token = endswith_token.lower()
    for k, v in cols_map.items():
        if k.endswith(token):
            return v
    return None

def _find_contains(cols_map, token):
    token = token.lower()
    for k, v in cols_map.items():
        if token in k:
            return v
    return None

def fetch_projects(cn):
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP 300
               CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(ProjectName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL049 WITH (NOLOCK)
        ORDER BY N
    """)
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def fetch_projects_by_ids(cn, ids):
    if not ids: return []
    ph = ",".join("?" * len(ids))
    cur = cn.cursor()
    cur.execute(f"""
        SELECT CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(ProjectName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL049 WITH (NOLOCK)
        WHERE CardGuide IN ({ph})
        ORDER BY N
    """, tuple(ids))
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def fetch_costcenters(cn):
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP 300
               CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(CostCenter, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL005 WITH (NOLOCK)
        ORDER BY N
    """)
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def fetch_costcenters_by_ids(cn, ids):
    if not ids: return []
    ph = ",".join("?" * len(ids))
    cur = cn.cursor()
    cur.execute(f"""
        SELECT CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(CostCenter, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL005 WITH (NOLOCK)
        WHERE CardGuide IN ({ph})
        ORDER BY N
    """, tuple(ids))
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def fetch_currencies(cn):
    cur = cn.cursor()
    cur.execute("""
        SELECT
            CAST(CardGuide AS nvarchar(36)) AS Id,
            COALESCE(CurrencyName, CurrencyShortcut, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL001 WITH (NOLOCK)
        ORDER BY N
    """)
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def get_currency_egp(cn):
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP 1 CAST(CardGuide AS nvarchar(36)) AS Id
        FROM dbo.TBL001 WITH (NOLOCK)
        WHERE UPPER(ISNULL(CurrencyShortcut,'')) = 'EGP'
           OR UPPER(ISNULL(CurrencyName,'')) LIKE '%EGP%'
           OR CurrencyName LIKE N'%جنيه%'
        ORDER BY CurrencyName
    """)
    r = cur.fetchone()
    if r and r[0]:
        return str(r[0])
    cur.execute("SELECT TOP 1 CAST(CardGuide AS nvarchar(36)) FROM dbo.TBL001 WITH (NOLOCK)")
    r = cur.fetchone()
    return str(r[0]) if r and r[0] else None

def search_patients(cn, q, limit=40):
    like = f"%{q}%"
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP (?)
            CAST(CardGuide AS nvarchar(36)) AS Id,
            COALESCE(AgentName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N,
            CAST(ISNULL(AccountID, '00000000-0000-0000-0000-000000000000') AS nvarchar(36)) AS Acc
        FROM dbo.TBL016 WITH (NOLOCK)
        WHERE (AgentName LIKE ? OR LatinName LIKE ? OR ISNULL(CardNumber,'') LIKE ?)
        ORDER BY N
    """, (int(limit), like, like, like))
    return [(str(r.Id), str(getattr(r, "N", "") or ""), str(getattr(r, "Acc", "") or "")) for r in cur.fetchall()]

def search_items(cn, q, limit=80):
    q = (q or "").strip()
    if not q:
        return []
    like = f"%{q}%"
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP (? )
            CAST(T7.CardGuide AS nvarchar(36)) AS ProductGuide,
            COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(36))) AS N,
            CAST(ISNULL(T7.Barcode,'') AS nvarchar(60)) AS BC,
            CASE 
              WHEN ISNULL(T7.Barcode,'') = ? THEN 0
              WHEN T7.ProductName LIKE ? OR T7.LatinName LIKE ? THEN 1
              ELSE 2
            END AS RankScore
        FROM dbo.TBL007 T7 WITH (NOLOCK)
        WHERE (T7.ProductName LIKE ? OR T7.LatinName LIKE ? OR ISNULL(T7.Barcode,'') LIKE ?)
        ORDER BY RankScore, N
    """, (int(limit), q, like, like, like, like, like))
    out = []
    for r in cur.fetchall():
        nm = str(getattr(r, 'N', '') or '')
        bc = str(getattr(r, 'BC', '') or '')
        disp = nm if not bc or bc.strip().lower() == nm.strip().lower() else f"{nm} [{bc}]"
        out.append((str(r.ProductGuide), disp))
    return out

def get_price_for_project_item(cn, project_guid, product_guid) -> Decimal:
    cur = cn.cursor()
    if project_guid and product_guid:
        cur.execute("""
            SELECT TOP 1 NumberValue02
            FROM dbo.TBL092 WITH (NOLOCK)
            WHERE AgentGuide = ? AND ItemGuide01 = ?
        """, (project_guid, product_guid))
        r = cur.fetchone()
        if r and r[0] is not None:
            return q2(Decimal(str(r[0])))
    cur.execute("SELECT CAST(ISNULL(EndUserPrice,0) AS float) FROM dbo.TBL007 WITH (NOLOCK) WHERE CardGuide = ?",
                (product_guid,))
    r = cur.fetchone()
    return q2(Decimal(str(r[0] or 0))) if r else Decimal("0.00")

def get_patient_account(cn, patient_guid):
    cur = cn.cursor()
    cur.execute("SELECT CAST(ISNULL(AccountID,'') AS nvarchar(36)) FROM dbo.TBL016 WITH (NOLOCK) WHERE CardGuide = ?",
                (patient_guid,))
    r = cur.fetchone()
    return (str(r[0]) if r and r[0] else None)

def account_guid_by_code(cn, code_text: str):
    cols = _table_cols(cn, "TBL004")
    id_col = _pick(cols, "CardGuide", "Guid", "ID")
    if not id_col:
        return None
    cand = [c for c in ("AccountCode", "AccountID", "Code", "CardCode") if c.lower() in cols]
    if not cand:
        return None
    where = " OR ".join([f"{cols[c.lower()]} = ?" for c in cand])
    cur = cn.cursor()
    cur.execute(
        f"SELECT TOP 1 CAST({id_col} AS nvarchar(36)) FROM dbo.TBL004 WITH (NOLOCK) WHERE {where}",
        tuple([code_text] * len(cand))
    )
    r = cur.fetchone()
    return (str(r[0]) if r and r[0] else None)

def _normalize_account_guid(cn, acc_raw: str):
    if not acc_raw:
        return None
    s = str(acc_raw).strip()
    if _is_guid(s):
        return s
    try:
        return account_guid_by_code(cn, s)
    except:
        return None

def get_revenue_account_for_product(cn, product_guid):
    s = str(product_guid or "").strip()
    if not _is_guid(s):
        return None
    cur = cn.cursor()
    cur.execute("""
        SELECT GroupGuid
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE CardGuide = ?
    """, (s,))
    r = cur.fetchone()
    if not r:
        return None
    group_guid = (str(r[0]) if r[0] is not None else "").strip()
    if not _is_guid(group_guid):
        return None
    cur.execute("""
        SELECT TOP 1 ISNULL(Income_Group_Account, '') 
        FROM dbo.TBL006 WITH (NOLOCK)
        WHERE CardGuide = ?
    """, (group_guid,))
    r2 = cur.fetchone()
    acc_raw = (str(r2[0]) if r2 and r2[0] is not None else "").strip()
    return _normalize_account_guid(cn, acc_raw)

# ------------------------------------------------------------
# صلاحيات من TBL125
# ------------------------------------------------------------
def _extract_guid_list(txt: str) -> List[str]:
    vals = GUID_RE.findall(str(txt or ""))
    seen, out = set(), []
    for v in vals:
        v = v.strip()
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out

def _col_exists(cn, table: str, col: str) -> bool:
    cur = cn.cursor()
    cur.execute("SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(?) AND name = ?",
                (f"dbo.{table}", col))
    return cur.fetchone() is not None

def _read_text_from_tbl125(cn, user_guide: str, col: str) -> str:
    ug = _extract_guid(user_guide)
    if not ug or not _col_exists(cn, "TBL125", col):
        return ""
    cur = cn.cursor()
    cur.execute(f"""
        SELECT CONVERT(nvarchar(max), {col})
        FROM dbo.TBL125 WITH (NOLOCK)
        WHERE MainGuide = TRY_CONVERT(uniqueidentifier, ?)
    """, (ug,))
    vals = []
    for r in cur.fetchall():
        v = (r[0] or "").strip()
        if v:
            vals.append(v)
    return "\n".join(vals)

def fetch_allowed_project_ids(cn, user_guide: str) -> List[str]:
    for col in ("Pojects", "Projects", "Project_group", "Projects_group"):
        txt = _read_text_from_tbl125(cn, user_guide, col)
        ids = _extract_guid_list(txt)
        if ids:
            return ids
    return []

def fetch_allowed_costcenter_ids(cn, user_guide: str) -> List[str]:
    for col in ("CostCenters", "CostCenter_group", "Cost_Center_Group"):
        txt = _read_text_from_tbl125(cn, user_guide, col)
        ids = _extract_guid_list(txt)
        if ids:
            return ids
    single = _read_text_from_tbl125(cn, user_guide, "MainCostCenter")
    g = _extract_guid(single)
    return [g] if g else []

def fetch_allowed_store_ids(cn, user_guide: str) -> List[str]:
    for col in ("Store_group", "Warehouse_group", "Stores", "Warehouses"):
        txt = _read_text_from_tbl125(cn, user_guide, col)
        ids = _extract_guid_list(txt)
        if ids:
            return ids
    return []

# ------------------------------------------------------------
# المخازن (TBL008)
# ------------------------------------------------------------
def fetch_stores_by_ids(cn, store_ids):
    if not store_ids: return []
    ph = ",".join("?" * len(store_ids))
    cur = cn.cursor()
    cur.execute(f"""
        SELECT CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(WarehouseName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL008 WITH (NOLOCK)
        WHERE CardGuide IN ({ph})
        ORDER BY N
    """, tuple(store_ids))
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def fetch_all_stores(cn, limit=200):
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP ({int(limit)})
               CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(WarehouseName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL008 WITH (NOLOCK)
        ORDER BY N
    """)
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

# ------------------------------------------------------------
# نمط الفاتورة (MainGuide) للمستخدم
# ------------------------------------------------------------
def get_pos_kind_for_user(cn, user_guide: str):
    ug = _extract_guid(user_guide)
    if not ug:
        return None
    cur = cn.cursor()
    try:
        cur.execute("""
            SELECT TOP 1 CAST(Bill_kind AS nvarchar(36)) AS BK
            FROM dbo.TBL125 WITH (NOLOCK)
            WHERE MainGuide = TRY_CONVERT(uniqueidentifier, ?)
              AND Bill_kind IS NOT NULL
              AND UPPER(LTRIM(RTRIM(CONVERT(varchar(100), Role)))) LIKE 'RECP%'
        """, (ug,))
        r = cur.fetchone()
        if r and getattr(r, "BK", None) and _is_guid(r.BK):
            return str(r.BK)
    except Exception as ex:
        logging.warning("get_pos_kind_for_user (from TBL125) failed: %s", ex)

    cols020 = _table_cols(cn, "TBL020")
    id_col  = _pick(cols020, "CardGuide", "ID", "Guid")
    name_col= _pick(cols020, "DocumentName", "VoucherName", "LatinName", "BillName", "Name", "ArabicName")
    if id_col:
        try:
            if name_col:
                cur.execute(f"""
                    SELECT TOP 1 CAST({id_col} AS nvarchar(36)) AS G
                    FROM dbo.TBL020 WITH (NOLOCK)
                    WHERE {name_col} LIKE '%POS%' OR {name_col} LIKE N'%نقطة%'
                    ORDER BY {id_col}
                """)
                r = cur.fetchone()
                if r and r.G and _is_guid(r.G):
                    return str(r.G)
            cur.execute(f"SELECT TOP 1 CAST({id_col} AS nvarchar(36)) AS G FROM dbo.TBL020 WITH (NOLOCK) ORDER BY {id_col}")
            r = cur.fetchone()
            if r and r.G and _is_guid(r.G):
                return str(r.G)
        except Exception as ex:
            logging.warning("get_pos_kind_for_user fallback TBL020 failed: %s", ex)
    return None

# ------------------------------------------------------------
# ترقيم سند القيد (tbl011)
# ------------------------------------------------------------
def _next_entry_number(cn) -> int:
    cur = cn.cursor()
    cur.execute("SELECT ISNULL(MAX(EntryNumber),0)+1 FROM dbo.TBL011 WITH (UPDLOCK, HOLDLOCK)")
    r = cur.fetchone()
    return int(r[0] or 1)

# ------------------------------------------------------------
# TVP + SP الإدراج (القيد المحاسبي)
# ------------------------------------------------------------
def _get_tvp_cols_map(cn, tvp_name="AccountingEntryDetailsType"):
    q = """
    SELECT c.name
    FROM sys.table_types tt
    JOIN sys.columns c
      ON c.object_id = tt.type_table_object_id
    WHERE tt.name = ?
    ORDER BY c.column_id
    """
    cur = cn.cursor()
    cur.execute(q, (tvp_name,))
    cols = [row[0] for row in cur.fetchall()]
    mapping = {name.lower(): name for name in cols}
    logging.warning("TVP(%s) columns = %s", tvp_name, cols)
    return mapping, cols

def call_sp_insert_entry(cn, entry_date, currency_guid, bill_guid, notes, by_user_guid, details_rows, entry_number=None):
    if entry_number is None:
        cur0 = cn.cursor()
        cur0.execute("SELECT ISNULL(MAX(EntryNumber),0)+1 FROM dbo.TBL011 WITH (UPDLOCK, HOLDLOCK)")
        entry_number = int(cur0.fetchone()[0] or 1)

    tvp_mapping, tvp_cols = _get_tvp_cols_map(cn, "AccountingEntryDetailsType")
    tvp_map = tvp_mapping

    def pick(*cands):
        for c in cands:
            if c and c.lower() in tvp_map:
                return tvp_map[c.lower()]
        return None

    col_acc    = pick("AccountGuide", "AccountID", "Account")
    col_curr   = pick("CurrencyGuide", "Currency")
    col_debit  = pick("Debit", "Dr")
    col_credit = pick("Credit", "Cr")
    col_drate  = pick("DebitRate", "DrRate")
    col_crate  = pick("CreditRate", "CrRate")
    col_contra = pick("ContraAccount", "Contra")
    col_cc     = pick("CostCenter", "CC")
    col_item   = pick("ItemGuide", "ProductGuide")
    col_desc   = pick("Description", "Desc")
    col_proj   = pick("Project", "ProjectGuide")
    col_branch = pick("Branch", "BranchGuide")
    col_note2  = pick("EntryDetailsNotes2", "DetailsNotes2", "Note2", "Notes2")

    must = [col_acc, col_debit, col_credit, col_drate, col_crate]
    if not all(must):
        raise RuntimeError("TVP لا يحتوي AccountGuide/Debit/Credit/DebitRate/CreditRate كما هو متوقع.")

    from decimal import Decimal as _D
    norm = []
    for r in (details_rows or []):
        try: dr = _D(str(r.get("Debit")))  if r.get("Debit")  not in (None, "", 0, 0.0, "0", "0.0") else _D("0")
        except: dr = _D("0")
        try: cr = _D(str(r.get("Credit"))) if r.get("Credit") not in (None, "", 0, 0.0, "0", "0.0") else _D("0")
        except: cr = _D("0")

        if dr > 0 and cr > 0:
            raise ValueError(f"سطر قيد غير صالح: مدين ودائن معًا (Dr={dr}, Cr={cr}).")
        if dr == 0 and cr == 0:
            continue

        if dr > 0: cr = _D("0")
        else:      dr = _D("0")

        dr = _D(str(q2(dr)))
        cr = _D(str(q2(cr)))

        norm.append({
            "AccountGuide": r.get("AccountGuide"),
            "CurrencyGuide": currency_guid,
            "Debit": float(dr), "Credit": float(cr),
            "DebitRate": float(dr), "CreditRate": float(cr),
            "ContraAccount": r.get("ContraAccount"),
            "CostCenter": r.get("CostCenter"),
            "ItemGuide": r.get("ItemGuide"),
            "Description": r.get("Description"),
            "Project": r.get("Project"),
            "Branch": r.get("Branch"),
            "EntryDetailsNotes2": r.get("Description"),
        })

    if not norm:
        raise ValueError("لا توجد سطور قيد صالحة.")

    name_to_value = lambda row: {
        col_acc:    row["AccountGuide"],
        col_curr:   row["CurrencyGuide"] if col_curr else None,
        col_debit:  row["Debit"],
        col_credit: row["Credit"],
        col_drate:  row["DebitRate"],
        col_crate:  row["CreditRate"],
        col_contra: row.get("ContraAccount") if col_contra else None,
        col_cc:     row.get("CostCenter")    if col_cc else None,
        col_item:   row.get("ItemGuide")     if col_item else None,
        col_desc:   row.get("Description")   if col_desc else None,
        col_proj:   row.get("Project")       if col_proj else None,
        col_branch: row.get("Branch")        if col_branch else None,
        col_note2:  row.get("EntryDetailsNotes2") if col_note2 else None,
    }

    allowed = {c for c in [
        col_acc, col_curr, col_debit, col_credit, col_drate, col_crate,
        col_contra, col_cc, col_item, col_desc, col_proj, col_branch, col_note2
    ] if c}
    col_list = [c for c in tvp_cols if c in allowed]

    rows_sql, params = [], []
    for r in norm:
        vals_map = name_to_value(r)
        vals = [vals_map[c] for c in col_list]
        rows_sql.append("(" + ",".join(["?"] * len(col_list)) + ")")
        params.extend(vals)

    logging.warning("TVP INSERT COLS ORDER -> %s", col_list)

    sql_head = "DECLARE @d dbo.AccountingEntryDetailsType;\n"
    sql_ins  = f"INSERT INTO @d ({', '.join(col_list)}) VALUES {', '.join(rows_sql)};\n"
    sql_exec = """
DECLARE @outGuide UNIQUEIDENTIFIER, @outNo INT;
EXEC dbo.sp_InsertAccountingEntry
     @EntryNumber = ?,
     @EntryDate = ?,
     @CurrencyGuide = ?,
     @BillGuide = ?,
     @Notes = ?,
     @ByUser = ?,
     @ByGroup = NULL,
     @EntryDetails = @d,
     @OutEntryGuide = @outGuide OUTPUT,
     @OutEntryNumber = @outNo OUTPUT;
SELECT @outGuide AS OutGuide, @outNo AS OutNo;
"""
    all_sql = sql_head + sql_ins + sql_exec
    params += [int(entry_number), entry_date, currency_guid, bill_guid, notes, by_user_guid]

    cur = cn.cursor()
    cur.execute(all_sql, params)

    row = None
    while True:
        if cur.description is not None:
            row = cur.fetchone()
            break
        if not cur.nextset():
            break

    try:
        cur.close()
    except:
        pass

    if not row:
        return (None, None)
    return (str(row[0]) if row[0] else None, int(row[1]) if row[1] is not None else None)

# ------------------------------------------------------------
# طباعة: حوار Flet + HTML fallback + optional printing.py
# ------------------------------------------------------------
_GLOBAL_PAGE: Optional[ft.Page] = None  # Python 3.8 compatible typing
def _set_global_page(p: ft.Page):
    global _GLOBAL_PAGE
    _GLOBAL_PAGE = p

# حاول استخدام printing.py إن وجد
try:
    from printing import open_print_dialog as _open_print_dialog
except Exception as __e:
    logging.warning("printing.open_print_dialog not available: %s", __e)
    _open_print_dialog = None

def _fmt_money(x):
    try:
        return f"{Decimal(str(x)):.2f}"
    except:
        return "0.00"

class _InlineInvoiceDialog:
    """معاينة بسيطة داخل Flet، زر الطباعة يستدعي fallback HTML فعليًا."""
    def __init__(self, page, invoice_data, on_print=None):
        self.page = page
        self.data = invoice_data
        self.on_print = on_print
        self.dialog = None

    def create(self):
        _log("إنشاء حوار معاينة الفاتورة")
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.icons.RECEIPT_LONG, color=ft.colors.BLUE_700, size=22),
                ft.Text("طباعة الفاتورة", size=18, weight=ft.FontWeight.BOLD, color=ft.colors.BLUE_900),
            ]),
            content=ft.Container(
                width=820, height=600, bgcolor=ft.colors.WHITE, padding=14,
                content=self._content()
            ),
            actions=[
                ft.TextButton("إغلاق", icon=ft.icons.CLOSE,
                              style=ft.ButtonStyle(color=ft.colors.RED_700),
                              on_click=lambda e: self._close()),
                ft.FilledButton("طباعة", icon=ft.icons.PRINT,
                                style=ft.ButtonStyle(bgcolor=ft.colors.BLUE_600, color=ft.colors.WHITE),
                                on_click=lambda e: self._print()),
            ],
            actions_alignment=ft.MainAxisAlignment.END
        )
        return self.dialog

    def _close(self):
        if self.dialog:
            self.dialog.open = False
            self.page.update()
            _log("تم إغلاق حوار الطباعة")

    def _print(self):
        _log("نقر زر الطباعة في الحوار")
        ok = False
        if callable(self.on_print):
            try:
                ok = bool(self.on_print(self.data))
                _log(f"نجاح on_print: {ok}")
            except Exception as ex:
                logging.exception("inline on_print failed: %s", ex)
                _log(f"فشل on_print: {ex}")
        msg = "تم فتح نموذج الطباعة." if ok else "تعذر فتح الطباعة."
        self.page.snack_bar = ft.SnackBar(
            content=ft.Row([
                ft.Icon(ft.icons.CHECK_CIRCLE if ok else ft.icons.ERROR,
                        color=ft.colors.GREEN_500 if ok else ft.colors.RED_400),
                ft.Text(msg)
            ]),
            bgcolor=ft.colors.GREEN_600 if ok else ft.colors.RED_600
        )
        self.page.snack_bar.open = True
        self.page.update()
        self._close()

    def _content(self):
        d = self.data or {}
        items = d.get("items") or []
        totals = d.get("totals") or {}
        pays = d.get("payments") or {}

        header = ft.Container(
            padding=8,
            content=ft.Row([
                ft.Column([
                    ft.Text("فاتورة خدمات", size=20, weight=ft.FontWeight.BOLD, color=ft.colors.BLUE_900),
                    ft.Text(d.get("date",""), size=12, color=ft.colors.GREY_700),
                    ft.Text(f"رقم: {d.get('invoice_number','—')}", size=12, color=ft.colors.GREY_700),
                ], expand=True),
                ft.Container(
                    padding=8, bgcolor=ft.colors.BLUE_50, border_radius=8,
                    content=ft.Column(spacing=2, controls=[
                        ft.Row([ft.Text("المريض:", weight=ft.FontWeight.BOLD), ft.Text(d.get("patient_name",""))]),
                        ft.Row([ft.Text("الهاتف:", weight=ft.FontWeight.BOLD), ft.Text(d.get("patient_phone",""))]),
                        ft.Row([ft.Text("الجهة:",  weight=ft.FontWeight.BOLD), ft.Text(d.get("project_name",""))]),
                        ft.Row([ft.Text("الطبيب:", weight=ft.FontWeight.BOLD), ft.Text(d.get("doctor_name",""))]),
                    ])
                ),
            ])
        )

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("م", weight=ft.FontWeight.BOLD)),
                ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
                ft.DataColumn(ft.Text("الكمية"), numeric=True),
                ft.DataColumn(ft.Text("السعر"), numeric=True),
                ft.DataColumn(ft.Text("التحمل %"), numeric=True),
                ft.DataColumn(ft.Text("المريض"), numeric=True),
                ft.DataColumn(ft.Text("الجهة"), numeric=True),
                ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
            ],
            rows=[]
        )
        for i, it in enumerate(items, 1):
            table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(i))),
                    ft.DataCell(ft.Text(str(it.get("name","")))),
                    ft.DataCell(ft.Text(_fmt_money(it.get("qty",0)))),
                    ft.DataCell(ft.Text(_fmt_money(it.get("price",0)))),
                    ft.DataCell(ft.Text(f"{_fmt_money(it.get('share_pct',0))}%")),
                    ft.DataCell(ft.Text(_fmt_money(it.get("patient_amt",0)))),
                    ft.DataCell(ft.Text(_fmt_money(it.get("ins_amt",0)))),
                    ft.DataCell(ft.Text(_fmt_money(it.get("total",0)))),
                ])
            )

        totals_view = ft.Row([
            ft.Expanded(child=ft.Card(content=ft.Container(
                padding=12,
                content=ft.Column(spacing=6, controls=[
                    ft.Text("المجاميع", size=16, weight=ft.FontWeight.BOLD, color=ft.colors.BLUE_800),
                    ft.Divider(),
                    ft.Row([ft.Text("الإجمالي:", expand=True), ft.Text(_fmt_money(totals.get("gross",0)), weight=ft.FontWeight.BOLD)]),
                    ft.Row([ft.Text("نصيب المريض:", expand=True), ft.Text(_fmt_money(totals.get("patient",0)), weight=ft.FontWeight.BOLD, color=ft.colors.BLUE_700)]),
                    ft.Row([ft.Text("نصيب الجهة:", expand=True), ft.Text(_fmt_money(totals.get("ins",0)), weight=ft.FontWeight.BOLD, color=ft.colors.GREEN_700)]),
                ])
            ))),
            ft.Expanded(child=ft.Card(content=ft.Container(
                padding=12,
                content=ft.Column(spacing=6, controls=[
                    ft.Text("التحصيل", size=16, weight=ft.FontWeight.BOLD, color=ft.colors.GREEN_800),
                    ft.Divider(),
                    *[ft.Row([ft.Text(f"{k}:", expand=True), ft.Text(_fmt_money(v))]) for k, v in pays.items() if v and Decimal(str(v))>0],
                    ft.Divider(),
                    ft.Row([ft.Text("المجموع المدفوع:", expand=True, weight=ft.FontWeight.BOLD),
                            ft.Text(_fmt_money(sum(Decimal(str(v)) for v in pays.values()) if pays else 0), weight=ft.FontWeight.BOLD, color=ft.colors.GREEN_700)]),
                ])
            ))),
        ])

        signs = ft.Row(alignment=ft.MainAxisAlignment.SPACE_AROUND, controls=[
            ft.Column([ft.Text("_"*20), ft.Text("توقيع المحصل", size=12, color=ft.colors.GREY_600)],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=True),
            ft.Column([ft.Text("_"*20), ft.Text("توقيع المريض", size=12, color=ft.colors.GREY_600)],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=True),
            ft.Column([ft.Text("_"*20), ft.Text("ختم العيادة", size=12, color=ft.colors.GREY_600)],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=True),
        ])

        return ft.Column(scroll=ft.ScrollMode.ADAPTIVE, controls=[
            header,
            ft.Divider(height=2, color=ft.colors.BLUE_GREY_100),
            ft.Card(content=ft.Container(padding=8, content=table)),
            totals_view,
            ft.Container(margin=ft.margin.only(top=10), content=signs)
        ])

def open_print_dialog_inline(page: ft.Page, invoice_data: dict, on_print=None):
    """فتح حوار معاينة الفاتورة داخل Flet."""
    _log("محاولة فتح حوار الطباعة الداخلي")
    if not hasattr(page, "dialog"):
        _log("الصفحة لا تدعم الحوارات (page.dialog غير موجود)")
        raise AttributeError("Page does not support dialogs")
    dlg = _InlineInvoiceDialog(page, invoice_data, on_print=on_print).create()
    page.dialog = dlg
    dlg.open = True
    page.update()
    _log("تم فتح حوار الطباعة بنجاح")

def _fallback_html_print(inv) -> bool:
    """HTML fallback: data: URL للويب أو ملف مؤقت لسطح المكتب."""
    try:
        _log("بدء طباعة HTML احتياطية")
        rows = inv.get('items') or []

        def _fmt(n):
            try:
                return f"{float(n):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
            except:
                return "0,00"

        trs = []
        for i, r in enumerate(rows, 1):
            name = html.escape(str(r.get('name','')))
            qty  = _fmt(r.get('qty',0))
            price= _fmt(r.get('price',0))
            pct  = _fmt(r.get('share_pct',0))
            pat  = _fmt(r.get('patient_amt',0))
            ins  = _fmt(r.get('ins_amt',0))
            tot  = _fmt(r.get('total',0))
            trs.append(
                "<tr>"
                f"<td>{i}</td><td>{name}</td><td>{qty}</td><td>{price}</td>"
                f"<td>{pct}%</td><td>{pat}</td><td>{ins}</td><td>{tot}</td>"
                "</tr>"
            )

        T = inv.get('totals', {})
        PAYS = inv.get('payments', {})
        paid_total = sum([float(v) for v in PAYS.values()]) if PAYS else 0.0

        template = """<!doctype html>
<html lang="ar" dir="rtl"><meta charset="utf-8">
<title>فاتورة</title>
<style>
  body { font-family: Arial; font-size: 12px; color: #143a52; }
  h3 { color: #0a58a5; }
  table { width: 100%; border-collapse: collapse; }
  th, td { border: 1px solid #ccc; padding: 4px; text-align: center; }
  thead th { background: #e8f3ff; color: #1e40af; }
  .totals { margin-top: 8px; display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 4px; }
  .box { border: 1px solid #ccc; padding: 6px; border-radius: 4px; background: #f8fafc; }
  .print { position: fixed; left: 10px; top: 10px; background: #0ea5e9; color: #fff; border: 0; padding: 6px 10px; border-radius: 4px; }
</style>
<body>
<button class="print" onclick="window.print()">🖨️ طباعة</button>
<h3>فاتورة</h3>
<div>المريض: __PN__ — الجهة: __PRJ__ — الطبيب: __DOC__</div>
<div>التاريخ: __DATE__ — رقم: __INVNO__</div>
<hr>
<table>
  <thead><tr>
    <th>#</th><th>الصنف</th><th>كمية</th><th>سعر</th><th>تحمل%</th><th>المريض</th><th>الجهة</th><th>الإجمالي</th>
  </tr></thead>
  <tbody>
    __ROWS__
  </tbody>
</table>
<div class="totals">
  <div class="box">الإجمالي: <span>__TGROSS__</span></div>
  <div class="box">نصيب المريض: <span>__TPAT__</span></div>
  <div class="box">نصيب الجهة: <span>__TINS__</span></div>
  <div class="box">المحصّل: <span>__PAID__</span></div>
</div>
<script>
  window.addEventListener('load', function(){setTimeout(function(){try{window.print();}catch(e){}}, 300);});
</script>
</body></html>"""

        html_doc = (
            template
            .replace("__PN__",   html.escape(inv.get('patient_name','')))
            .replace("__PRJ__",  html.escape(inv.get('project_name','')))
            .replace("__DOC__",  html.escape(inv.get('doctor_name','')))
            .replace("__DATE__", html.escape(inv.get('date','')))
            .replace("__INVNO__",html.escape(str(inv.get('invoice_number',''))))
            .replace("__ROWS__", "".join(trs))
            .replace("__TGROSS__", _fmt(T.get('gross', 0)))
            .replace("__TPAT__",   _fmt(T.get('patient', 0)))
            .replace("__TINS__",   _fmt(T.get('ins', 0)))
            .replace("__PAID__",   _fmt(paid_total))
        )

        if _GLOBAL_PAGE is not None:
            try:
                data_b64 = base64.b64encode(html_doc.encode("utf-8")).decode("ascii")
                _GLOBAL_PAGE.launch_url(f"data:text/html;base64,{data_b64}")
                _log("تم فتح الطباعة عبر data URL")
                return True
            except Exception as ex:
                _log(f"فشل فتح data URL: {ex}")

        # Desktop: ملف مؤقت
        try:
            tmp = os.path.join(tempfile.gettempdir(), f"inv_{uuid.uuid4().hex}.html")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(html_doc)
            webbrowser.open_new_tab(f"file:///{tmp.replace(os.sep,'/')}")
            _log(f"تم فتح ملف HTML مؤقت: {tmp}")
            return True
        except Exception as ex:
            logging.exception("Fallback HTML file open failed: %s", ex)
            _log(f"فشل فتح ملف HTML: {ex}")
            return False

    except Exception as ex:
        logging.exception("Fallback HTML print failed: %s", ex)
        _log(f"فشل طباعة HTML: {ex}")
        return False

# ------------------------------------------------------------
# واجهة POS
# ------------------------------------------------------------
def make_pos_tab(page: ft.Page, current_user: dict) -> ft.Control:
    # خزّن الصفحة جلوبال لاستخدام الطباعة الاحتياطية
    _set_global_page(page)

    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Text("لا يوجد اتصال بقاعدة البيانات.", color=ft.colors.RED)

    pay_accounts = {}
    try:
        for k, acc_code in PAY_METHOD_CODES.items():
            pay_accounts[k] = account_guid_by_code(cn, acc_code)
    except Exception as ex:
        logging.warning("account_guid_by_code failed: %s", ex)

    claims_account_guid = account_guid_by_code(cn, CLAIMS_CODE)
    logging.warning("CLAIMS-ACCOUNT(1002019) GUID = %s", claims_account_guid)

    # صلاحيات المستخدم
    proj_ids  = fetch_allowed_project_ids(cn, current_user.get("UsGuide"))
    cc_ids    = fetch_allowed_costcenter_ids(cn, current_user.get("UsGuide"))
    store_ids = fetch_allowed_store_ids(cn, current_user.get("UsGuide"))

    projects_list = fetch_projects_by_ids(cn, proj_ids) if proj_ids else fetch_projects(cn)
    ccs_list      = fetch_costcenters_by_ids(cn, cc_ids) if cc_ids else fetch_costcenters(cn)
    stores_list   = fetch_stores_by_ids(cn, store_ids)  if store_ids else fetch_all_stores(cn)

    projects_map = dict(projects_list)
    ccs_map      = dict(ccs_list)
    stores_map   = dict(stores_list)

    # العملة ثابتة EGP
    egp_guid = get_currency_egp(cn)
    curr_map = {egp_guid: "EGP"} if egp_guid else dict(fetch_currencies(cn))

    bill_kind_guid = get_pos_kind_for_user(cn, current_user.get("UsGuide"))

    header = {
        "patient_guid": None,
        "patient_acc":  None,
        "project":      None,
        "costcenter":   None,
        "currency":     egp_guid if egp_guid else None,
        "store":        None,
        "bill_kind":    bill_kind_guid,
        "notes":        None,
    }
    items = []
    totals = {"gross": Decimal("0.00"), "patient": Decimal("0.00"), "ins": Decimal("0.00")}
    payments = {k: Decimal("0.00") for k in PAY_METHOD_CODES.keys()}

    # ===== Helpers =====
    def _update():
        page.update()

    def _snack(msg, ok=False):
        page.snack_bar = ft.SnackBar(ft.Text(msg), bgcolor=(ft.colors.GREEN_100 if ok else ft.colors.RED_100))
        page.snack_bar.open = True
        page.update()

    # ---- المريض / الأصناف / الحسابات المساعدة ----
    def on_patient_search():
        q = (patient_tf.value or "").strip()
        lv: ft.ListView = patient_list.content
        lv.controls.clear()
        patient_list.visible = False
        if len(q) < 2:
            _update(); return
        rows = search_patients(cn, q, limit=40)
        for gid, disp, acc in rows[:12]:
            lv.controls.append(
                ft.ListTile(title=ft.Text(disp),
                            on_click=lambda e, g=gid, d=disp, a=acc: pick_patient(g, d, a))
            )
        patient_list.visible = bool(lv.controls)
        _update()

    def on_patient_pick_first():
        lv: ft.ListView = patient_list.content
        if lv.controls:
            rows = search_patients(cn, (patient_tf.value or "").strip(), limit=1)
            if rows:
                gid, disp, acc = rows[0]
                pick_patient(gid, disp, acc)
        else:
            _snack("اختر المريض من القائمة.")

    def pick_patient(guid, name, acc):
        header["patient_guid"] = guid
        header["patient_acc"]  = acc if acc and acc != "00000000-0000-0000-0000-000000000000" else get_patient_account(cn, guid)
        patient_tf.value = name
        patient_list.visible = False
        _update()

    def on_item_search():
        q = (item_tf.value or "").strip()
        lv: ft.ListView = items_list.content
        lv.controls.clear()
        items_list.visible = False
        if len(q) < 2:
            _update(); return
        rows = search_items(cn, q, limit=80)
        for pg, disp in rows[:40]:
            lv.controls.append(
                ft.Row([
                    ft.Text(disp, expand=True),
                    ft.IconButton(icon=ft.icons.ADD, tooltip="إضافة",
                                  on_click=lambda e, g=pg, n=disp: add_item(g, n))
                ])
            )
        items_list.visible = bool(lv.controls)
        _update()

    def on_item_submit():
        rows = search_items(cn, (item_tf.value or "").strip(), limit=1)
        if rows:
            g, n = rows[0]
            add_item(g, n)

    def add_item(prod_guid, disp_name):
        if not header["project"]:
            _snack("اختر الجهة (Project) أولًا."); return
        price = get_price_for_project_item(cn, header["project"], prod_guid)
        qty   = Decimal("1.00")
        total = q2(price * qty)
        rev_acc = get_revenue_account_for_product(cn, prod_guid)
        line = {
            "guid":        prod_guid,
            "name":        disp_name,
            "qty":         qty,
            "price":       price,
            "total":       total,
            "share_pct":   Decimal("0.0"),
            "patient_amt": Decimal("0.00"),
            "ins_amt":     total,
            "rev_acc":     rev_acc
        }
        items.append(line)
        item_tf.value = ""
        items_list.visible = False
        rebuild_items_table()
        compute_totals()
        _update()
        _snack("تمت إضافة الصنف.", ok=True)

    def del_item(index):
        if 0 <= index < len(items):
            items.pop(index)
            rebuild_items_table()
            compute_totals()
            _update()

    def on_share_change(idx, tfld: ft.TextField):
        v = _parse_pct(tfld.value)
        items[idx]["share_pct"] = v
        total = items[idx]["total"]
        pat   = q2(total * v / Decimal("100"))
        if pat > total:
            pat = total
        ins   = q2(total - pat)
        items[idx]["patient_amt"] = pat
        items[idx]["ins_amt"]     = ins
        compute_totals()
        items_table.rows[idx].cells[4].content.value = f"{pat:.2f}"
        items_table.rows[idx].cells[5].content.value = f"{ins:.2f}"
        _update()

    def on_qty_change(idx: int, tfld: ft.TextField):
        s = str(tfld.value or "").strip().replace(",", ".")
        try:
            q = Decimal(s)
        except:
            q = Decimal("1")
        if q <= 0:
            q = Decimal("1")
        items[idx]["qty"] = q
        price = items[idx]["price"]
        total = q2(price * q)
        items[idx]["total"] = total
        v = items[idx]["share_pct"]
        try:
            v = Decimal(str(v))
        except:
            v = Decimal("0")
        if v < 0: v = Decimal("0")
        if v > 100: v = Decimal("100")
        pat = q2(total * v / Decimal("100"))
        if pat > total:
            pat = total
        ins = q2(total - pat)
        items[idx]["patient_amt"] = pat
        items[idx]["ins_amt"]     = ins
        compute_totals()
        items_table.rows[idx].cells[6].content.value = f"{total:.2f}"
        items_table.rows[idx].cells[4].content.value = f"{pat:.2f}"
        items_table.rows[idx].cells[5].content.value = f"{ins:.2f}"
        _update()

    def rebuild_items_table():
        items_table.rows.clear()
        for i, it in enumerate(items):
            qty_tf = ft.TextField(
                value=str(it["qty"]),
                width=260, text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                on_change=lambda e, idx=i: on_qty_change(idx, e.control),
            )
            pct_tf = ft.TextField(
                value=_fmt_pct(it["share_pct"]),
                width=360,
                text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                on_change=lambda e, idx=i: on_share_change(idx, e.control),
            )
            del_btn = ft.IconButton(icon=ft.icons.DELETE, tooltip="حذف", on_click=lambda e, idx=i: del_item(idx))
            items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(it["name"])),
                    ft.DataCell(qty_tf),
                    ft.DataCell(ft.Text(f"{it['price']:.2f}")),
                    ft.DataCell(pct_tf),
                    ft.DataCell(ft.Text(f"{it['patient_amt']:.2f}")),
                    ft.DataCell(ft.Text(f"{it['ins_amt']:.2f}")),
                    ft.DataCell(ft.Text(f"{it['total']:.2f}")),
                    ft.DataCell(del_btn),
                ])
            )

    def compute_totals():
        totals["gross"]   = q2(sum((it["total"] for it in items), Decimal("0")))
        totals["patient"] = q2(sum((it["patient_amt"] for it in items), Decimal("0")))
        totals["ins"]     = q2(sum((it["ins_amt"] for it in items), Decimal("0")))
        total_gross_txt.value   = f"{totals['gross']:.2f}"
        total_patient_txt.value = f"{totals['patient']:.2f}"
        total_ins_txt.value     = f"{totals['ins']:.2f}"
        on_pay_change(recalc_only=True)

    def on_pay_change(recalc_only=False):
        s = Decimal("0")
        for k, tfld in pay_fields.items():
            try:
                if getattr(tfld, "disabled", False):
                    payments[k] = Decimal("0.00")
                else:
                    payments[k] = dm(tfld.value)
            except:
                payments[k] = Decimal("0.00")
            s += payments[k]
        pay_warn.value = ""
        if s > totals["patient"] + Decimal("0.01"):
            pay_warn.value = f"تحذير: مجموع التحصيل {s:.2f} أكبر من نصيب المريض {totals['patient']:.2f}"
        if not recalc_only:
            _update()

    def get_patient_phone(cn, patient_guid):
        if not patient_guid:
            return ""
        try:
            cur = cn.cursor()
            cur.execute("SELECT ISNULL(Phone1, '') FROM dbo.TBL016 WITH (NOLOCK) WHERE CardGuide = ?", (patient_guid,))
            r = cur.fetchone()
            return r[0] if r else ""
        except:
            return ""

    # ---- الطباعة (3 مسارات) داخل make_pos_tab ----
    def prepare_and_open_print(e=None):
        _log("بدء عملية الطباعة")
        if not header["patient_guid"]:
            _snack("اختر المريض أولاً")
            _log("فشل الطباعة: المريض غير محدد")
            return

        invoice_data = {
            "invoice_number": "تجريبي",
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "patient_name": patient_tf.value or "",
            "patient_phone": get_patient_phone(cn, header["patient_guid"]),
            "project_name": projects_map.get(header["project"], ""),
            "doctor_name": ccs_map.get(header["costcenter"], ""),
            "items": items.copy(),
            "totals": totals.copy(),
            "payments": {k: float(v) for k, v in payments.items() if v > 0},
        }
        _log("بيانات الفاتورة جاهزة")

        if DIRECT_PRINT_ON_CLICK:
            ok = _fallback_html_print(invoice_data)
            _snack("تم فتح نموذج الطباعة الاحتياطي." if ok else "تعذر فتح الطباعة.", ok=ok)
            _log(f"طباعة HTML احتياطية: {'نجاح' if ok else 'فشل'}")
            return

        # (1) printing.py إن وُجد
        if _open_print_dialog is not None:
            try:
                _open_print_dialog(page, invoice_data)
                _log("تم فتح الطباعة عبر printing.py")
                return
            except Exception as ex:
                _log(f"فشل printing.py، الانتقال إلى حوار Flet: {ex}")

        # (2) حوار Flet
        try:
            open_print_dialog_inline(page, invoice_data, on_print=_fallback_html_print)
            _log("تم فتح حوار الطباعة الداخلي")
            return
        except Exception as ex:
            _log(f"فشل حوار الطباعة الداخلي، الانتقال إلى HTML: {ex}")

        # (3) HTML مباشر
        ok = _fallback_html_print(invoice_data)
        _snack("تم فتح نموذج الطباعة الاحتياطي." if ok else "تعذر فتح الطباعة.", ok=ok)
        _log(f"طباعة HTML احتياطية: {'نجاح' if ok else 'فشل'}")

    # ========= UI =========
    patient_tf = ft.TextField(label="المريض (ابحث اسم/رقم)", width=420,
                              on_change=lambda e: on_patient_search(),
                              on_submit=lambda e: on_patient_pick_first())
    patient_list = ft.Container(
        visible=False,
        content=ft.ListView(height=160, spacing=4, padding=6, controls=[]),
        border=ft.border.all(1, ft.colors.GREY_300), border_radius=6, bgcolor=ft.colors.GREY_100
    )

    project_dd = ft.Dropdown(label="الجهة (Project)",
                             options=[ft.dropdown.Option(key=k, text=v) for k, v in projects_map.items()],
                             width=320)
    cc_dd      = ft.Dropdown(label="مركز الكلفة",
                             options=[ft.dropdown.Option(key=k, text=v) for k, v in ccs_map.items()],
                             width=320)
    curr_dd    = ft.Dropdown(label="العملة",
                             options=[ft.dropdown.Option(key=k, text=v) for k, v in curr_map.items()],
                             width=200, disabled=True)
    curr_dd.value = header["currency"]

    store_dd   = ft.Dropdown(label="المخزن",
                             options=[ft.dropdown.Option(key=k, text=v) for k, v in stores_map.items()],
                             width=320)

    notes_tf   = ft.TextField(label="ملاحظة", width=420, multiline=True, min_lines=1, max_lines=3)
    bill_kind_txt = ft.Text((bill_kind_guid or "—"), color=ft.colors.GREY_700, size=12)

    item_tf = ft.TextField(label="ابحث بالصنف / الباركود", width=640,
                           on_change=lambda e: on_item_search(),
                           on_submit=lambda e: on_item_submit())
    items_list = ft.Container(
        visible=False,
        content=ft.ListView(height=220, spacing=4, padding=8, controls=[]),
        border=ft.border.all(1, ft.colors.GREY_300), border_radius=8, bgcolor=ft.colors.GREY_100
    )

    items_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("كمية"), numeric=True),
            ft.DataColumn(ft.Text("سعر"), numeric=True),
            ft.DataColumn(ft.Text("نسبة التحمل"), numeric=True),
            ft.DataColumn(ft.Text("نصيب المريض"), numeric=True),
            ft.DataColumn(ft.Text("نصيب الجهة"), numeric=True),
            ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
            ft.DataColumn(ft.Text("حذف")),
        ],
        rows=[]
    )

    total_gross_txt   = ft.Text("0.00", weight=ft.FontWeight.BOLD)
    total_patient_txt = ft.Text("0.00", weight=ft.FontWeight.BOLD)
    total_ins_txt     = ft.Text("0.00", weight=ft.FontWeight.BOLD)

    pay_fields = {
        "CASH_MAIN": ft.TextField(label="نقدي", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
        "CASH_SUB":  ft.TextField(label="خزينة فرعية", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
        "Fawry":     ft.TextField(label="فوري", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
        "InstaPay":  ft.TextField(label="إنستاباي", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
        "BankTrans": ft.TextField(label="تحويل بنكي", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
        "Visa":      ft.TextField(label="فيزا", width=160, value="0", text_align=ft.TextAlign.CENTER,
                                  keyboard_type=ft.KeyboardType.NUMBER, on_change=lambda e: on_pay_change()),
    }
    # عطّل طرق الدفع غير المهيّأة
    for k, tfld in pay_fields.items():
        if not pay_accounts.get(k):
            tfld.disabled = True
            tfld.helper_text = "غير مهيّأ بحساب"
            tfld.value = "0"

    pay_warn = ft.Text("", color=ft.colors.RED_700)

    save_btn  = ft.FilledButton("حفظ وترحيل", icon=ft.icons.SAVE,
                                style=ft.ButtonStyle(bgcolor=ft.colors.GREEN_700, color=ft.colors.WHITE),
                                on_click=lambda e: on_save())
    test_btn  = ft.OutlinedButton("اختبار (بدون حفظ)",
                                  on_click=lambda e: _snack("وضع الاختبار فقط الآن."))
    print_btn = ft.FilledButton(
        "طباعة الفاتورة",
        icon=ft.icons.PRINT,
        style=ft.ButtonStyle(bgcolor=ft.colors.DEEP_PURPLE, color=ft.colors.WHITE),
        on_click=prepare_and_open_print  # ربط مباشر
    )
    status_txt= ft.Text("جاهز.", color=ft.colors.BLUE_700)

    # اختيار تلقائي لو لستات فيها عنصر واحد
    if len(projects_map) == 1:
        k = next(iter(projects_map.keys()))
        project_dd.value = k; header["project"] = k
    if len(ccs_map) == 1:
        k = next(iter(ccs_map.keys()))
        cc_dd.value = k; header["costcenter"] = k
    if len(stores_map) == 1:
        k = next(iter(stores_map.keys()))
        store_dd.value = k; header["store"] = k

    # تغيّر اختيارات الرأس
    def on_project_change(e):   header["project"]    = project_dd.value
    def on_cc_change(e):        header["costcenter"] = cc_dd.value
    def on_store_change(e):     header["store"]      = store_dd.value
    project_dd.on_change = on_project_change
    cc_dd.on_change      = on_cc_change
    store_dd.on_change   = on_store_change

    # ---- حفظ وترحيل ----
    def on_save():
        try:
            if not header["patient_guid"]:
                _snack("اختر المريض."); return
            if not header["project"]:
                _snack("اختر الجهة."); return
            if not header["costcenter"]:
                _snack("اختر مركز الكلفة."); return
            if not header["currency"]:
                _snack("العملة مطلوبة."); return
            if not header["store"]:
                _snack("اختر المخزن."); return
            if not header["bill_kind"]:
                _snack("لم يتم تحديد نمط الفاتورة (Bill kind) لهذا المستخدم."); return
            if not items:
                _snack("لا توجد عناصر."); return

            collected = q2(sum(payments.values(), Decimal("0.00")))
            if collected > totals["patient"] + Decimal("0.01"):
                _snack(f"مجموع التحصيل {collected:.2f} أكبر من نصيب المريض {totals['patient']:.2f}.")
                return
            if collected > 0 and not header["patient_acc"]:
                _snack("لا يوجد حساب ذمم للمريض؛ لا يمكن التحصيل قبل تعيين AccountID للمريض.")
                return
            bad_methods = [k for k, amt in payments.items() if q2(amt) > 0 and not pay_accounts.get(k)]
            if bad_methods:
                _snack("طرق دفع غير مهيّأة بحساب: " + ", ".join(bad_methods))
                return

            cn.autocommit = False
            cur = cn.cursor()

            # Header TBL022
            cols022 = _table_cols(cn, "TBL022")
            col_MainGuide   = cols022.get("mainguide",   "MainGuide")
            col_CardGuide   = cols022.get("cardguide",   "CardGuide")
            col_AgentGuide  = cols022.get("agentguide",  "AgentGuide")
            col_BillDate    = cols022.get("billdate",    "BillDate")
            col_Currency    = cols022.get("currencyguide","CurrencyGuide")
            col_PayMethod   = cols022.get("paymethod",   "PayMethod")
            col_BillNo      = cols022.get("billnumber",  "BillNumber")
            col_Posted      = cols022.get("posted",      "Posted")
            col_Notes       = cols022.get("notes",       "Notes")
            col_CostCenter  = cols022.get("costcenter",  "CostCenter")
            col_Project     = cols022.get("project",     "Project")
            col_Store       = _pick(cols022, "StoreGuide", "StoreID", "Store", "StoreGuid") or "StoreGuide"

            bill_guid = str(uuid.uuid4())
            now = datetime.now()

            def _reserve_bill_number_per_kind(cur, kind_guid: str):
                try:
                    cur.execute("SELECT dbo.fn_NextBillNumber(?)", (kind_guid,))
                    r = cur.fetchone()
                    if r and r[0]:
                        return int(r[0])
                except:
                    pass
                try:
                    cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
                    return int(cur.fetchone()[0])
                except:
                    pass
                cur.execute("SELECT ISNULL(MAX(BillNumber),0)+1 FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK) WHERE MainGuide = ?",
                            (header["bill_kind"],))
                return int(cur.fetchone()[0] or 1)

            bill_no = _reserve_bill_number_per_kind(cur, header["bill_kind"])

            cur.execute(f"""
                INSERT INTO dbo.TBL022(
                    {col_MainGuide},
                    {col_CardGuide},
                    {col_AgentGuide},
                    {col_BillDate},
                    {col_Currency},
                    {col_Store},
                    {col_PayMethod},
                    {col_BillNo},
                    {col_Posted},
                    {col_Notes},
                    {col_CostCenter},
                    {col_Project}
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                header["bill_kind"], bill_guid, header["patient_guid"], now, header["currency"],
                header["store"], 2, bill_no, 1, (notes_tf.value or None),
                header["costcenter"], header["project"]
            ))

            # Details TBL023
            cols023 = _table_cols(cn, "TBL023")
            det_store_col = _pick(cols023, "StoreGuide", "StoreID", "Store", "StoreGuid") or "StoreID"
            col_sales     = _pick(cols023, "SalesPrice", "UnitPrice", "Price")
            col_qty       = _pick(cols023, "Quantity", "Qty", "QTY")
            col_total     = _pick(cols023, "TotalValue", "LineTotal", "NetTotal")
            col_prod      = _pick(cols023, "ProductGuide", "ItemGuide", "CardGuide")
            col_proj      = _pick(cols023, "Project")
            col_cc        = _pick(cols023, "CostCenter")
            col_agent01   = _find_like(cols023, "agent01")
            col_agent02   = _find_like(cols023, "agentguide02")
            col_agent001p = _find_like(cols023, "agent001price")

            if not (col_sales and col_qty and col_total and col_prod):
                raise Exception("أعمدة TBL023 الأساسية غير موجودة (Quantity/SalesPrice/TotalValue/ProductGuide).")

            for it in items:
                fields = ["MainGuide", col_qty, col_total, col_prod, det_store_col, col_sales]
                vals   = [bill_guid, float(it["qty"]), float(q2(it["total"])), it["guid"], header["store"], float(q2(it["price"]))]
                if col_proj:      fields.append(col_proj);    vals.append(header["project"])
                if col_cc:        fields.append(col_cc);      vals.append(header["costcenter"])
                if col_agent01:   fields.append(col_agent01); vals.append(header["project"])
                if col_agent02:   fields.append(col_agent02); vals.append(header["project"])
                if col_agent001p: fields.append(col_agent001p); vals.append(float(q2(it["ins_amt"])))
                cur.execute(
                    f"INSERT INTO dbo.TBL023 ({', '.join(fields)}) VALUES ({', '.join(['?'] * len(fields))})",
                    tuple(vals)
                )

            # تفاصيل القيد
            patient_name = (patient_tf.value or "").strip()
            doctor_name  = ccs_map.get(header["costcenter"], "") if header["costcenter"] else ""
            proj_name    = projects_map.get(header["project"], "") if header["project"] else ""

            rev_desc = f"إيراد خدمات | جهة: {proj_name} | عميل: {patient_name} | فاتورة: {bill_no} | طبيب: {doctor_name}"
            ar_desc  = f"ذمم المريض | فاتورة: {bill_no} | عميل: {patient_name}"
            cl_desc  = f"مطالبات بصدد الإصدار | جهة: {proj_name} | فاتورة: {bill_no}"
            col_desc = f"تحصيل فاتورة {bill_no} | عميل: {patient_name}"

            pat_part = q2(totals["patient"])
            ins_part = q2(totals["ins"])
            collected = q2(sum(payments.values(), Decimal("0.00")))

            # (1) دائن: الإيراد مجمع حسب حساب الإيراد
            credit_by_rev = {}
            for it in items:
                acc = it.get("rev_acc") or get_revenue_account_for_product(cn, it["guid"])
                amt = q2(it["total"])
                if not acc or amt <= 0:
                    continue
                credit_by_rev[acc] = q2(credit_by_rev.get(acc, Decimal("0.00")) + amt)

            details = []
            for acc, amount in credit_by_rev.items():
                if amount > 0:
                    details.append({
                        "AccountGuide": acc,
                        "Debit": 0.0, "Credit": float(amount),
                        "DebitRate": float(0.0), "CreditRate": float(amount),
                        "ContraAccount": None,
                        "CostCenter": header["costcenter"],
                        "ItemGuide": None,
                        "Description": rev_desc,
                        "Project": header["project"],
                        "Branch": None
                    })

            # (2) مدين: ذمم المريض
            if pat_part > 0 and header["patient_acc"]:
                details.append({
                    "AccountGuide": header["patient_acc"],
                    "Debit": float(pat_part), "Credit": 0.0,
                    "DebitRate": float(pat_part), "CreditRate": float(0.0),
                    "ContraAccount": None,
                    "CostCenter": header["costcenter"],
                    "ItemGuide": None,
                    "Description": ar_desc,
                    "Project": header["project"],
                    "Branch": None
                })

            # (3) مدين: المطالبات
            if ins_part > 0 and claims_account_guid:
                details.append({
                    "AccountGuide": claims_account_guid,
                    "Debit": float(ins_part), "Credit": 0.0,
                    "DebitRate": float(ins_part), "CreditRate": float(0.0),
                    "ContraAccount": None,
                    "CostCenter": header["costcenter"],
                    "ItemGuide": None,
                    "Description": cl_desc,
                    "Project": header["project"],
                    "Branch": None
                })

            # (4) التحصيل الآن
            if collected > 0 and header["patient_acc"]:
                for k, amt in payments.items():
                    amt = q2(amt)
                    if amt <= 0:
                        continue
                    acc_guid = pay_accounts.get(k)
                    if not acc_guid:
                        continue
                    details.append({
                        "AccountGuide": acc_guid,
                        "Debit": float(amt), "Credit": 0.0,
                        "DebitRate": float(amt), "CreditRate": float(0.0),
                        "ContraAccount": None,
                        "CostCenter": header["costcenter"],
                        "ItemGuide": None,
                        "Description": f"{col_desc} | طريقة: {k}",
                        "Project": header["project"],
                        "Branch": None
                    })

                details.append({
                    "AccountGuide": header["patient_acc"],
                    "Debit": 0.0, "Credit": float(collected),
                    "DebitRate": float(0.0), "CreditRate": float(collected),
                    "ContraAccount": None,
                    "CostCenter": header["costcenter"],
                    "ItemGuide": None,
                    "Description": col_desc,
                    "Project": header["project"],
                    "Branch": None
                })

            dsum = q2(sum(Decimal(str(x["Debit"]))  for x in details))
            csum = q2(sum(Decimal(str(x["Credit"])) for x in details))
            if abs(dsum - csum) > Decimal("0.01"):
                raise Exception(f"تفاصيل القيد غير متوازنة (مدين {dsum} ≠ دائن {csum}).")

            try:
                cur.close(); cur = None
            except:
                pass

            next_entry_no = _next_entry_number(cn)
            entry_guid, entry_no = call_sp_insert_entry(
                cn=cn,
                entry_date=now,
                currency_guid=header["currency"],
                bill_guid=bill_guid,
                notes=notes_tf.value or None,
                by_user_guid=current_user.get("UsGuide"),
                details_rows=details,
                entry_number=next_entry_no
            )

            cn.commit()
            _snack(f"تم الحفظ. فاتورة رقم {bill_no} | قيد رقم {entry_no}", ok=True)
            clear_all()

        except Exception as ex:
            try: cn.rollback()
            except: pass
            logging.exception("save failed")
            _snack(f"فشل الحفظ: {ex}")

    def clear_all():
        items.clear()
        rebuild_items_table()
        totals["gross"] = totals["patient"] = totals["ins"] = Decimal("0")
        compute_totals()
        patient_tf.value = ""
        header["patient_guid"]=None; header["patient_acc"]=None
        project_dd.value = None; header["project"]=None
        cc_dd.value = None; header["costcenter"]=None
        store_dd.value = None; header["store"]=None
        notes_tf.value = ""
        for tfld in pay_fields.values(): tfld.value = "0"
        pay_warn.value = ""
        items_list.visible = False; patient_list.visible = False
        status_txt.value = "جاهز."
        _update()

    # ======== Layout ========
    return ft.Container(
        padding=14,
        content=ft.Column(spacing=12, controls=[
            ft.Text("نقاط البيع — الاستقبال", size=18, weight=ft.FontWeight.BOLD),

            ft.Row([
                ft.Column([ft.Text("المريض"), patient_tf, patient_list], expand=True),
                ft.Column([ft.Text("الجهة"), project_dd], width=340),
                ft.Column([ft.Text("مركز الكلفة"), cc_dd], width=340),
                ft.Column([ft.Text("العملة (ثابتة)"), curr_dd], width=220),
            ], alignment=ft.MainAxisAlignment.START),

            ft.Row([
                ft.Column([ft.Text("المخزن"), store_dd], width=340),
                ft.Column([ft.Text("نمط الفاتورة (MainGuide)"), bill_kind_txt], width=380),
                ft.Container(expand=True),
            ]),

            ft.Divider(),

            ft.Row([item_tf], alignment=ft.MainAxisAlignment.START),
            items_list,

            ft.Divider(),

            ft.Text("عناصر الفاتورة", weight=ft.FontWeight.BOLD),
            ft.Container(content=items_table, border=ft.border.all(1, ft.colors.GREY_300),
                         border_radius=8, padding=8, height=420),

            ft.Row([
                ft.Column([
                    ft.Row([ft.Text("إجمالي الفاتورة:"), total_gross_txt]),
                    ft.Row([ft.Text("نصيب المريض:"), total_patient_txt]),
                    ft.Row([ft.Text("نصيب الجهة:"), total_ins_txt]),
                ], spacing=4),
                ft.VerticalDivider(),
                ft.Column([
                    ft.Text("التحصيل الآن"),
                    ft.Row([pay_fields["CASH_MAIN"], pay_fields["CASH_SUB"], pay_fields["Fawry"]], spacing=10),
                    ft.Row([pay_fields["InstaPay"],  pay_fields["BankTrans"], pay_fields["Visa"]], spacing=10),
                    pay_warn,
                ], spacing=8),
                ft.Container(expand=True),
                ft.Column([
                    notes_tf,
                    ft.Row([test_btn, save_btn, print_btn], spacing=10),
                    status_txt
                ], spacing=8),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ])
    )
