# -*- coding: utf-8 -*-
import re
import uuid
import logging
from datetime import datetime
import flet as ft
import sys, inspect

# يظهر مسار الملف الحقيقي في اللوج — مفيد للتأكد أنك على ui_serv.py الصحيح
try:
    logging.info("ui_serv: loaded from %s", inspect.getfile(sys.modules[__name__]))
except Exception as _ex:
    logging.info("ui_serv: loaded (path unknown)")

from db_core import get_conn
from config import (
    CONN_STR,
    MAIN_GUID_ADMISSION,
    ROLE_SERV,             # ← يجب أن تكون "SERV" في config.py
    TYPEGUID_SERV_ISSUE,   # ← GUID نوع حركة صرف خدمات
)
from ui_helpers import card, snack, rebuild_selected_table, update_total


# ========= أدوات مساعدة عامة =========

def _is_guid(s: str) -> bool:
    if not s:
        return False
    return bool(re.fullmatch(r"[0-9A-Fa-f]{8}-([0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}", str(s).strip()))

def _extract_guid(s: str) -> str:
    if not s:
        return ""
    m = re.search(r"[0-9A-Fa-f]{8}-([0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}", str(s))
    return m.group(0) if m else ""

def _role_matches(raw_role: str, role_prefix: str) -> bool:
    # نقبل سطر بدون Role (عام)، أو Role يبدأ بـ SERV، أو يحتوي كلمة "خدم"
    if raw_role is None or str(raw_role).strip() == "":
        return True
    r = str(raw_role).strip()
    base = r.upper()
    for sep in ("=", "-", "|", ":", ",", " "):
        if sep in base:
            base = base.split(sep, 1)[0].strip()
            break
    if base.startswith((role_prefix or "").upper()):
        return True
    if "خدم" in r:  # يشمل "خدمات"
        return True
    return False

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

def _fetch_user_groups(user_guide: str, role_prefix: str):
    """
    يقرأ Item_Group الخاصة بدور الخدمات للمستخدم من TBL125.
    (لا يوجد Store_Group للخدمات هنا).
    """
    groups = []
    ug = _extract_guid(user_guide)
    if not ug:
        logging.error("_fetch_user_groups: user_guide غير صالح: %r", user_guide)
        return groups

    cn = get_conn(CONN_STR)
    if not cn:
        return groups

    try:
        cur = cn.cursor()
        cur.execute(
            """
            SELECT
                CONVERT(varchar(1000), Item_Group)  AS Item_Group,
                CONVERT(varchar(100),  Role)        AS Role
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE CONVERT(varchar(36), MainGuide) = ?
            """,
            (ug,),
        )
        for g, r in cur.fetchall():
            if not _role_matches(r, role_prefix):
                continue
            g_str = str(g or "")
            if g_str:
                for p in re.split(r"[;,\u060C|\s]+", g_str):
                    p = p.strip()
                    if _is_guid(p) and p not in groups:
                        groups.append(p)
    except Exception as ex:
        logging.error("_fetch_user_groups error: %s", ex)
    finally:
        try:
            cn.close()
        except:
            pass

    logging.info("SERV TBL125 -> groups=%s", groups)
    return groups


# ========= بحث المرضى/الخدمات =========

def search_patients(token: str):
    cn = get_conn(CONN_STR)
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

def search_services(token: str, group_guids: list[str]):
    """
    فلترة خدمات حسب مجموعات المستخدم من TBL125.
    """
    if not group_guids:
        return []
    group_guids = [g for g in group_guids if _is_guid(g)]
    if not group_guids:
        return []

    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        like = f"%{token}%"
        ph = ",".join("?" * len(group_guids))
        sql = f"""
            SELECT TOP 30
                T7.CardGuide,
                COALESCE(T7.ProductName, T7.LatinName, CAST(T7.CardGuide AS nvarchar(50))) AS ServiceName,
                CAST(ISNULL(T7.EndUserPrice,0) AS float) AS Price
            FROM dbo.TBL007 AS T7 WITH(NOLOCK)
            WHERE T7.GroupGuid IN ({ph})
              AND (
                    (T7.ProductName LIKE ? OR T7.LatinName LIKE ?)
                 OR CAST(ISNULL(T7.Barcode,'') AS nvarchar(50)) LIKE ?
              )
            ORDER BY ServiceName;
        """
        cur = cn.cursor()
        params = list(group_guids) + [like, like, like]
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_services error: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass


