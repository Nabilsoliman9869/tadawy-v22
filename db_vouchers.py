# -*- coding: utf-8 -*-
import logging
import uuid
from datetime import datetime
from db_core import get_conn
import re

GUID_RE = re.compile(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}")

def _extract_guid_list(txt: str) -> list[str]:
    vals = GUID_RE.findall(str(txt or ""))
    seen, out = set(), []
    for v in vals:
        v = v.strip()
        if v and v not in seen:
            seen.add(v); out.append(v)
    return out

def _read_acl_guid_list(cur, user_guide: str, columns: list[str]) -> list[str]:
    """
    يقرأ أي أعمدة نصية في TBL125 قد تحوي GUIDs مفصولة بعلامات،
    ويعيد GUIDs فريدة صالحـة للاستخدام مباشرة في IN(...)
    """
    if not user_guide:
        return []
    gids = []
    for col in (columns or []):
        try:
            # تأكد أن العمود موجود
            cur.execute("""
                SELECT 1
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_NAME='TBL125' AND COLUMN_NAME=?
            """, (col,))
            if not cur.fetchone():
                continue
            cur.execute(f"""
                SELECT CONVERT(nvarchar(max), {col})
                FROM dbo.TBL125 WITH (NOLOCK)
                WHERE MainGuide = ?
            """, (user_guide,))
            for (txt,) in cur.fetchall():
                gids.extend(_extract_guid_list(txt))
        except Exception:
            pass
    # تفريد
    seen=set(); out=[]
    for g in gids:
        if g not in seen:
            seen.add(g); out.append(g)
    return out

# =========================
# Helpers / Core utilities
# =========================
def _is_valid_guid(guid_str: str) -> bool:
    try:
        uuid.UUID(str(guid_str))
        return True
    except Exception:
        return False

def _table_has_column(cur, table_name: str, column_name: str) -> bool:
    cur.execute("""
        SELECT 1
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = ? AND COLUMN_NAME = ?
    """, (table_name, column_name))
    return cur.fetchone() is not None

def _exists_in(cur, table_name: str, guid_value: str) -> bool:
    if not guid_value:
        return False
    try:
        cur.execute(f"SELECT 1 FROM dbo.{table_name} WHERE CardGuide = ?", (guid_value,))
        return cur.fetchone() is not None
    except Exception:
        return False

def _next_bondnumber(cur, typeguide: str) -> int:
    """يحاول fun005 ثم fallback يدوي."""
    try:
        cur.execute("SELECT dbo.fun005()")
        r = cur.fetchone()
        if r and r[0] is not None:
            return int(r[0])
    except Exception:
        pass
    try:
        cur.execute("SELECT ISNULL(MAX(BondNumber),0)+1 FROM dbo.TBL010 WHERE MainGuide=?", (typeguide,))
        r = cur.fetchone()
        return int(r[0]) if r and r[0] is not None else 1
    except Exception as e:
        logging.error("next_bondnumber: %s", e)
        return 1

def get_currency_guid(currency_name: str = "EGP") -> str:
    """يرجّع GUID افتراضي للـ EGP مع fallback لأول عملة."""
    egp_guid = "4B41A4C3-E5B3-4D7A-9D9E-7F72915144A0"
    cn = get_conn()
    if not cn:
        return egp_guid
    try:
        cur = cn.cursor()
        cur.execute("SELECT 1 FROM dbo.TBL001 WHERE CardGuide = ?", (egp_guid,))
        if cur.fetchone():
            return egp_guid
        cur.execute("SELECT TOP 1 CardGuide FROM dbo.TBL001")
        r = cur.fetchone()
        return str(r[0]) if r and r[0] else egp_guid
    except Exception:
        return egp_guid
    finally:
        try: cn.close()
        except: pass

