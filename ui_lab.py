# -*- coding: utf-8 -*-
import flet as ft
import logging
from db_core import get_conn
from config import CONN_STR, MAIN_GUID_ADMISSION, PHARMACY_GROUPS_MAIN, TYPEGUID_PHARM_ISSUE, TYPEGUID_PHARM_RETURN, STORE_PHARMACY_GUID
from ui_helpers import card, snack, rebuild_selected_table, update_total

# دوال البحث المباشرة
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

def search_items(token: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        like = f"%{token}%"
        sql = """
            SELECT TOP 30 T7.CardGuide,
                COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ItemName,
                CAST(ISNULL(T7.EndUserPrice,0) AS float) AS EndUserPrice
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE T7.GroupGuid IN (SELECT CardGuide FROM dbo.TBL006 WITH(NOLOCK) WHERE MainGuide = ?)
                AND ((T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                    OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?)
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

def get_project_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("SELECT TOP 1 P.ProjectName FROM dbo.TBL022 AS T22 WITH(NOLOCK) JOIN dbo.TBL049 AS P WITH(NOLOCK) ON P.CardGuide = T22.Project WHERE T22.ID = ?;", (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass

def get_costcenter_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("SELECT TOP 1 C.CostCenter FROM dbo.TBL022 AS T22 WITH(NOLOCK) JOIN dbo.TBL005 AS C WITH(NOLOCK) ON C.CardGuide = T22.CostCenter WHERE T22.ID = ?;", (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass

def get_doctor_name_by_t22_id(t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn: return ""
    try:
        cur = cn.cursor()
        cur.execute("SELECT TOP 1 D.AgentName FROM dbo.TBL022 AS T22 WITH(NOLOCK) JOIN dbo.TBL016 AS D WITH(NOLOCK) ON D.CardGuide = T22.DoctorGuide WHERE T22.ID = ?;", (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try: cn.close()
        except: pass

# دوال الحفظ للصيدلية
def save_issue_to_archive_and_post(invoice_guide: str, items: list, user_guide: str, notes: str = "") -> bool:
    if not items:
        return False
    cn = get_conn(CONN_STR)
    if not cn:
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        
        # إنشاء GUID جديد للأرشيف
        archive_guid = str(uuid.uuid4())
        
        # إدراج الرأس في TBL085
        sql_085 = """
            INSERT INTO dbo.TBL085 (CardGuide, TypeGuide, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        cur.execute(sql_085, (
            archive_guid, TYPEGUID_PHARM_ISSUE, invoice_guide, STORE_PHARMACY_GUID, 
            notes, datetime.now(), user_guide, total_sum
        ))
        
        # إدراج الأسطر في TBL093
        sql_093 = """
            INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2)
            VALUES (?, ?, ?, ?, ?)
        """
        for item in items:
            cur.execute(sql_093, (
                archive_guid, item["guid"], float(item["qty"]), 
                float(item["total"]), float(item["price"])
            ))
        
        # محاولة استدعاء الإجراء المخزن
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except:
            logging.warning("SP_Addpharmacyservices not available")
        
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

def save_pharm_return(invoice_guide: str, items: list, user_guide: str, notes: str = "مرتجع صيدلية (Flet)") -> bool:
    if not items:
        return False
    cn = get_conn(CONN_STR)
    if not cn:
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        
        archive_guid = str(uuid.uuid4())
        
        sql_085 = """
            INSERT INTO dbo.TBL085 (CardGuide, TypeGuide, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        cur.execute(sql_085, (
            archive_guid, TYPEGUID_PHARM_RETURN, invoice_guide, STORE_PHARMACY_GUID, 
            notes, datetime.now(), user_guide, total_sum
        ))
        
        sql_093 = """
            INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2)
            VALUES (?, ?, ?, ?, ?)
        """
        for item in items:
            cur.execute(sql_093, (
                archive_guid, item["guid"], float(item["qty"]), 
                float(item["total"]), float(item["price"])
            ))
        
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except:
            logging.warning("SP_Addpharmacyservices not available")
        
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

def get_issue_lines_summary(invoice_guide: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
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
        """, (invoice_guide, TYPEGUID_PHARM_ISSUE, invoice_guide, TYPEGUID_PHARM_RETURN))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("get_issue_lines_summary error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# استيراد المكتبات المطلوبة في الأعلى
import uuid
from datetime import datetime

# الآن دوال الواجهة الأساسية
def make_issue_tab(page: ft.Page, current_user: dict):
    selected_patient = {"rec": None}
    selected_items = []

    # ويدجتس البحث عن المرضى
    patient_search = ft.TextField(
        label="بحث (رقم تذكرة / اسم / رقم ملف)",
        expand=True,
        text_align=ft.TextAlign.RIGHT,
        suffix_icon=ft.Icons.SEARCH,
    )
    patient_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("رقم التذكرة")),
            ft.DataColumn(ft.Text("اسم المريض")),
            ft.DataColumn(ft.Text("الإجراء")),
        ],
        rows=[],
    )
    bill_date_field = ft.TextField(label="تاريخ التذكرة", read_only=True, expand=True)
    project_field = ft.TextField(label="المشروع", read_only=True, expand=True)
    cost_center_field = ft.TextField(label="مركز الكلفة", read_only=True, expand=True)
    doctor_field = ft.TextField(label="الطبيب", read_only=True, expand=True)

    # ويدجتس البحث عن الأصناف
    item_search = ft.TextField(
        label="بحث صنف / باركود",
        expand=True,
        text_align=ft.TextAlign.RIGHT,
        suffix_icon=ft.Icons.SEARCH,
    )
    item_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف")),
            ft.DataColumn(ft.Text("سعر المستهلك")),
            ft.DataColumn(ft.Text("الإجراء")),
        ],
        rows=[],
    )
    qty_field = ft.TextField(
        label="الكمية", value="1", width=90, text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER
    )

    # جدول الأصناف المحددة
    selected_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("المصروف سابقًا")),
            ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("الكمية")),
            ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("الإجمالي")),
            ft.DataColumn(ft.Text("حذف")),
        ],
        rows=[],
    )
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)

    # أحداث البحث عن المرضى
    def on_patient_search_change(e):
        q = e.control.value or ""
        patient_table.rows.clear()
        if len(q.strip()) < 2:
            page.update()
            return
        rows = search_patients(q)
        if not rows:
            patient_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))
            ]))
        else:
            for p in rows:
                btn_pick = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient(rec))
                patient_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(p.get("BillNumber", "")))),
                    ft.DataCell(ft.Text(p.get("PatientName", ""))),
                    ft.DataCell(btn_pick),
                ]))
        page.update()

    def pick_patient(rec: dict):
        selected_patient["rec"] = rec
        t22_id = rec["ID"]
        bill_date_field.value = str(rec.get("BillDate", "") or "")
        project_field.value = get_project_name_by_t22_id(t22_id)
        cost_center_field.value = get_costcenter_name_by_t22_id(t22_id)
        doctor_field.value = get_doctor_name_by_t22_id(t22_id)
        page.update()

    # أحداث البحث عن الأصناف
    def on_item_search_change(e):
        q = e.control.value or ""
        item_table.rows.clear()
        if len(q.strip()) < 2:
            page.update()
            return
        rows = search_items(q)
        if not rows:
            item_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))
            ]))
        else:
            for it in rows:
                btn = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, r=it: pick_item_and_add(r))
                item_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(it["ItemName"])),
                    ft.DataCell(ft.Text(f'{float(it["EndUserPrice"]):.2f}')),
                    ft.DataCell(btn),
                ]))
        page.update()

    def pick_item_and_add(rec: dict):
        if not selected_patient["rec"]:
            snack(page, "اختر مريضًا أولًا")
            return
        try:
            q = int((qty_field.value or "1").strip())
            if q <= 0:
                snack(page, "الكمية يجب أن تكون أكبر من صفر")
                return
        except Exception:
            snack(page, "الكمية غير صحيحة")
            return
        price = float(rec["EndUserPrice"] or 0)
        total = price * q
        for ex in selected_items:
            if ex["guid"] == rec["CardGuide"]:
                ex["qty"] += q
                ex["total"] = ex["qty"] * ex["price"]
                break
        else:
            selected_items.append({
                "guid": rec["CardGuide"], "name": rec["ItemName"], "qty": q,
                "price": price, "total": total, "issued_qty": 0, "prev_return_qty": 0
            })
        item_search.value = ""
        item_table.rows.clear()
        qty_field.value = "1"
        rebuild_selected_table(selected_table, total_lbl, selected_items)
        page.update()
        snack(page, "تم إضافة الصنف", ok=True)

    def save_issue(_):
        if not selected_patient["rec"]:
            snack(page, "اختر مريضًا أولًا")
            return
        if not selected_items:
            snack(page, "أضف أصنافًا أولًا")
            return
        ok = save_issue_to_archive_and_post(
            selected_patient["rec"]["InvoiceGuide"], selected_items, current_user["UsGuide"] or "", "صرف صيدلية (Flet)"
        )
        if ok:
            snack(page, "تم الحفظ والترحيل", ok=True)
            selected_items.clear()
            selected_table.rows.clear()
            update_total(total_lbl, selected_items)
            bill_date_field.value = ""
            project_field.value = ""
            cost_center_field.value = ""
            doctor_field.value = ""
            selected_patient["rec"] = None
            patient_search.value = ""
            patient_table.rows.clear()
            page.update()
        else:
            snack(page, "فشل الحفظ — راجع السجل")

    patient_search.on_change = on_patient_search_change
    item_search.on_change = on_item_search_change

    # التخطيط
    return ft.Container(
        padding=14,
        content=ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("صرف صيدلية (مرضى)", size=18, weight=ft.FontWeight.BOLD),
                        ft.Container(
                            bgcolor=ft.Colors.GREEN_600, border_radius=16,
                            padding=ft.padding.symmetric(horizontal=10, vertical=6),
                            content=ft.Row(spacing=6, controls=[
                                ft.Icon(ft.Icons.LOCAL_PHARMACY, color=ft.Colors.WHITE, size=16),
                                ft.Text("TBL085", color=ft.Colors.WHITE, size=12),
                            ]),
                        ),
                    ],
                ),
                card("بيانات المريض", patient_search,
                    ft.Container(content=patient_table, height=220, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                    ft.Row(spacing=10, controls=[bill_date_field, project_field, cost_center_field, doctor_field])),
                card("الأصناف",
                    ft.Row(spacing=8, controls=[item_search, qty_field,
                            ft.FilledButton("إضافة يدويًا", icon=ft.Icons.ADD, on_click=lambda _: None)]),
                    ft.Container(visible=False, content=ft.Text("")),
                    ft.Container(content=item_table, height=220, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                    ft.Divider(), ft.Text("الأصناف المحددة:", weight=ft.FontWeight.BOLD),
                    ft.Container(content=selected_table, height=260, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50, clip_behavior=ft.ClipBehavior.ANTI_ALIAS),
                    ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[
                        total_lbl, ft.FilledButton("حفظ", icon=ft.Icons.SAVE, bgcolor=ft.Colors.BLUE_700,
                                                color=ft.Colors.WHITE, on_click=save_issue)
                    ])),
            ],
        ),
    )

