
# -*- coding: utf-8 -*-
import flet as ft
import logging
import uuid
from datetime import datetime
from decimal import Decimal

from db_core import get_conn
from config import CONN_STR, MAIN_GUID_ADMISSION

# مكونات واجهة مشتركة لديك
from ui_helpers import card, snack, rebuild_selected_table, update_total

# ===== أدوات ACL للدور من TBL125 =====
def _split_tokens(value):
    if not value:
        return []
    txt = str(value)
    for sep in [';', ' ', '\n', '\t']:
        txt = txt.replace(sep, ',')
    return [p.strip() for p in txt.split(',') if p.strip() and p.strip().upper() not in ('NONE','NULL')]

def _get_role_acl(cn, user_guide: str, role: str):
    # يرجّع: {"groups": [..], "store": "GUID" أو None}
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT Item_Group, STORE_GROUP
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE MainGuide = ? AND UPPER(Role) = UPPER(?)
        """, (user_guide, role))
        groups = set(); store_guid = None
        for row in cur.fetchall():
            for g in _split_tokens(getattr(row, "Item_Group", None)):
                groups.add(g)
            # أول مخزن يظهر نأخذه افتراضياً
            if not store_guid:
                toks = _split_tokens(getattr(row, "STORE_GROUP", None))
                if toks:
                    store_guid = toks[0]
        return {"groups": list(groups), "store": store_guid}
    except Exception as ex:
        logging.error("read role acl error: %s", ex)
        return {"groups": [], "store": None}

# ===== دوال عامة مشتركة =====
def _cn():
    try:
        return get_conn(CONN_STR)
    except Exception as ex:
        logging.error("DB connect error: %s", ex)
        return None

def _search_patients(token: str):
    cn = _cn()
    if not cn:
        return []
    try:
        like = f"%{token}%"
        sql = """
            SELECT TOP 20
                T22.ID, T22.CardGuide AS InvoiceGuide, T22.BillNumber,
                T22.BillDate, T22.Project AS ProjectGuide, 
                T22.CostCenter AS CostCenterGuide, T22.DoctorGuide AS DoctorGuide,
                T16.AgentName AS PatientName,
                CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) AS PatientFileNo
            FROM dbo.TBL022 AS T22 WITH(NOLOCK)
            JOIN dbo.TBL016 AS T16 WITH(NOLOCK) ON T16.CardGuide = T22.AgentGuide
            WHERE T22.MainGuide = ? AND ISNULL(T22.LockRelations, 0) = 0
                AND (CAST(T22.BillNumber AS nvarchar(50)) LIKE ?
                    OR T16.AgentName LIKE ?
                    OR CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) LIKE ?)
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

def _search_items_for_role(token: str, user_guide: str, role: str):
    cn = _cn()
    if not cn:
        return []
    try:
        acl = _get_role_acl(cn, user_guide, role)
        groups = acl.get("groups") or []
        if not groups:
            # لا توجد صلاحيات مجموعات لهذا الدور
            return []
        like = f"%{token}%"
        marks = ",".join("?" for _ in groups)
        sql = f"""
            SELECT TOP 30
                T7.CardGuide,
                COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                CAST(ISNULL(T7.EndUserPrice,0) AS float) AS EndUserPrice
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE T7.GroupGuid IN ({marks})
              AND ((T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                   OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?)
            ORDER BY ItemName;
        """
        params = list(groups) + [like, like, like]
        cur = cn.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_items_for_role error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def _get_project_name_by_t22_id(t22_id: int):
    cn = _cn()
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

def _get_costcenter_name_by_t22_id(t22_id: int):
    cn = _cn()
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

def _get_doctor_name_by_t22_id(t22_id: int):
    cn = _cn()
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