# =========================
# Fetch (with 125 ACL)
# =========================
def fetch_user_voucher_types(us_guide: str):
    cn = get_conn()
    if not cn: return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT DISTINCT
                t9.CardGuide AS Id,
                ISNULL(t9.EntryName, CAST(t9.CardGuide AS nvarchar(36))) AS N
            FROM dbo.TBL009 t9
            JOIN dbo.TBL125 a ON a.Voucher02 = t9.CardGuide
            WHERE a.MainGuide = ?
            ORDER BY N;
        """, (us_guide,))
        return [(str(r.Id), r.N) for r in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_user_voucher_types: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def fetch_user_accounts(us_guide: str):
    """حسابات الأسطر (TBL004 via 125)."""
    cn = get_conn()
    if not cn: return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT DISTINCT
                t4.CardGuide AS Id,
                ISNULL(t4.CardCode, '') AS Code,
                ISNULL(t4.AccountName, CAST(t4.CardGuide AS nvarchar(36))) AS N
            FROM dbo.TBL004 t4
            JOIN dbo.TBL125 a ON a.User_Accounts = t4.CardGuide
            WHERE a.MainGuide = ?
            ORDER BY N;
        """, (us_guide,))
        return [(str(r.Id), f"{r.N} — {r.Code}".strip(" —")) for r in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_user_accounts: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def fetch_header_accounts(us_guide: str):
    """حساب رأس السند من نفس صلاحيات 125 (TBL004)."""
    cn = get_conn()
    if not cn: return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT DISTINCT
                t4.CardGuide AS Id,
                ISNULL(t4.AccountName, CAST(t4.CardGuide AS nvarchar(36))) AS N,
                ISNULL(t4.CardCode, '') AS Code
            FROM dbo.TBL004 t4
            JOIN dbo.TBL125 a ON a.User_Accounts = t4.CardGuide
            WHERE a.MainGuide = ?
            ORDER BY N;
        """, (us_guide,))
        rows = cur.fetchall()
        res = [(str(r.Id), f"{r.N} — {r.Code}".strip(" —")) for r in rows]
        return res
    except Exception as ex:
        logging.error("fetch_header_accounts: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# --------- Smart search (POS-aligned) ----------
def search_user_accounts(us_guide: str, q: str = "", limit: int = 40):
    """حسابات من TBL004 مقيّدة بـ TBL125.User_Accounts (ترتيب ذكي حسب الكود والاسم)."""
    cn = get_conn()
    if not cn: return []
    try:
        cur = cn.cursor()
        like = f"%{(q or '').strip()}%"
        disp = "COALESCE(t4.AccountName, CONVERT(nvarchar(36), t4.CardGuide))"
        order_sql = f"""
            CASE WHEN ISNULL(t4.CardCode,'') = ? THEN 0
                 WHEN t4.AccountName LIKE ? THEN 1
                 ELSE 2 END,
            {disp}
        """
        if (q or "").strip() == "":
            cur.execute(f"""
                SELECT TOP ({int(limit)}) CAST(t4.CardGuide AS nvarchar(36)) AS Id,
                       {disp} AS N,
                       ISNULL(t4.CardCode,'') AS Code
                FROM dbo.TBL004 t4
                JOIN dbo.TBL125 a ON a.User_Accounts = t4.CardGuide
                WHERE a.MainGuide = ?
                ORDER BY {disp}
            """, (us_guide,))
        else:
            cur.execute(f"""
                SELECT TOP ({int(limit)}) CAST(t4.CardGuide AS nvarchar(36)) AS Id,
                       {disp} AS N,
                       ISNULL(t4.CardCode,'') AS Code
                FROM dbo.TBL004 t4
                JOIN dbo.TBL125 a ON a.User_Accounts = t4.CardGuide
                WHERE a.MainGuide = ?
                  AND (t4.AccountName LIKE ? OR t4.CardCode LIKE ?)
                ORDER BY {order_sql}
            """, (us_guide, like, like, q, like))
        rows = cur.fetchall()
        return [(str(r.Id), f"{r.N} — {getattr(r,'Code','')}".strip(" —")) for r in rows]
    except Exception as ex:
        logging.error("search_user_accounts: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def search_user_agents(us_guide: str, q: str = "", limit: int = 30):
    """
    بحث حر في TBL016 بدون أي تقييد:
    - AgentName / CardNumber / Phone / Phone2
    - يرجّع [(CardGuide, DisplayName)]
    """
    cn = get_conn()
    if not cn:
        return []
    try:
        cur = cn.cursor()
        q_raw = (q or "").strip()
        like  = f"%{q_raw}%"

        sql = f"""
            SELECT TOP {int(limit)}
              CAST(t16.CardGuide AS nvarchar(36)) AS Id,
              COALESCE(LTRIM(RTRIM(t16.AgentName)),
                       LTRIM(RTRIM(t16.LatinName)),
                       CONVERT(nvarchar(36), t16.CardGuide)) AS N
            FROM dbo.TBL016 t16 WITH (NOLOCK)
            WHERE
                (t16.AgentName COLLATE Arabic_CI_AI LIKE ?)
             OR (ISNULL(t16.CardNumber,'') LIKE ?)
             OR (ISNULL(CONVERT(nvarchar(50), t16.Phone),'') LIKE ?)
             OR (ISNULL(CONVERT(nvarchar(50), t16.Phone2),'') LIKE ?)
            ORDER BY
              CASE
                WHEN t16.AgentName COLLATE Arabic_CI_AI = ? THEN 0
                WHEN t16.AgentName COLLATE Arabic_CI_AI LIKE ? THEN 1
                ELSE 2
              END,
              N
        """
        params = [like, like, like, like, q_raw, like]
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in rows]
    except Exception as ex:
        logging.error("search_user_agents: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass

def search_user_costcenters(us_guide: str, q: str = "", limit: int = 20):
    cn = get_conn();  
    if not cn: return []
    try:
        cur = cn.cursor()
        q_raw = (q or "").strip(); like = f"%{q_raw}%"
        if q_raw == "":
            cur.execute(f"""
                SELECT TOP ({int(limit)})
                       CAST(t5.CardGuide AS nvarchar(36)) AS Id,
                       COALESCE(t5.CostCenter, t5.LatinName, CAST(t5.CardGuide AS nvarchar(36))) AS N,
                       ISNULL(t5.CardCode,'') AS Code
                FROM dbo.TBL005 t5
                JOIN dbo.TBL125 a ON a.CostCenters = t5.CardGuide
                WHERE a.MainGuide = ?
                ORDER BY N
            """, (us_guide,))
        else:
            cur.execute(f"""
                SELECT TOP ({int(limit)})
                       CAST(t5.CardGuide AS nvarchar(36)) AS Id,
                       COALESCE(t5.CostCenter, t5.LatinName, CAST(t5.CardGuide AS nvarchar(36))) AS N,
                       ISNULL(t5.CardCode,'') AS Code
                FROM dbo.TBL005 t5
                JOIN dbo.TBL125 a ON a.CostCenters = t5.CardGuide
                WHERE a.MainGuide = ?
                  AND (ISNULL(t5.CostCenter,'') LIKE ? OR ISNULL(t5.CardCode,'') LIKE ?)
                ORDER BY CASE WHEN ISNULL(t5.CostCenter,'') = ? THEN 0
                              WHEN ISNULL(t5.CostCenter,'') LIKE ? THEN 1
                              ELSE 2 END, N
            """, (us_guide, like, like, q_raw, like))
        rows = cur.fetchall()
        return [(str(r.Id), f"{str(getattr(r,'N','') or '')} — {str(getattr(r,'Code','') or '')}".strip(" —")) for r in rows]
    except Exception as ex:
        logging.error("search_user_costcenters: %s", ex); return []
    finally:
        try: cn.close()
        except: pass

def search_user_projects(us_guide: str, q: str = "", limit: int = 20):
    cn = get_conn();  
    if not cn: return []
    try:
        cur = cn.cursor()
        q_raw = (q or "").strip(); like = f"%{q_raw}%"
        if q_raw == "":
            cur.execute(f"""
                SELECT TOP ({int(limit)})
                       CAST(t49.CardGuide AS nvarchar(36)) AS Id,
                       COALESCE(t49.ProjectName, t49.LatinName, CAST(t49.CardGuide AS nvarchar(36))) AS N,
                       ISNULL(t49.CardCode,'') AS Code
                FROM dbo.TBL049 t49
                JOIN dbo.TBL125 a ON a.Pojects = t49.CardGuide
                WHERE a.MainGuide = ?
                ORDER BY N
            """, (us_guide,))
        else:
            cur.execute(f"""
                SELECT TOP ({int(limit)})
                       CAST(t49.CardGuide AS nvarchar(36)) AS Id,
                       COALESCE(t49.ProjectName, t49.LatinName, CAST(t49.CardGuide AS nvarchar(36))) AS N,
                       ISNULL(t49.CardCode,'') AS Code
                FROM dbo.TBL049 t49
                JOIN dbo.TBL125 a ON a.Pojects = t49.CardGuide
                WHERE a.MainGuide = ?
                  AND (ISNULL(t49.ProjectName,'') LIKE ? OR ISNULL(t49.CardCode,'') LIKE ?)
                ORDER BY CASE WHEN ISNULL(t49.ProjectName,'') = ? THEN 0
                              WHEN ISNULL(t49.ProjectName,'') LIKE ? THEN 1
                              ELSE 2 END, N
            """, (us_guide, like, like, q_raw, like))
        rows = cur.fetchall()
        return [(str(r.Id), f"{str(getattr(r,'N','') or '')} — {str(getattr(r,'Code','') or '')}".strip(" —")) for r in rows]
    except Exception as ex:
        logging.error("search_user_projects: %s", ex); return []
    finally:
        try: cn.close()
        except: pass


# =========================
# Prepare lines
# =========================
def prepare_voucher_lines(mode: str, header_account: str, lines: list[dict]):
    """
    modes:
      - multi   : أسطر الجدول فقط بشرط التوازن
      - single  : طرف متمم واحد بالحساب العلوي بالقيمة الصافية
      - per-line: مقابل من الحساب العلوي لكل سطر
    """
    if not lines:
        return None, "لا توجد أسطر"

    total_debit  = sum(float(x.get("Debit", 0) or 0)  for x in lines)
    total_credit = sum(float(x.get("Credit", 0) or 0) for x in lines)

    if mode == "multi":
        if abs(total_debit - total_credit) > 1e-9:
            return None, f"السند غير متوازن (مدين: {total_debit} ≠ دائن: {total_credit})"
        return lines, None

    if mode == "single":
        if not header_account:
            return None, "يجب اختيار حساب الرأس"
        net = total_debit - total_credit
        if abs(net) < 1e-9:
            return None, "في نمط الطرف الواحد يجب أن تكون الأسطر كلها مدين أو كلها دائن"
        out = list(lines)
        if net > 0:
            out.append({"AccountGuide": header_account, "Debit": 0, "Credit": abs(net), "LineNotes": "طرف متمم"})
        else:
            out.append({"AccountGuide": header_account, "Debit": abs(net), "Credit": 0, "LineNotes": "طرف متمم"})
        return out, None

    if mode == "per-line":
        if not header_account:
            return None, "يجب اختيار حساب الرأس"
        out = []
        for ln in lines:
            acc = ln.get("AccountGuide")
            deb = float(ln.get("Debit", 0) or 0)
            crd = float(ln.get("Credit", 0) or 0)
            note = ln.get("LineNotes") or ""
            out.append({"AccountGuide": acc, "Debit": deb, "Credit": crd, "LineNotes": note})
            if deb > 0:
                out.append({"AccountGuide": header_account, "Debit": 0, "Credit": deb, "LineNotes": f"مقابل {acc}"})
            elif crd > 0:
                out.append({"AccountGuide": header_account, "Debit": crd, "Credit": 0, "LineNotes": f"مقابل {acc}"})
        return out, None

    return None, f"نمط غير معروف: {mode}"

# =========================
# Save: TBL010 + TBL038
# =========================
def save_voucher(header: dict, lines: list[dict], mode: str = "multi") -> tuple[bool, str]:
    """
    header = {
        "TypeGuide": str,
        "HeaderAccountGuide": str|None,
        "UserGuide": str|None,
        "DocDate": datetime|str "YYYY-MM-DD",
        "DocNo": str|None,
        "Notes": str|None,
        "CreatedBy": str|None,
        "AgentGuide": str|None,
        "ProjectGuide": str|None,
        "CostCenterGuide": str|None,
        "Currency": str|None,
        "ExchRate": Decimal|float|str
    }
    line = {
        "AccountGuide": str, "Debit": float, "Credit": float, "LineNotes": str|None,
        "AgentGuide": str|None, "ProjectGuide": str|None, "CostCenterGuide": str|None
    }
    """
    if not lines:
        return False, "لا توجد أسطر"

    header_account = header.get("HeaderAccountGuide")
    prepared, err = prepare_voucher_lines(mode, header_account, lines)
    if err: return False, err
    if not prepared: return False, "خطأ في تحضير الأسطر"

    cn = get_conn()
    if not cn:
        return False, "فشل الاتصال"

    try:
        cur = cn.cursor()

        # أعمدة اختيارية
        has_agent_10      = _table_has_column(cur, "TBL010", "AgentGuide")
        has_project_10    = _table_has_column(cur, "TBL010", "Project")
        has_costcenter_10 = _table_has_column(cur, "TBL010", "CostCenter")
        has_docno_10      = _table_has_column(cur, "TBL010", "DocumentNumber")

        has_agent_38      = _table_has_column(cur, "TBL038", "AgentGuide")
        has_project_38    = _table_has_column(cur, "TBL038", "Project")
        has_costcenter_38 = _table_has_column(cur, "TBL038", "CostCenter")

        # نوع السند
        typeguide = header.get("TypeGuide")
        if not typeguide or not _is_valid_guid(typeguide):
            return False, "نوع السند غير صالح"
        cur.execute("SELECT 1 FROM dbo.TBL009 WHERE CardGuide = ?", (typeguide,))
        if not cur.fetchone():
            return False, "نوع السند غير موجود"

        # عملة + سعر صرف
        currency_guid = get_currency_guid(header.get("Currency") or "EGP")
        try:
            rate_val = float(header.get("ExchRate") or 1)
        except Exception:
            rate_val = 1.0

        # التاريخ
        doc_date = header.get("DocDate") or datetime.now()
        if isinstance(doc_date, str):
            for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
                try:
                    doc_date = datetime.strptime(doc_date, fmt)
                    break
                except: pass
            else:
                doc_date = datetime.now()
        doc_date_str = doc_date.strftime("%Y-%m-%d %H:%M:%S")

        notes = header.get("Notes") or ""
        created_by = header.get("CreatedBy") or ""
        us_guide = header.get("UserGuide") or None
        doc_no = (header.get("DocNo") or "").strip() or None

        # تحقق حساب الرأس ضمن صلاحيات 125
        header_account_value = None
        if header_account and _is_valid_guid(header_account):
            if us_guide and _is_valid_guid(us_guide):
                cur.execute("""
                    SELECT 1
                    FROM dbo.TBL004 t4
                    JOIN dbo.TBL125 a ON a.User_Accounts = t4.CardGuide
                    WHERE a.MainGuide = ? AND t4.CardGuide = ?
                """, (us_guide, header_account))
                if not cur.fetchone():
                    return False, "حساب الرأس غير مسموح ضمن صلاحيات المستخدم"
                header_account_value = header_account
            else:
                cur.execute("SELECT 1 FROM dbo.TBL004 WHERE CardGuide = ?", (header_account,))
                if not cur.fetchone():
                    return False, "حساب الرأس غير موجود في الدليل"
                header_account_value = header_account

        # قيم رأس اختيارية + تحقق وجود
        header_agent_value      = header.get("AgentGuide") or None
        header_project_value    = header.get("ProjectGuide") or None
        header_costcenter_value = header.get("CostCenterGuide") or None

        if header_agent_value and not _exists_in(cur, "TBL016", header_agent_value):
            return False, "المتعامل (الرأس) غير موجود"
        PROJECT_TABLE = "TBL049"
        COSTCENTER_TABLE = "TBL005"
        if header_project_value and PROJECT_TABLE and not _exists_in(cur, PROJECT_TABLE, header_project_value):
            return False, "مشروع الرأس غير موجود"
        if header_costcenter_value and COSTCENTER_TABLE and not _exists_in(cur, COSTCENTER_TABLE, header_costcenter_value):
            return False, "مركز كلفة الرأس غير موجود"

        # ـــــــ Insert TBL010 ـــــــ
        main_guid = str(uuid.uuid4())
        cols_10 = ["CardGuide","MainGuide","BondDate","CurrencyGuide","Rate","Notes","BondNotes2","AccountGuide"]
        vals_10 = [ main_guid,  typeguide,  doc_date_str, currency_guid, rate_val, notes or None, created_by or None, header_account_value ]
        if has_agent_10:      cols_10 += ["AgentGuide"];    vals_10 += [header_agent_value]
        if has_project_10:    cols_10 += ["Project"];       vals_10 += [header_project_value]
        if has_costcenter_10: cols_10 += ["CostCenter"];    vals_10 += [header_costcenter_value]
        if has_docno_10:      cols_10 += ["DocumentNumber"];vals_10 += [doc_no]

        cols_for_sql = cols_10 + ["BondNumber"]
        placeholders = ", ".join(["?"] * len(vals_10))
        sql10 = f"INSERT INTO dbo.TBL010 ({', '.join(cols_for_sql)}) VALUES ({placeholders}, dbo.fun005())"
        cur.execute(sql10, vals_10)

        # رقم السند
        cur.execute("SELECT BondNumber FROM dbo.TBL010 WHERE CardGuide = ?", (main_guid,))
        r = cur.fetchone()
        bond_no = int(r[0]) if r and r[0] is not None else _next_bondnumber(cur, typeguide)

        # ـــــــ Insert TBL038 لكل سطر ـــــــ
        for idx, ln in enumerate(prepared, start=1):
            acc = ln.get("AccountGuide")
            if not acc or not _is_valid_guid(acc):
                cn.rollback();  return False, f"GUID الحساب غير صالح في السطر {idx}"
            cur.execute("SELECT 1 FROM dbo.TBL004 WHERE CardGuide = ?", (acc,))
            if not cur.fetchone():
                cn.rollback();  return False, f"الحساب غير موجود (السطر {idx})"

            debit  = float(ln.get("Debit", 0) or 0)
            credit = float(ln.get("Credit", 0) or 0)
            note   = ln.get("LineNotes") or None

            ln_project    = ln.get("ProjectGuide")    or header_project_value
            ln_costcenter = ln.get("CostCenterGuide") or header_costcenter_value
            ln_agent      = ln.get("AgentGuide")      or None

            if ln_agent and not _exists_in(cur, "TBL016", ln_agent):
                cn.rollback();  return False, f"متعامل السطر {idx} غير موجود"
            if PROJECT_TABLE and ln_project and not _exists_in(cur, PROJECT_TABLE, ln_project):
                cn.rollback();  return False, f"مشروع السطر {idx} غير موجود"
            if COSTCENTER_TABLE and ln_costcenter and not _exists_in(cur, COSTCENTER_TABLE, ln_costcenter):
                cn.rollback();  return False, f"مركز كلفة السطر {idx} غير موجود"

            cols_38 = ["MainGuide", "AccountGuide", "CurrencyGuide"]
            vals_38 = [ main_guid,   acc,            currency_guid ]
            if debit > 0:
                cols_38 += ["Debit", "DebitRate"];    vals_38 += [debit, debit]
            elif credit > 0:
                cols_38 += ["Credit", "CreditRate"];  vals_38 += [credit, credit]
            else:
                continue
            if has_project_38:    cols_38 += ["Project"];    vals_38 += [ln_project]
            if has_costcenter_38: cols_38 += ["CostCenter"]; vals_38 += [ln_costcenter]
            if has_agent_38:      cols_38 += ["AgentGuide"]; vals_38 += [ln_agent]
            cols_38 += ["Notes"]; vals_38 += [note]

            placeholders_38 = ", ".join(["?"] * len(vals_38))
            sql38 = f"INSERT INTO dbo.TBL038 ({', '.join(cols_38)}) VALUES ({placeholders_38})"
            cur.execute(sql38, vals_38)

        cn.commit()
        return True, f"تم الحفظ برقم سند: {bond_no}"

    except Exception as ex:
        try: cn.rollback()
        except: pass
        return False, f"خطأ في الحفظ: {str(ex)}"
    finally:
        try: cn.close()
        except: pass
