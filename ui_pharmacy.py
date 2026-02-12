
# -*- coding: utf-8 -*-
# ui_pharmacy.py — صرف/مرتجع الصيدلية (مطابق لمنطق المستلزمات مع ضبط Role/TypeGUID/Store من TBL125)
from config import ROLE_PHARM, TYPEGUID_PHARM_ISSUE, TYPEGUID_PHARM_RETURN
from flet import Icons

# أجزاء مشتركة تُستخدم داخل الملفات (بحث التذاكر/الأصناف + حفظ/مرتجع)
import flet as ft
import logging
import uuid
from datetime import datetime
from db_core import get_conn
from config import CONN_STR, MAIN_GUID_ADMISSION

from ui_helpers import card, snack, rebuild_selected_table, update_total

def _reserve_card_number(cur, type_guid: str) -> int:
    cur.execute(
        """
        SELECT ISNULL(MAX(TRY_CAST(CardNumber AS int)), 0) + 1 AS NextNo
        FROM dbo.TBL085 WITH (UPDLOCK, HOLDLOCK)
        WHERE TypeGuide = ?
        """,
        (type_guid,),
    )
    row = cur.fetchone()
    return int(row[0] if row and row[0] is not None else 1)

def _get_user_item_groups(user_guide: str, role_key: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute(
            """
            SELECT DISTINCT Item_Group
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE MainGuide=?
              AND Item_Group IS NOT NULL
              AND LTRIM(RTRIM(Item_Group))<>''
              AND (Role IS NULL OR UPPER(Role) LIKE ? OR UPPER(Role) LIKE ?)
            """,
            (user_guide, role_key + '%', '%' + role_key + '%'),
        )
        rows = cur.fetchall()
        return [str(r[0]) for r in rows if r and r[0]]
    except Exception as ex:
        logging.error("get_user_item_groups error: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass

def _get_user_store_guid(user_guide: str, role_key: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return None
    try:
        cur = cn.cursor()
        cur.execute(
            """
            SELECT TOP 1 STORE_GROUP
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE MainGuide=?
              AND STORE_GROUP IS NOT NULL
              AND LTRIM(RTRIM(STORE_GROUP))<>''
              AND (Role IS NULL OR UPPER(Role) LIKE ? OR UPPER(Role) LIKE ?)
            """,
            (user_guide, role_key + '%', '%' + role_key + '%'),
        )
        r = cur.fetchone()
        return str(r[0]) if r and r[0] else None
    except Exception as ex:
        logging.error("get_user_store_guid error: %s", ex)
        return None
    finally:
        try:
            cn.close()
        except:
            pass

def search_patients(token: str):
    cn = get_conn(CONN_STR)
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
        try:
            cn.close()
        except:
            pass

def get_project_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn:
        return ""
    try:
        cur = cn.cursor()
        cur.execute(
            "SELECT TOP 1 P.ProjectName FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
            "JOIN dbo.TBL049 AS P WITH(NOLOCK) ON P.CardGuide = T22.Project "
            "WHERE T22.ID = ?;",
            (t22_id,),
        )
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try:
            cn.close()
        except:
            pass

def get_costcenter_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn:
        return ""
    try:
        cur = cn.cursor()
        cur.execute(
            "SELECT TOP 1 C.CostCenter FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
            "JOIN dbo.TBL005 AS C WITH(NOLOCK) ON C.CardGuide = T22.CostCenter "
            "WHERE T22.ID = ?;",
            (t22_id,),
        )
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try:
            cn.close()
        except:
            pass

def get_doctor_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn:
        return ""
    try:
        cur = cn.cursor()
        cur.execute(
            "SELECT TOP 1 D.AgentName FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
            "JOIN dbo.TBL016 AS D WITH(NOLOCK) ON D.CardGuide = T22.DoctorGuide "
            "WHERE T22.ID = ?;",
            (t22_id,),
        )
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try:
            cn.close()
        except:
            pass

def _search_items_for_role(user_guide: str, role_key: str, token: str):
    groups = _get_user_item_groups(user_guide, role_key)
    if not groups:
        return []
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        like = f"%{token}%"
        in_clause = ",".join(["?"] * len(groups))
        sql = f"""
            SELECT TOP 30 T7.CardGuide,
                   COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                   CAST(ISNULL(T7.EndUserPrice,0) AS float) AS EndUserPrice
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE T7.GroupGuid IN ({in_clause})
              AND (
                    (T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                 OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?
              )
            ORDER BY ItemName;
        """
        params = list(groups) + [like, like, like]
        cur = cn.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("_search_items_for_role error: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass

def _save_issue_like(role_key: str, type_guid_issue: str, invoice_guide: str, items: list, user_guide: str, notes: str) -> bool:
    if not items:
        return False
    cn = get_conn(CONN_STR)
    if not cn:
        return False
    try:
        cur = cn.cursor()
        store_guid = _get_user_store_guid(user_guide, role_key)
        if not store_guid:
            snack(None, "لم يتم ضبط المخزن للمستخدم في جدول 125", ok=False) if 'snack' in globals() else None
            return False
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = str(uuid.uuid4())
        card_no = _reserve_card_number(cur, type_guid_issue)
        cur.execute(
            """
            INSERT INTO dbo.TBL085
                (CardGuide, TypeGuide, CardNumber, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (archive_guid, type_guid_issue, card_no, invoice_guide, store_guid, notes, datetime.now(), user_guide, total_sum),
        )
        sql_093 = "INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2) VALUES (?, ?, ?, ?, ?)"
        for item in items:
            cur.execute(sql_093, (archive_guid, item["guid"], float(item["qty"]), float(item["total"]), float(item["price"])))
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception:
            logging.warning("SP_Addpharmacyservices not available")
        cn.commit()
        return True
    except Exception as ex:
        logging.error("_save_issue_like error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

def _save_return_like(role_key: str, type_guid_return: str, invoice_guide: str, items: list, user_guide: str, notes: str) -> bool:
    if not items:
        return False
    cn = get_conn(CONN_STR)
    if not cn:
        return False
    try:
        cur = cn.cursor()
        store_guid = _get_user_store_guid(user_guide, role_key)
        if not store_guid:
            snack(None, "لم يتم ضبط المخزن للمستخدم في جدول 125", ok=False) if 'snack' in globals() else None
            return False
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = str(uuid.uuid4())
        card_no = _reserve_card_number(cur, type_guid_return)
        cur.execute(
            """
            INSERT INTO dbo.TBL085
                (CardGuide, TypeGuide, CardNumber, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (archive_guid, type_guid_return, card_no, invoice_guide, store_guid, notes, datetime.now(), user_guide, total_sum),
        )
        sql_093 = "INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2) VALUES (?, ?, ?, ?, ?)"
        for item in items:
            cur.execute(sql_093, (archive_guid, item["guid"], float(item["qty"]), float(item["total"]), float(item["price"])))
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception:
            logging.warning("SP_Addpharmacyservices not available")
        cn.commit()
        return True
    except Exception as ex:
        logging.error("_save_return_like error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass

def _build_issue_ui(page, current_user, role_key, type_guid_issue, header_title, header_icon, save_notes):
    selected_patient = {"rec": None}
    selected_items = []
    last_patient_results = []
    patient_search = ft.TextField(label="بحث (رقم تذكرة / اسم / رقم ملف)", expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH)
    patient_table = ft.DataTable(columns=[ft.DataColumn(ft.Text("رقم التذكرة")), ft.DataColumn(ft.Text("اسم المريض")), ft.DataColumn(ft.Text("الإجراء"))], rows=[])
    bill_date_field  = ft.TextField(label="تاريخ التذكرة", read_only=True, expand=True)
    project_field    = ft.TextField(label="المشروع", read_only=True, expand=True)
    cost_center_field= ft.TextField(label="مركز الكلفة", read_only=True, expand=True)
    doctor_field     = ft.TextField(label="الطبيب", read_only=True, expand=True)
    item_search = ft.TextField(label="بحث صنف / باركود", expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH)
    item_table  = ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("سعر المستهلك")), ft.DataColumn(ft.Text("الإجراء"))], rows=[])
    qty_field   = ft.TextField(label="الكمية", value="1", width=90, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
    selected_table = ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("المصروف سابقًا")), ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("الكمية")), ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("الإجمالي")), ft.DataColumn(ft.Text("حذف"))], rows=[])
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)
    def on_patient_search_change(e):
        nonlocal last_patient_results
        q = (e.control.value or "").strip()
        patient_table.rows.clear(); last_patient_results=[]
        if len(q) < 2: page.update(); return
        rows = search_patients(q) or []
        seen=set(); dd=[]
        for r in rows:
            key=r.get("InvoiceGuide") or r.get("ID")
            if key not in seen: seen.add(key); dd.append(r)
        last_patient_results=dd
        if not dd:
            patient_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))]))
        else:
            for p in dd:
                btn_pick=ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient(rec))
                patient_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text(str(p.get("BillNumber","")))), ft.DataCell(ft.Text(p.get("PatientName",""))), ft.DataCell(btn_pick)]))
        page.update()
    def on_patient_submit(e):
        if last_patient_results: pick_patient(last_patient_results[0])
    def pick_patient(rec: dict):
        selected_patient["rec"]=rec
        patient_search.value=f"{rec.get('PatientName','')} — تذكرة {rec.get('BillNumber','')}"
        patient_table.rows.clear()
        t22_id=rec["ID"]
        bill_date_field.value=str(rec.get("BillDate","") or "")
        project_field.value=get_project_name_by_t22_id(t22_id)
        cost_center_field.value=get_costcenter_name_by_t22_id(t22_id)
        doctor_field.value=get_doctor_name_by_t22_id(t22_id)
        patient_search.update(); patient_table.update()
        bill_date_field.update(); project_field.update(); cost_center_field.update(); doctor_field.update()
    def on_item_search_change(e):
        q=(e.control.value or "").strip()
        item_table.rows.clear()
        if len(q) < 2: page.update(); return
        rows=_search_items_for_role(current_user.get("UsGuide","") or "", role_key, q) or []
        if not rows:
            item_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))]))
        else:
            for it in rows:
                btn=ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, r=it: pick_item_and_add(r))
                item_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text(it["ItemName"])), ft.DataCell(ft.Text(f"{float(it['EndUserPrice']):.2f}")), ft.DataCell(btn)]))
        page.update()
    def pick_item_and_add(rec: dict):
        if not selected_patient["rec"]: snack(page, "اختر مريضًا أولًا"); return
        try:
            q=int((qty_field.value or "1").strip())
            if q <= 0: snack(page, "الكمية يجب أن تكون أكبر من صفر"); return
        except Exception:
            snack(page, "الكمية غير صحيحة"); return
        price=float(rec["EndUserPrice"] or 0); total=price*q
        for ex in selected_items:
            if ex["guid"]==rec["CardGuide"]:
                ex["qty"]+=q; ex["total"]=ex["qty"]*ex["price"]; break
        else:
            selected_items.append({"guid":rec["CardGuide"], "name":rec["ItemName"], "qty":q, "price":price, "total":total, "issued_qty":0, "prev_return_qty":0})
        item_search.value=""; item_table.rows.clear(); qty_field.value="1"
        rebuild_selected_table(selected_table, total_lbl, selected_items); page.update(); snack(page, "تم إضافة الصنف", ok=True)
    def save_issue(_):
        if not selected_patient["rec"]: snack(page, "اختر مريضًا أولًا"); return
        if not selected_items: snack(page, "أضف أصنافًا أولًا"); return
        ok=_save_issue_like(role_key, type_guid_issue, selected_patient["rec"]["InvoiceGuide"], selected_items, current_user.get("UsGuide","") or "", save_notes)
        if ok:
            snack(page, "تم الحفظ والترحيل", ok=True)
            selected_items.clear(); selected_table.rows.clear(); update_total(total_lbl, selected_items)
            bill_date_field.value=""; project_field.value=""; cost_center_field.value=""; doctor_field.value=""
            selected_patient["rec"]=None; patient_search.value=""; patient_table.rows.clear(); page.update()
        else:
            snack(page, "فشل الحفظ — تأكد من ضبط المخزن في جدول 125")
    patient_search.on_change=on_patient_search_change
    patient_search.on_submit=on_patient_submit
    item_search.on_change=on_item_search_change
    return ft.Container(
        padding=14,
        content=ft.Column(spacing=16, controls=[
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                ft.Text(header_title, size=18, weight=ft.FontWeight.BOLD),
                ft.Container(bgcolor=ft.Colors.GREEN_600, border_radius=16, padding=ft.padding.symmetric(horizontal=10, vertical=6),
                    content=ft.Row(spacing=6, controls=[ft.Icon(header_icon, color=ft.Colors.WHITE, size=16), ft.Text("TBL085", color=ft.Colors.WHITE, size=12)])),
            ]),
            card("بيانات المريض", patient_search,
                 ft.Container(content=patient_table, height=220, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                 ft.Row(spacing=10, controls=[bill_date_field, project_field, cost_center_field, doctor_field])),
            card("الأصناف",
                 ft.Row(spacing=8, controls=[item_search, qty_field, ft.FilledButton("إضافة يدويًا", icon=ft.Icons.ADD, on_click=lambda _: None)]),
                 ft.Container(visible=False, content=ft.Text("")),
                 ft.Container(content=item_table, height=220, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                 ft.Divider(), ft.Text("الأصناف المحددة:", weight=ft.FontWeight.BOLD),
                 ft.Container(content=selected_table, height=260, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50, clip_behavior=ft.ClipBehavior.ANTI_ALIAS),
                 ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[total_lbl, ft.FilledButton("حفظ", icon=ft.Icons.SAVE, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE, on_click=save_issue)]),
            ),
        ]),
    )