def _name_by_t22(sql: str, t22_id: int) -> str:
    cn = get_conn(CONN_STR)
    if not cn:
        return ""
    try:
        cur = cn.cursor()
        cur.execute(sql, (t22_id,))
        r = cur.fetchone()
        return r[0] if r and r[0] else ""
    finally:
        try:
            cn.close()
        except:
            pass

def get_project_name_by_t22_id(t22_id: int) -> str:
    return _name_by_t22(
        "SELECT TOP 1 P.ProjectName FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
        "JOIN dbo.TBL049 AS P WITH(NOLOCK) ON P.CardGuide = T22.Project "
        "WHERE T22.ID = ?;", t22_id
    )

def get_costcenter_name_by_t22_id(t22_id: int) -> str:
    return _name_by_t22(
        "SELECT TOP 1 C.CostCenter FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
        "JOIN dbo.TBL005 AS C WITH(NOLOCK) ON C.CardGuide = T22.CostCenter "
        "WHERE T22.ID = ?;", t22_id
    )

def get_doctor_name_by_t22_id(t22_id: int) -> str:
    return _name_by_t22(
        "SELECT TOP 1 D.AgentName FROM dbo.TBL022 AS T22 WITH(NOLOCK) "
        "JOIN dbo.TBL016 AS D WITH(NOLOCK) ON D.CardGuide = T22.DoctorGuide "
        "WHERE T22.ID = ?;", t22_id
    )


# ========= الحفظ (صرف خدمات) =========

def save_service_issue_to_archive(
    invoice_guide: str, items: list, user_guide: str,
    notes: str = "صرف خدمات (Flet)"
) -> bool:
    """
    يحجز رأس في TBL085 بنوع TYPEGUID_SERV_ISSUE بدون Store،
    ويدرج التفاصيل في TBL093 بنفس بنية المستلزمات (MainGuide/Item01/NumberValue...).
    """
    if not items:
        return False

    cn = get_conn(CONN_STR)
    if not cn:
        return False

    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = str(uuid.uuid4())
        card_no = _reserve_card_number(cur, TYPEGUID_SERV_ISSUE)

        # رأس الأرشيف للخدمات (بدون Store)
        cur.execute(
            """
            INSERT INTO dbo.TBL085
                (CardGuide, TypeGuide, CardNumber, InvoiceGuide, Notes, DateValue02, UserGuide, NumberValue)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                archive_guid, TYPEGUID_SERV_ISSUE, card_no,
                invoice_guide, notes, datetime.now(), user_guide, total_sum,
            ),
        )

        # التفاصيل
        for item in items:
            cur.execute(
                """
                INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    archive_guid,
                    item["guid"],
                    float(item["qty"]),
                    float(item["total"]),
                    float(item["price"]),
                ),
            )

        cn.commit()
        return True

    except Exception as ex:
        logging.error("save_service_issue_to_archive error: %s", ex)
        try:
            cn.rollback()
        except:
            pass
        return False
    finally:
        try:
            cn.close()
        except:
            pass


# ========= واجهة صرف خدمات =========