def make_return_tab(page: ft.Page, current_user: dict):
    # كود المرتجع الكامل
    selected_patient = {"rec": None}
    selected_items = []

    patient_search = ft.TextField(
        label="بحث (رقم تذكرة / اسم / رقم ملف)", expand=True,
        text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH,
    )
    patient_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("رقم التذكرة")), ft.DataColumn(ft.Text("اسم المريض")), ft.DataColumn(ft.Text("الإجراء"))],
        rows=[],
    )
    items_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("السعر")),
            ft.DataColumn(ft.Text("المصروف سابقًا")), ft.DataColumn(ft.Text("مرتجع سابق")),
            ft.DataColumn(ft.Text("المرتجع الحالي")), ft.DataColumn(ft.Text("إجراء")),
        ],
        rows=[],
    )
    qty_field_global = ft.TextField(label="الكمية للمرتجع (افتراضي)", value="1", width=150,
                                   text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
    selected_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف")), ft.DataColumn(ft.Text("المصروف سابقًا")),
            ft.DataColumn(ft.Text("مرتجع سابق")), ft.DataColumn(ft.Text("المرتجع الحالي")),
            ft.DataColumn(ft.Text("السعر")), ft.DataColumn(ft.Text("الإجمالي")),
            ft.DataColumn(ft.Text("حذف")),
        ],
        rows=[],
    )
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)
    per_row_qty_fields = {}

    def on_patient_search_change(e):
        q = e.control.value or ""
        patient_table.rows.clear()
        if len(q.strip()) < 2:
            page.update()
            return
        rows = search_patients(q)
        if not rows:
            patient_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))
            ]))
        else:
            for p in rows:
                btn_pick = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient_for_return(rec))
                patient_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(p.get("BillNumber", "")))),
                    ft.DataCell(ft.Text(p.get("PatientName", ""))),
                    ft.DataCell(btn_pick),
                ]))
        page.update()

    def pick_patient_for_return(rec):
        selected_patient["rec"] = rec
        items_table.rows.clear()
        per_row_qty_fields.clear()
        rows = get_issue_lines_summary(rec["InvoiceGuide"])
        if not rows:
            items_table.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا يوجد صرف سابق"))] + [ft.DataCell(ft.Text(""))]*5))
        else:
            for it in rows:
                tf = ft.TextField(value=qty_field_global.value or "1", width=90,
                                 text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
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
                snack(page, "الكمية يجب أن تكون > 0")
                return
        except Exception:
            snack(page, "الكمية غير صحيحة")
            return
        issued = float(rec.get("IssuedQty") or 0)
        prev_ret = float(rec.get("PrevReturnedQty") or 0)
        max_ret = max(0.0, issued - prev_ret)
        if q > max_ret:
            snack(page, f"لا يمكن إرجاع أكثر من {max_ret} للصنف المحدد")
            return
        price = float(rec.get("Price") or 0)
        total = price * q
        for ex in selected_items:
            if ex["guid"] == rec["CardGuide"]:
                ex["qty"] += q
                ex["total"] = ex["qty"] * ex["price"]
                break
        else:
            selected_items.append({
                "guid": rec["CardGuide"], "name": rec["ItemName"], "qty": q,
                "price": price, "total": total, "issued_qty": issued, "prev_return_qty": prev_ret
            })
        rebuild_selected_table(selected_table, total_lbl, selected_items)
        page.update()

    def save_return(_):
        if not selected_patient["rec"]:
            snack(page, "اختر تذكرة مريض أولًا")
            return
        if not selected_items:
            snack(page, "أضف أصنافًا للمرتجع")
            return
        ok = save_pharm_return(
            selected_patient["rec"]["InvoiceGuide"], selected_items, current_user["UsGuide"] or "", "مرتجع صيدلية (Flet)"
        )
        if ok:
            snack(page, "تم حفظ المرتجع", ok=True)
            selected_items.clear()
            selected_table.rows.clear()
            update_total(total_lbl, selected_items)
            items_table.rows.clear()
            patient_table.rows.clear()
            patient_search.value = ""
            selected_patient["rec"] = None
            page.update()
        else:
            snack(page, "فشل حفظ المرتجع")

    patient_search.on_change = on_patient_search_change

    return ft.Container(
        padding=14,
        content=ft.Column(
            spacing=16,
            controls=[
                ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                    ft.Text("مرتجع صيدلية (مرضى)", size=18, weight=ft.FontWeight.BOLD),
                    ft.Container(bgcolor=ft.Colors.AMBER_700, border_radius=16,
                               padding=ft.padding.symmetric(horizontal=10, vertical=6),
                               content=ft.Row(spacing=6, controls=[
                                   ft.Icon(ft.Icons.RESTORE, color=ft.Colors.WHITE, size=16),
                                   ft.Text("TBL085", color=ft.Colors.WHITE, size=12)]))]),
                card("اختيار التذكرة", patient_search,
                    ft.Container(content=patient_table, height=200, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
                card("الأصناف المصروفة سابقًا", ft.Row(spacing=8, controls=[qty_field_global]),
                    ft.Container(content=ft.ListView(controls=[items_table], auto_scroll=False, expand=True),
                                height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
                card("سطور المرتجع",
                    ft.Container(content=ft.ListView(controls=[selected_table], auto_scroll=False, expand=True),
                                height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                                border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                    ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[
                        total_lbl, ft.FilledButton("حفظ المرتجع", icon=ft.Icons.SAVE, bgcolor=ft.Colors.BLUE_700,
                                                color=ft.Colors.WHITE, on_click=save_return)
                    ])),
            ],
        ),
    )