def _build_return_ui(page, current_user, role_key, type_guid_issue, type_guid_return, header_title, save_notes):
    selected_patient={"rec":None}
    selected_items=[]
    last_patient_results=[]
    per_row_qty_fields={}
    patient_search=ft.TextField(label="بحث (رقم تذكرة / اسم / رقم ملف)", expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH)
    patient_table=ft.DataTable(columns=[ft.DataColumn(ft.Text("رقم التذكرة")), ft.DataColumn(ft.Text("اسم المريض")), ft.DataColumn(ft.Text("الإجراء"))], rows=[])
    items_table=ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("المصروف سابقًا")), ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("المرتجع الحالي")), ft.DataColumn(ft.Text("إجراء"))], rows=[])
    qty_field_global=ft.TextField(label="الكمية للمرتجع (افتراضي)", value="1", width=150, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
    selected_table=ft.DataTable(columns=[ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("المصروف سابقًا")), ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("المرتجع الحالي")), ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("الإجمالي")), ft.DataColumn(ft.Text("حذف"))], rows=[])
    total_lbl=ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)
    def on_patient_search_change(e):
        nonlocal last_patient_results
        q=(e.control.value or "").strip()
        patient_table.rows.clear(); last_patient_results=[]
        if len(q) < 2: page.update(); return
        rows=search_patients(q) or []
        seen=set(); dd=[]
        for r in rows:
            key=r.get("InvoiceGuide") or r.get("ID")
            if key not in seen: seen.add(key); dd.append(r)
        last_patient_results=dd
        if not dd:
            patient_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))]))
        else:
            for p in dd:
                btn_pick=ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient_for_return(rec))
                patient_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text(str(p.get("BillNumber","")))), ft.DataCell(ft.Text(p.get("PatientName",""))), ft.DataCell(btn_pick)]))
        page.update()
    def on_patient_submit(e):
        if last_patient_results: pick_patient_for_return(last_patient_results[0])
    def pick_patient_for_return(rec):
        selected_patient["rec"]=rec
        patient_search.value=f"{rec.get('PatientName','')} — تذكرة {rec.get('BillNumber','')}"
        patient_table.rows.clear()
        items_table.rows.clear(); per_row_qty_fields.clear()
        rows=get_issue_lines_summary(rec["InvoiceGuide"], type_guid_issue, type_guid_return) or []
        if not rows:
            items_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا يوجد صرف سابق"))]+[ft.DataCell(ft.Text(""))]*5))
        else:
            for it in rows:
                tf=ft.TextField(value=qty_field_global.value or "1", width=90, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
                per_row_qty_fields[it["CardGuide"]]=tf
                btn=ft.FilledButton("إرجاع", width=80, height=30, on_click=lambda _, r=it: add_return_line(r))
                items_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text(it["ItemName"])), ft.DataCell(ft.Text(f"{float(it['Price']):.2f}")), ft.DataCell(ft.Text(str(it["IssuedQty"]))), ft.DataCell(ft.Text(str(it["PrevReturnedQty"]))), ft.DataCell(tf), ft.DataCell(btn)]))
        patient_search.update(); patient_table.update(); items_table.update()
    def get_issue_lines_summary(invoice_guide: str, tg_issue: str, tg_return: str):
        cn=get_conn(CONN_STR)
        if not cn: return []
        try:
            cur=cn.cursor()
            cur.execute(
                """
                ;WITH Issued AS (
                    SELECT Q.Item01 AS ItemGuid, CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS IssuedQty,
                           CAST(ISNULL(MAX(Q.NumberValue2),0) AS float) AS Price
                    FROM dbo.TBL085 H WITH(NOLOCK)
                    JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                    WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                    GROUP BY Q.Item01
                ),
                Returned AS (
                    SELECT Q.Item01 AS ItemGuid, CAST(ISNULL(SUM(Q.NumberValue),0) AS float) AS ReturnedQty
                    FROM dbo.TBL085 H WITH(NOLOCK)
                    JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                    WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                    GROUP BY Q.Item01
                )
                SELECT T7.CardGuide, COALESCE(T7.ProductName, T7.LatinName) AS ItemName,
                       CAST(ISNULL(I.Price,0) AS float) AS Price,
                       CAST(ISNULL(I.IssuedQty,0) AS float) AS IssuedQty,
                       CAST(ISNULL(R.ReturnedQty,0) AS float) AS PrevReturnedQty
                FROM Issued I
                LEFT JOIN Returned R ON R.ItemGuid = I.ItemGuid
                LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = I.ItemGuid
                ORDER BY ItemName;
                """,
                (invoice_guide, tg_issue, invoice_guide, tg_return),
            )
            cols=[d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        except Exception as ex:
            logging.error("get_issue_lines_summary error: %s", ex); return []
        finally:
            try: cn.close()
            except: pass
    def add_return_line(rec):
        try:
            tf=per_row_qty_fields.get(rec["CardGuide"])
            q_str=(tf.value if tf else qty_field_global.value) or "1"
            q=int(q_str.strip())
            if q<=0: snack(page, "الكمية يجب أن تكون > 0"); return
        except Exception:
            snack(page, "الكمية غير صحيحة"); return
        issued=float(rec.get("IssuedQty") or 0); prev_ret=float(rec.get("PrevReturnedQty") or 0)
        max_ret=max(0.0, issued - prev_ret)
        if q>max_ret: snack(page, f"لا يمكن إرجاع أكثر من {max_ret} للصنف المحدد"); return
        price=float(rec.get("Price") or 0); total=price*q
        for ex in selected_items:
            if ex["guid"]==rec["CardGuide"]:
                ex["qty"]+=q; ex["total"]=ex["qty"]*ex["price"]; break
        else:
            selected_items.append({"guid":rec["CardGuide"], "name":rec["ItemName"], "qty":q, "price":price, "total":total, "issued_qty":issued, "prev_return_qty":prev_ret})
        rebuild_selected_table(selected_table, total_lbl, selected_items); page.update()
    def save_return(_):
        if not selected_patient["rec"]: snack(page, "اختر تذكرة مريض أولًا"); return
        if not selected_items: snack(page, "أضف أصنافًا للمرتجع"); return
        ok=_save_return_like(role_key, type_guid_return, selected_patient["rec"]["InvoiceGuide"], selected_items, current_user.get("UsGuide","") or "", save_notes)
        if ok:
            snack(page, "تم حفظ المرتجع", ok=True)
            selected_items.clear(); selected_table.rows.clear(); update_total(total_lbl, selected_items)
            items_table.rows.clear(); patient_table.rows.clear(); patient_search.value=""; selected_patient["rec"]=None; page.update()
        else:
            snack(page, "فشل حفظ المرتجع — تأكد من ضبط المخزن في جدول 125")
    patient_search.on_change=on_patient_search_change
    patient_search.on_submit=on_patient_submit
    return ft.Container(
        padding=14,
        content=ft.Column(spacing=16, controls=[
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                ft.Text(header_title, size=18, weight=ft.FontWeight.BOLD),
                ft.Container(bgcolor=ft.Colors.AMBER_700, border_radius=16, padding=ft.padding.symmetric(horizontal=10, vertical=6),
                    content=ft.Row(spacing=6, controls=[ft.Icon(ft.Icons.RESTORE, color=ft.Colors.WHITE, size=16), ft.Text("TBL085", color=ft.Colors.WHITE, size=12)])),
            ]),
            card("اختيار التذكرة", patient_search,
                 ft.Container(content=patient_table, height=200, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
            card("الأصناف المصروفة سابقًا",
                 ft.Row(spacing=8, controls=[qty_field_global]),
                 ft.Container(content=ft.ListView(controls=[items_table], auto_scroll=False, expand=True), height=280, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
            card("سطور المرتجع",
                 ft.Container(content=ft.ListView(controls=[selected_table], auto_scroll=False, expand=True), height=280, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                 ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[ total_lbl, ft.FilledButton("حفظ المرتجع", icon=ft.Icons.SAVE, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE, on_click=save_return) ])),
        ]),
    )

def make_issue_tab(page, current_user):
    return _build_issue_ui(
        page=page,
        current_user=current_user,
        role_key=ROLE_PHARM,
        type_guid_issue=TYPEGUID_PHARM_ISSUE,
        header_title="صرف صيدلية (مرضى)",
        header_icon=Icons.LOCAL_PHARMACY,
        save_notes="صرف صيدلية (Flet)",
    )

def make_return_tab(page, current_user):
    return _build_return_ui(
        page=page,
        current_user=current_user,
        role_key=ROLE_PHARM,
        type_guid_issue=TYPEGUID_PHARM_ISSUE,
        type_guid_return=TYPEGUID_PHARM_RETURN,
        header_title="مرتجع صيدلية (مرضى)",
        save_notes="مرتجع صيدلية (Flet)",
    )