def make_services_issue_tab(page: ft.Page, current_user: dict):
    groups = _fetch_user_groups(current_user.get("UsGuide") or "", ROLE_SERV)
    logging.info("SERV Issue: groups=%s", groups)

    selected_patient = {"rec": None}
    selected_items = []
    last_patient_results = []

    # لو مفيش مجموعات، منعرض رسالة واضحة (بدون STORE_GROUP)
    if not groups:
        return ft.Container(
            padding=14,
            content=ft.Column(
                spacing=16,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("صرف خدمات", size=18, weight=ft.FontWeight.BOLD),
                            ft.Container(
                                bgcolor=ft.Colors.BLUE_50, border_radius=16, padding=ft.padding.symmetric(10, 6),
                                content=ft.Row(spacing=6, controls=[
                                    ft.Icon(ft.Icons.MEDICAL_SERVICES, size=16, color=ft.Colors.BLUE_900),
                                    ft.Text("TBL085", size=12, color=ft.Colors.BLUE_900),
                                    ft.Text("ui_serv.py", size=11, color=ft.Colors.GREY_700),  # ← تمييز
                                ])
                            ),
                        ],
                    ),
                    ft.Container(
                        bgcolor=ft.Colors.AMBER_100, border_radius=8, padding=14,
                        content=ft.Column([
                            ft.Text("لا يمكن المتابعة:"),
                            ft.Text("- لا توجد مجموعات خدمات (Item_Group) مرتبطة بدور الخدمات لهذا المستخدم.")
                        ])
                    ),
                ],
            ),
        )

    # واجهات
    patient_search = ft.TextField(
        label="بحث (رقم تذكرة / اسم / رقم ملف)",
        expand=True, text_align=ft.TextAlign.RIGHT,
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
    bill_date_field   = ft.TextField(label="تاريخ التذكرة", read_only=True, expand=True)
    project_field     = ft.TextField(label="المشروع", read_only=True, expand=True)
    cost_center_field = ft.TextField(label="مركز الكلفة", read_only=True, expand=True)
    doctor_field      = ft.TextField(label="الطبيب", read_only=True, expand=True)

    service_search = ft.TextField(
        label="بحث خدمة / باركود",
        expand=True, text_align=ft.TextAlign.RIGHT,
        suffix_icon=ft.Icons.SEARCH,
    )
    service_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الخدمة")),
            ft.DataColumn(ft.Text("السعر")),
            ft.DataColumn(ft.Text("الإجراء")),
        ],
        rows=[],
    )
    qty_field = ft.TextField(
        label="الكمية", value="1", width=90,
        text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER
    )

    selected_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الخدمة")),
            ft.DataColumn(ft.Text("المصروف سابقًا")),
            ft.DataColumn(ft.Text("مرتجع سابق")),
            ft.DataColumn(ft.Text("الكمية")),
            ft.DataColumn(ft.Text("السعر")),
            ft.DataColumn(ft.Text("الإجمالي")),
            ft.DataColumn(ft.Text("حذف")),
        ],
        rows=[],
    )
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)

    # أحداث
    def on_patient_search_change(e):
        nonlocal last_patient_results
        q = (e.control.value or "").strip()
        patient_table.rows.clear()
        last_patient_results = []
        if len(q) < 2:
            page.update()
            return

        rows = search_patients(q) or []
        # إزالة التكرار
        seen = set(); dedup = []
        for r in rows:
            key = r.get("InvoiceGuide") or r.get("ID")
            if key not in seen:
                seen.add(key); dedup.append(r)
        rows = dedup
        last_patient_results = rows[:]

        if not rows:
            patient_table.rows.append(
                ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))])
            )
        else:
            for p in rows:
                btn = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, rec=p: pick_patient(rec))
                patient_table.rows.append(
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text(str(p.get("BillNumber", "")))),
                        ft.DataCell(ft.Text(p.get("PatientName", ""))),
                        ft.DataCell(btn),
                    ])
                )
        page.update()

    def on_patient_submit(e):
        if last_patient_results:
            pick_patient(last_patient_results[0])

    def pick_patient(rec: dict):
        selected_patient["rec"] = rec
        patient_search.value = f"{rec.get('PatientName','')} — تذكرة {rec.get('BillNumber','')}"
        patient_table.rows.clear()

        t22_id = rec["ID"]
        bill_date_field.value   = str(rec.get("BillDate", "") or "")
        project_field.value     = get_project_name_by_t22_id(t22_id)
        cost_center_field.value = get_costcenter_name_by_t22_id(t22_id)
        doctor_field.value      = get_doctor_name_by_t22_id(t22_id)

        patient_search.update(); patient_table.update()
        bill_date_field.update(); project_field.update()
        cost_center_field.update(); doctor_field.update()

    def on_service_search_change(e):
        q = (e.control.value or "").strip()
        service_table.rows.clear()
        if len(q) < 2:
            page.update()
            return
        rows = search_services(q, groups) or []
        if not rows:
            service_table.rows.append(
                ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))])
            )
        else:
            for it in rows:
                btn = ft.FilledButton("اختيار", width=80, height=30, on_click=lambda _, r=it: pick_service_and_add(r))
                service_table.rows.append(
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text(it["ServiceName"])),
                        ft.DataCell(ft.Text(f"{float(it['Price']):.2f}")),
                        ft.DataCell(btn),
                    ])
                )
        page.update()

    def pick_service_and_add(rec: dict):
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

        price = float(rec["Price"] or 0)
        total = price * q

        for ex in selected_items:
            if ex["guid"] == rec["CardGuide"]:
                ex["qty"] += q
                ex["total"] = ex["qty"] * ex["price"]
                break
        else:
            selected_items.append({
                "guid": rec["CardGuide"],
                "name": rec["ServiceName"],
                "qty": q,
                "price": price,
                "total": total,
                "issued_qty": 0,
                "prev_return_qty": 0
            })

        service_search.value = ""
        service_table.rows.clear()
        qty_field.value = "1"
        rebuild_selected_table(selected_table, total_lbl, selected_items)
        page.update()
        snack(page, "تم إضافة الخدمة", ok=True)

    def save_issue(_):
        if not selected_patient["rec"]:
            snack(page, "اختر مريضًا أولًا")
            return
        if not selected_items:
            snack(page, "أضف خدمات أولًا")
            return

        ok = save_service_issue_to_archive(
            selected_patient["rec"]["InvoiceGuide"],
            selected_items,
            current_user.get("UsGuide") or "",
            "صرف خدمات (Flet)"
        )
        if ok:
            snack(page, "تم الحفظ", ok=True)
            selected_items.clear()
            selected_table.rows.clear()
            update_total(total_lbl, selected_items)
            bill_date_field.value = project_field.value = ""
            cost_center_field.value = doctor_field.value = ""
            selected_patient["rec"] = None
            patient_search.value = ""
            patient_table.rows.clear()
            page.update()
        else:
            snack(page, "فشل الحفظ — راجع السجل")

    # ربط الأحداث
    patient_search.on_change = on_patient_search_change
    patient_search.on_submit = on_patient_submit
    service_search.on_change  = on_service_search_change

    # التخطيط
    return ft.Container(
        padding=14,
        content=ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("صرف خدمات", size=18, weight=ft.FontWeight.BOLD),
                        ft.Container(
                            bgcolor=ft.Colors.BLUE_50,
                            border_radius=16,
                            padding=ft.padding.symmetric(10, 6),
                            content=ft.Row(
                                spacing=6,
                                controls=[
                                    ft.Icon(ft.Icons.MEDICAL_SERVICES, size=16, color=ft.Colors.BLUE_900),
                                    ft.Text("TBL085", size=12, color=ft.Colors.BLUE_900),
                                    ft.Text("ui_serv.py", size=11, color=ft.Colors.GREY_700),  # ← تمييز
                                ]
                            ),
                        ),
                    ],
                ),
                card(
                    "بيانات المريض",
                    patient_search,
                    ft.Container(
                        content=patient_table,
                        height=220,
                        border=ft.border.all(1, ft.Colors.GREY_300),
                        border_radius=6,
                        padding=5,
                        bgcolor=ft.Colors.GREY_50
                    ),
                    ft.Row(spacing=10, controls=[bill_date_field, project_field, cost_center_field, doctor_field]),
                ),
                card(
                    "الخدمات",
                    ft.Row(spacing=8, controls=[
                        service_search, qty_field,
                        ft.FilledButton("إضافة يدويًا", icon=ft.Icons.ADD, on_click=lambda _: None)
                    ]),
                    ft.Container(visible=False, content=ft.Text("")),
                    ft.Container(
                        content=service_table,
                        height=220,
                        border=ft.border.all(1, ft.Colors.GREY_300),
                        border_radius=6,
                        padding=5,
                        bgcolor=ft.Colors.GREY_50
                    ),
                    ft.Divider(),
                    ft.Text("الخدمات المحددة:", weight=ft.FontWeight.BOLD),
                    ft.Container(
                        content=selected_table,
                        height=260,
                        border=ft.border.all(1, ft.Colors.GREY_300),
                        border_radius=6,
                        padding=5,
                        bgcolor=ft.Colors.GREY_50,
                        clip_behavior=ft.ClipBehavior.ANTI_ALIAS
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.END, spacing=20,
                        controls=[
                            total_lbl,
                            ft.FilledButton(
                                "حفظ",
                                icon=ft.Icons.SAVE,
                                bgcolor=ft.Colors.BLUE_700,
                                color=ft.Colors.WHITE,
                                on_click=save_issue
                            ),
                        ],
                    ),
                ),
            ],
        ),
    )