def _post_header_and_lines(invoice_guide: str, items: list, user_guide: str, role: str,
                           type_guide_issue: str, type_guide_return: str, do_return: bool,
                           DEFAULT_STORE_GUID: str = ""):
    if not items:
        return False
    cn = _cn()
    if not cn:
        return False
    try:
        cur = cn.cursor()
        # احصل على المخزن الافتراضي من الـ ACL للدور
        acl = _get_role_acl(cn, user_guide, role)
        store_guid = acl.get("store")
        if not store_guid:
            # fallback (يمكن تعديلها يدوياً في بداية الملف لكل دور)
            store_guid = DEFAULT_STORE_GUID or None
        if not store_guid:
            raise Exception("لا يوجد مخزن افتراضي مضبوط لهذا الدور")
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = str(uuid.uuid4())

        # تمييز نوع الحركة
        tguid = type_guide_return if do_return else type_guide_issue
        if not tguid:
            raise Exception("TypeGuide غير مضبوط لهذا الدور")

        # TBL085
        cur.execute("""
            INSERT INTO dbo.TBL085 (CardGuide, TypeGuide, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (archive_guid, tguid, invoice_guide, store_guid, ("مرتجع" if do_return else "صرف"), datetime.now(), user_guide, total_sum))

        # TBL093
        for it in items:
            cur.execute("""
                INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2)
                VALUES (?, ?, ?, ?, ?)
            """, (archive_guid, it["guid"], float(it["qty"]), float(it["total"]), float(it["price"])))

        cn.commit()
        return True
    except Exception as ex:
        logging.error("save/post error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

# ===== ثوابت خاصة بالدور PHARM =====
ROLE_CODE = "PHARM"
# ضع هنا TypeGuide الخاص بالمرتجع لهذا الدور (مطلوب)
TYPEGUID_PHARM_RETURN = "0B612886-F4FA-4ED3-8CA0-5F74BECFB169"  # TODO: ضع GUID الصحيح
# مخزن افتراضي (اختياري - يقرأ من TBL125 أولاً)
DEFAULT_STORE_GUID = "3E02B874-AB5B-43CA-8496-73ABD9D4AF7F"  # TODO: ضع GUID إن أردت افتراضي ثابت

def make_return_tab(page: ft.Page, current_user: dict):
    selected_patient = {"rec": None}
    selected_items = []
    per_row_qty_fields = {}

    patient_search = ft.TextField(label="بحث (رقم تذكرة / اسم / رقم ملف)", expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH)
    patient_table  = ft.DataTable(columns=[ft.DataColumn(ft.Text("رقم التذكرة")), ft.DataColumn(ft.Text("اسم المريض")), ft.DataColumn(ft.Text("الإجراء"))], rows=[])
    items_table    = ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("المصروف سابقًا")),
                                           ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("المرتجع الحالي")), ft.DataColumn(ft.Text("إجراء"))], rows=[])
    qty_field_global = ft.TextField(label="الكمية للمرتجع (افتراضي)", value="1", width=150, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
    selected_table = ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("المصروف سابقًا")), ft.DataColumn(ft.Text("مرتجع سابق")),
                                           ft.DataColumn(ft.Text("المرتجع الحالي")), ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("الإجمالي")), ft.DataColumn(ft.Text("حذف"))], rows=[])
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)

    def on_patient_search_change(e):
        q = e.control.value or ""
        patient_table.rows.clear()
        if len(q.strip()) < 2:
            page.update(); return
        for p in _search_patients(q):
            btn_pick = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient_for_return(rec))
            patient_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text(str(p.get("BillNumber","")))), ft.DataCell(ft.Text(p.get("PatientName",""))), ft.DataCell(btn_pick)]))
        page.update()

    def _get_issue_lines_summary(invoice_guide: str, do_return: bool):
        # لاحقًا لو أردت التفصيل لكل دور، يمكن تمييز TypeGuid
        return __get_issue_lines_summary(invoice_guide)

    def __get_issue_lines_summary(invoice_guide: str):
        cn = _cn()
        if not cn:
            return []
        try:
            # هنا سنستخدم نوع الصرف/المرتجع المناسبَين لاحقًا إذا زُوّدا
            type_issue  = ""  # TODO: ضع GUID صرف للدور إن أردت مطابقة أدق
            type_return = ""  # TODO: ضع GUID مرتجع للدور إن أردت مطابقة أدق
            cur = cn.cursor()
            cur.execute("""
                ;WITH Issued AS (
                    SELECT Q.Item01 AS ItemGuid,
                           CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS IssuedQty,
                           CAST(ISNULL(MAX(Q.NumberValue2),0) AS float) AS Price
                    FROM dbo.TBL085 H WITH(NOLOCK)
                    JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                    WHERE H.InvoiceGuide = ? {"AND H.TypeGuide = ?" if type_issue else ""}
                    GROUP BY Q.Item01
                ),
                Returned AS (
                    SELECT Q.Item01 AS ItemGuid,
                           CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS ReturnedQty
                    FROM dbo.TBL085 H WITH(NOLOCK)
                    JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                    WHERE H.InvoiceGuide = ? {"AND H.TypeGuide = ?" if type_return else ""}
                    GROUP BY Q.Item01
                )
                SELECT T7.CardGuide,
                       COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                       CAST(ISNULL(I.Price,0) AS float) AS Price,
                       CAST(ISNULL(I.IssuedQty,0) AS float) AS IssuedQty,
                       CAST(ISNULL(R.ReturnedQty,0) AS float) AS PrevReturnedQty
                FROM Issued I
                LEFT JOIN Returned R ON R.ItemGuid = I.ItemGuid
                LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = I.ItemGuid
                ORDER BY ItemName;
            """, tuple([invoice_guide] + ([type_issue] if type_issue else []) + [invoice_guide] + ([type_return] if type_return else [])))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        except Exception as ex:
            logging.error("get_issue_lines_summary error: %s", ex)
            return []
        finally:
            try: cn.close()
            except: pass

    def pick_patient_for_return(rec):
        selected_patient["rec"] = rec
        items_table.rows.clear()
        rows = _get_issue_lines_summary(rec["InvoiceGuide"], True)
        if not rows:
            items_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا يوجد صرف سابق"))] + [ft.DataCell(ft.Text(""))]*5))
        else:
            per_row_qty_fields.clear()
            for it in rows:
                tf = ft.TextField(value=qty_field_global.value or "1", width=90, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
                per_row_qty_fields[it["CardGuide"]] = tf
                btn = ft.FilledButton("إرجاع", width=80, height=30, on_click=lambda _, r=it: add_return_line(r))
                items_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(it["ItemName"])),
                    ft.DataCell(ft.Text(f"{float(it['Price']):.2f}")),
                    ft.DataCell(ft.Text(str(it["IssuedQty"]))),
                    ft.DataCell(ft.Text(str(it["PrevReturnedQty"]))),
                    ft.DataCell(tf),
                    ft.DataCell(btn),
                ]))
        page.update()

    def add_return_line(rec):
        try:
            tf = per_row_qty_fields.get(rec["CardGuide"])
            q_str = (tf.value if tf else qty_field_global.value) or "1"
            q = int(q_str.strip())
            if q <= 0:
                snack(page, "الكمية يجب أن تكون > 0"); return
        except Exception:
            snack(page, "الكمية غير صحيحة"); return
        issued = float(rec.get("IssuedQty") or 0); prev_ret = float(rec.get("PrevReturnedQty") or 0)
        max_ret = max(0.0, issued - prev_ret)
        if q > max_ret:
            snack(page, f"لا يمكن إرجاع أكثر من {max_ret} للصنف المحدد"); return
        price = float(rec.get("Price") or 0); total = price * q
        for ex in selected_items:
            if ex["guid"] == rec["CardGuide"]:
                ex["qty"] += q; ex["total"] = ex["qty"] * ex["price"]; break
        else:
            selected_items.append({"guid": rec["CardGuide"], "name": rec["ItemName"], "qty": q,
                                   "price": price, "total": total, "issued_qty": issued, "prev_return_qty": prev_ret})
        rebuild_selected_table(selected_table, total_lbl, selected_items); page.update()

    def save_return(_):
        if not selected_patient["rec"]:
            snack(page, "اختر تذكرة مريض أولًا"); return
        if not selected_items:
            snack(page, "أضف أصنافًا للمرتجع"); return
        ok = _post_header_and_lines(selected_patient["rec"]["InvoiceGuide"], selected_items, current_user.get("UsGuide") or "", ROLE_CODE, "", TYPEGUID_PHARM_RETURN, True, DEFAULT_STORE_GUID)
        if ok:
            snack(page, "تم حفظ المرتجع", ok=True)
            selected_items.clear(); selected_table.rows.clear(); update_total(total_lbl, selected_items)
            items_table.rows.clear(); patient_table.rows.clear(); patient_search.value = ""; selected_patient["rec"] = None; page.update()
        else:
            snack(page, "فشل حفظ المرتجع")

    patient_search.on_change = on_patient_search_change

    return ft.Container(
        padding=14,
        content=ft.Column(spacing=16, controls=[
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                ft.Text("صيدلية (مرتجع)", size=18, weight=ft.FontWeight.BOLD),
                ft.Container(bgcolor=ft.Colors.AMBER_700, border_radius=16,
                    padding=ft.padding.symmetric(horizontal=10, vertical=6),
                    content=ft.Row(spacing=6, controls=[ft.Icon(ft.Icons.RESTORE, color=ft.Colors.WHITE, size=16),
                                                        ft.Text("TBL085", color=ft.Colors.WHITE, size=12)]) )
            ]),
            card("اختيار التذكرة", patient_search,
                ft.Container(content=patient_table, height=200, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
            card("الأصناف المصروفة سابقًا", ft.Row(spacing=8, controls=[qty_field_global]),
                ft.Container(content=ft.ListView(controls=[items_table], auto_scroll=False, expand=True),
                            height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                            border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
            card("سطور المرتجع",
                ft.Container(content=ft.ListView(controls=[selected_table], auto_scroll=False, expand=True),
                            height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                            border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[
                    total_lbl, ft.FilledButton("حفظ المرتجع", icon=ft.Icons.SAVE, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE, on_click=save_return)
                ])),
        ]),
    )
