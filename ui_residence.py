# -*- coding: utf-8 -*-
import logging
import uuid
import io
import csv
from datetime import date, datetime, timedelta
from typing import List, Dict, Tuple, Optional

import flet as ft
from db_core import get_conn
from config import (
    CONN_STR,
    MAIN_GUID_ADMISSION,
    TYPEGUID_SERV_ISSUE,
)

# ==== ثوابت ====
GUID_ACCOM_ITEM = "104D1B88-0446-4142-8E1E-FD94DEAA18EC"
EXECUTION_GUIDS = {
    "LOAD":  "415236bd-dc69-476b-989d-2eb1b68c1133",
    "DEFER": "8d68b966-5809-4fa3-8cf2-0052cebfe690",
    "EXEMPT":"1968fbc4-22db-48e2-979b-c3971d8b3232",
}

# ==== أدوات مساعدة ====
def _safe_date(s: str, fallback: date) -> date:
    try:
        return datetime.fromisoformat((s or "").strip()).date()
    except Exception:
        return fallback

def _norm_guid(s: str) -> Optional[str]:
    try:
        return str(uuid.UUID((s or "").strip()))
    except Exception:
        return None

def _get_invoice_guid_from_bill_number(cur, bill_number: str) -> Optional[str]:
    try:
        cur.execute(
            "SELECT CardGuide FROM dbo.TBL022 WHERE BillNumber = ? AND MainGuide = ?",
            (bill_number, MAIN_GUID_ADMISSION)
        )
        row = cur.fetchone()
        return str(row[0]) if row and row[0] else None
    except Exception as ex:
        logging.error("فشل الحصول على InvoiceGuide: %s", ex)
        return None

def _fetch_complete_admissions_data(service_date: date):
    cn = get_conn(CONN_STR)
    if not cn:
        return []

    try:
        cur = cn.cursor()
        start_dt = datetime(service_date.year, service_date.month, service_date.day)
        end_dt = start_dt + timedelta(days=1)

        sql = """
            SELECT 
                t22.BillNumber as CardNumber,
                FORMAT(t22.InsertedIn, 'HH:mm') as CardDate02,
                CONVERT(VARCHAR, t22.BillDate, 23) as CardDate,
                p.AgentName as PatientName,
                ISNULL((SELECT CostCenter FROM TBL005 WHERE CardGuide = t22.CostCenter), '') as CostCenterName,
                ISNULL((SELECT ProjectName FROM TBL049 WHERE CardGuide = t22.Project), '') as ProjectName,
                ISNULL((SELECT AgentName FROM TBL016 WHERE CardGuide = t22.AgentGuide001), '') as AgentName2,
                ISNULL((SELECT AgentName FROM TBL016 WHERE CardGuide = t22.DoctorGuide), '') as DoctorName,
                ISNULL((SELECT GroupName FROM TBL006 WHERE CardGuide = t22.Operation_Type), '') as OperationName,
                ISNULL((SELECT CardName FROM TBL081 WHERE CardGuide = t22.Category01), '') as Category01Name,
                ISNULL((SELECT CardName FROM TBL081 WHERE CardGuide = t22.Category02), '') as Category02Name,
                ISNULL((SELECT CardName FROM TBL081 WHERE CardGuide = t22.Category05), '') as Category05Name,
                t22.CardGuide as invoiceGuide01,
                t22.AgentGuide as PatientGuide
            FROM tbl022 t22
            JOIN TBL016 p ON p.CardGuide = t22.AgentGuide
            WHERE t22.MainGuide = '710B78C2-77FD-4EDE-9879-E32543D28690'
              AND t22.LockRelations = 0
              AND t22.BillDate >= ? AND t22.BillDate < ?
              AND NOT EXISTS (
                  SELECT 1 FROM TBL023 t23 
                  WHERE t23.MainGuide = t22.CardGuide 
                    AND t23.iqama_date >= ? AND t23.iqama_date < ?
                    AND t23.ProductGuide = '104D1B88-0446-4142-8E1E-FD94DEAA18EC'
              )
            ORDER BY t22.BillNumber
        """
        cur.execute(sql, (start_dt, end_dt, start_dt, end_dt))
        cols = [d[0] for d in cur.description]
        rows = []
        for r in cur.fetchall():
            row_dict = dict(zip(cols, r))
            for k in row_dict:
                if row_dict[k] is None:
                    row_dict[k] = ""
            rows.append(row_dict)
        return rows
    except Exception as ex:
        logging.exception("خطأ في جلب البيانات: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass

def _build_description(exec_key: str, days: int, amount: float, service_date: date) -> str:
    dstr = service_date.strftime("%Y-%m-%d")
    if exec_key == "LOAD":
        return f"تحميل إقامة {days} يوم عن فترة حتى {dstr} - قيمة {amount:,.2f}"
    elif exec_key == "DEFER":
        return f"تأجيل إقامة يوم {dstr}"
    elif exec_key == "EXEMPT":
        return f"إعفاء إقامة يوم {dstr}"
    return f"إقامة يوم {dstr}"

def _save_residence_batch(selected_rows: List[Dict], user_guide: str, service_date: date) -> Tuple[bool, str]:
    cn = get_conn(CONN_STR)
    if not cn:
        return False, "❌ تعذر الاتصال بقاعدة البيانات"

    user_guide_norm = _norm_guid(user_guide)
    if not user_guide_norm:
        return False, "❌ UserGuide غير صالح"

    try:
        cur = cn.cursor()
        # جدول مؤقت بنفس أعمدة TVP المتوقعة على الخادم
        cur.execute("""
            CREATE TABLE #ResidenceData (
                InvoiceGuide UNIQUEIDENTIFIER,
                ExecutionGuide UNIQUEIDENTIFIER,
                Price DECIMAL(18,2)
            )
        """)

        for row in selected_rows:
            bill_number = row.get("bill_no")
            invoice_guid = _get_invoice_guid_from_bill_number(cur, bill_number)
            if not invoice_guid:
                continue

            exec_key = row.get("exec_key", "LOAD")
            exec_guid = EXECUTION_GUIDS.get(exec_key)
            if not exec_guid:
                continue

            try:
                price_val = float((row["ui"]["price"].value or "0").strip())
            except Exception:
                price_val = 0.0

            cur.execute(
                "INSERT INTO #ResidenceData (InvoiceGuide, ExecutionGuide, Price) VALUES (?, ?, ?)",
                (invoice_guid, exec_guid, price_val)
            )

        # البروسيدجر يستقبل @ResidenceData TVP على السيرفر عبر ‎sp_CompleteResidenceProcessing
        cur.execute(
            "EXEC sp_CompleteResidenceProcessing @UserGuide = ?, @ServiceDate = ?",
            (user_guide_norm, service_date)
        )

        result = cur.fetchone()
        if result:
            processed_count = result[2]  # PatientsProcessed
            total_amount   = result[3]   # TotalAmount
        else:
            processed_count = len(selected_rows)
            total_amount   = 0.0

        cn.commit()
        return True, f"✅ تم حفظ {processed_count} سجل - الإجمالي: {total_amount:,.2f}"

    except Exception as ex:
        try:
            cn.rollback()
        except:
            pass
        logging.exception("فشل الحفظ")
        return False, f"❌ فشل الحفظ: {str(ex)}"
    finally:
        try:
            try:
                cur.execute("DROP TABLE #ResidenceData")
            except:
                pass
            cn.close()
        except:
            pass


# ==== الواجهة الرئيسية (تبويب الإقامة) ====
def make_residence_tab(page: ft.Page, session: dict) -> ft.Control:

    # عناصر التحكم أعلى الشاشة
    service_date_tf = ft.TextField(
        label="📅 تاريخ الإقامة",
        width=200,
        value=date.today().isoformat(),
        text_align=ft.TextAlign.RIGHT,
    )

    btn_search = ft.FilledButton("🔍 بحث", icon=ft.Icons.SEARCH)
    btn_save   = ft.FilledButton("💾 حفظ/ترحيل", icon=ft.Icons.SAVE,
                                 style=ft.ButtonStyle(bgcolor=ft.Colors.GREEN_600, color=ft.Colors.WHITE))
    btn_export = ft.FilledButton("📊 تصدير CSV", icon=ft.Icons.DOWNLOAD,
                                 style=ft.ButtonStyle(bgcolor=ft.Colors.ORANGE_600, color=ft.Colors.WHITE))
    btn_print  = ft.FilledButton("🖨️ معاينة/طباعة", icon=ft.Icons.PRINT,
                                 style=ft.ButtonStyle(bgcolor=ft.Colors.PURPLE_600, color=ft.Colors.WHITE))

    info_text = ft.Text("", size=16, weight=ft.FontWeight.BOLD)

    # الجدول
    data_grid = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("🎫 التذكرة",   size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("👤 المريض",     size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("📅 تاريخ الحجز", size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🕒 وقت الدخول",  size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🏥 الغرفة",     size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("👨‍⚕️ الطبيب",   size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🔧 العملية",    size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("📊 التصنيف",    size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("📋 الجهة",      size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🏷️ المرجعية",   size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🏢 الطابق",     size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("📅 الأيام",     size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("⚡ التنفيذ",     size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("💰 السعر",      size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("🧮 الإجمالي",    size=12, weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("📝 الوصف",      size=12, weight=ft.FontWeight.BOLD)),
        ],
        rows=[],
        column_spacing=4,
        heading_row_height=45,
        data_row_min_height=40,
        horizontal_margin=8,
        horizontal_lines=ft.BorderSide(1, ft.Colors.GREY_300),
        vertical_lines=ft.BorderSide(1, ft.Colors.GREY_300),
        heading_row_color=ft.Colors.BLUE_50,
        expand=True,
        width=page.width - 40 if page.width else 1200,
    )

    app_state: dict = {"rows": [], "svc_date": date.today()}

    # ==== Handlers ====
    def _on_execution_change(e, row_ref):
        row_ref["exec_key"] = e.control.value
        try:
            price = float((row_ref["ui"]["price"].value or "0").strip())
        except Exception:
            price = 0.0
        total_val = price
        row_ref["ui"]["total"].value = f"{total_val:,.2f}"
        row_ref["ui"]["desc"].value  = _build_description(row_ref["exec_key"], 1, total_val, app_state["svc_date"])
        page.update()

    def _on_price_change(e, row_ref):
        try:
            price = float((e.control.value or "0").strip())
        except Exception:
            price = 0.0
            e.control.value = "0.00"
        total_val = price
        row_ref["ui"]["total"].value = f"{total_val:,.2f}"
        row_ref["ui"]["desc"].value  = _build_description(row_ref["exec_key"], 1, total_val, app_state["svc_date"])
        page.update()

    def _rebuild_grid():
        data_grid.rows.clear()
        for row in app_state["rows"]:
            ui = row["ui"]
            full = row["full_data"]
            data_grid.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(row["bill_no"]), size=11)),
                    ft.DataCell(ft.Text(row["patient_name"], size=11)),
                    ft.DataCell(ft.Text(full.get("CardDate",    ""), size=10)),
                    ft.DataCell(ft.Text(full.get("CardDate02",  ""), size=10)),
                    ft.DataCell(ft.Text(full.get("CostCenterName",""), size=10)),
                    ft.DataCell(ft.Text(full.get("DoctorName",  ""), size=10)),
                    ft.DataCell(ft.Text(full.get("OperationName",""), size=10)),
                    ft.DataCell(ft.Text(full.get("ProjectName", ""), size=10)),
                    ft.DataCell(ft.Text(full.get("AgentName2",  ""), size=10)),
                    ft.DataCell(ft.Text(full.get("Category02Name",""), size=10)),
                    ft.DataCell(ft.Text(full.get("Category05Name",""), size=10)),
                    ft.DataCell(ft.Text("1", size=11, weight=ft.FontWeight.BOLD)),
                    ft.DataCell(ui["exec_dd"]),
                    ft.DataCell(ui["price"]),
                    ft.DataCell(ui["total"]),
                    ft.DataCell(ui["desc"]),
                ])
            )
        page.update()

    def _make_export_records() -> list[dict]:
        records: list[dict] = []
        exec_map = {"LOAD": "تحميل", "DEFER": "تأجيل", "EXEMPT": "إعفاء"}
        for row in app_state["rows"]:
            full = row["full_data"]; ui = row["ui"]
            records.append({
                "التذكرة": row.get("bill_no", ""),
                "المريض": row.get("patient_name", ""),
                "تاريخ الحجز": full.get("CardDate", ""),
                "وقت الدخول": full.get("CardDate02", ""),
                "الغرفة": full.get("CostCenterName", ""),
                "الطبيب": full.get("DoctorName", ""),
                "العملية": full.get("OperationName", ""),
                "التصنيف": full.get("ProjectName", ""),
                "الجهة": full.get("AgentName2", ""),
                "المرجعية": full.get("Category02Name", ""),
                "الطابق": full.get("Category05Name", ""),
                "التنفيذ": exec_map.get(row.get("exec_key", "LOAD"), row.get("exec_key", "")),
                "السعر": (ui["price"].value or ""),
                "الإجمالي": (ui["total"].value or ""),
                "الوصف": (ui["desc"].value or ""),
            })
        return records

    def _make_print_controls() -> list[ft.Control]:
        items: list[ft.Control] = []
        items.append(
            ft.Container(
                content=ft.Column([
                    ft.Text("تقرير الإقامة اليومية", size=18, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER),
                    ft.Text(f"تاريخ التقرير: {date.today()}", size=14, text_align=ft.TextAlign.CENTER),
                    ft.Text(f"عدد السجلات: {len(app_state['rows'])}", size=12, text_align=ft.TextAlign.CENTER),
                ]),
                padding=10,
                alignment=ft.alignment.center
            )
        )
        items.append(ft.Divider())
        exec_map = {"LOAD": "تحميل", "DEFER": "تأجيل", "EXEMPT": "إعفاء"}
        for i, row in enumerate(app_state["rows"]):
            ui = row["ui"]
            if i > 0:
                items.append(ft.Divider(height=1))
            items.append(
                ft.Container(
                    content=ft.Column([
                        ft.Text(f"المريض: {row.get('patient_name','')}", size=12),
                        ft.Text(f"رقم التذكرة: {row.get('bill_no','')}", size=12),
                        ft.Text(f"نوع التنفيذ: {exec_map.get(row.get('exec_key','LOAD'), row.get('exec_key',''))}", size=12),
                        ft.Text(f"السعر: {ui['price'].value or '0.00'}", size=12),
                        ft.Text(f"الإجمالي: {ui['total'].value or '0.00'}", size=12),
                        ft.Text(f"الوصف: {ui['desc'].value or ''}", size=10),
                    ]),
                    padding=5,
                    border=ft.border.all(1, ft.Colors.GREY_300) if i < len(app_state["rows"]) - 1 else None
                )
            )
        return items

    # تسجيل الهوكس في السيشن (حتى تعمل أزرار الشريط العلوي)
    def _register_hooks_for_appbar():
        reg = session.get("register_export_hooks")
        if callable(reg):
            reg({
                "get_export_records": _make_export_records,
                "export_filename_hint": f"الإقامة_اليومية_{app_state['svc_date']}",
                "get_print_controls": _make_print_controls,
                "print_title": "تقرير الإقامة اليومية",
            })

    # === أزرار الشريط الخاص بالتبويب ===
    def do_search(_):
        info_text.value = "🔄 جار تحميل البيانات..."
        info_text.color = ft.Colors.BLUE_700
        page.update()

        svc_date = _safe_date(service_date_tf.value, date.today())
        app_state["svc_date"] = svc_date

        complete_data = _fetch_complete_admissions_data(svc_date)
        app_state["rows"].clear()

        if not complete_data:
            data_grid.rows.clear()
            info_text.value = "⚠️ لا توجد نتائج للتاريخ المحدد"
            info_text.color = ft.Colors.ORANGE_700
            # حتى في حالة عدم وجود بيانات، ننظّف الهوكس
            _register_hooks_for_appbar()
            page.update()
            return

        for record in complete_data:
            exec_dd = ft.Dropdown(
                width=90,
                value="LOAD",
                text_style=ft.TextStyle(size=10),  # **تصغير خط التنفيذ**
                options=[
                    ft.dropdown.Option(key="LOAD",  text="تحميل"),
                    ft.dropdown.Option(key="DEFER", text="تأجيل"),
                    ft.dropdown.Option(key="EXEMPT",text="إعفاء"),
                ],
            )
            price_tf = ft.TextField(value="0.00", width=120, text_align=ft.TextAlign.RIGHT,
                                    keyboard_type=ft.KeyboardType.NUMBER)
            total_tf = ft.TextField(value="0.00", width=120, text_align=ft.TextAlign.RIGHT, read_only=True)
            desc_tf  = ft.TextField(value=_build_description("LOAD", 1, 0.0, svc_date),
                                    width=250, text_align=ft.TextAlign.RIGHT)

            row_obj = {
                "bill_no": record["CardNumber"],
                "patient_name": record["PatientName"],
                "patient_guid": record["PatientGuide"],
                "invoice_guide": record["invoiceGuide01"],
                "exec_key": "LOAD",
                "full_data": record,
                "ui": {"exec_dd": exec_dd, "price": price_tf, "total": total_tf, "desc": desc_tf}
            }

            exec_dd.on_change  = lambda e, rr=row_obj: _on_execution_change(e, rr)
            price_tf.on_change = lambda e, rr=row_obj: _on_price_change(e, rr)
            app_state["rows"].append(row_obj)

        _rebuild_grid()
        info_text.value = f"✅ تم تحميل {len(app_state['rows'])} سجل"
        info_text.color = ft.Colors.GREEN_700

        # تسجيل الهوكس بعد تجهيز البيانات فورًا
        _register_hooks_for_appbar()
        page.update()

    def do_save(_):
        if not app_state["rows"]:
            info_text.value = "⚠️ لا توجد بيانات للحفظ"
            info_text.color = ft.Colors.ORANGE_700
            page.update()
            return

        success, message = _save_residence_batch(app_state["rows"], session.get("UsGuide", ""), app_state["svc_date"])
        info_text.value = message
        info_text.color = ft.Colors.GREEN_700 if success else ft.Colors.RED_700

        if success:
            data_grid.rows.clear()
            app_state["rows"].clear()
            # نظّف الهوكس لأن الشاشة أصبحت بلا بيانات
            reg = session.get("register_export_hooks")
            if callable(reg):
                reg({})
        page.update()

    # الأزرار المحلية تستخدم الخدمة العامة أيضًا
    def do_export_click(_):
        svc = session.get("export_service")
        if not svc:
            info_text.value = "⚠️ خدمة التصدير غير مفعّلة"
            info_text.color = ft.Colors.ORANGE_700
            page.update()
            return
        svc.export_csv(_make_export_records(), f"الإقامة_اليومية_{app_state['svc_date']}")

    def do_print_click(_):
        svc = session.get("export_service")
        if not svc:
            info_text.value = "⚠️ خدمة الطباعة غير مفعّلة"
            info_text.color = ft.Colors.ORANGE_700
            page.update()
            return
        svc.print_preview("تقرير الإقامة اليومية", _make_print_controls())

    btn_search.on_click = do_search
    btn_save.on_click   = do_save
    btn_export.on_click = do_export_click
    btn_print.on_click  = do_print_click

    # ضبط عرض الجدول مع تغيير حجم النافذة
    def on_page_resize(e):
        data_grid.width = (page.width or 1200) - 40
        page.update()
    page.on_resize = on_page_resize

    # الواجهة
    return ft.Container(
        padding=20,
        expand=True,
        content=ft.Column(
            expand=True,
            controls=[
                ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Text("🏥 الإقامة اليومية - النظام الشامل",
                                    size=24, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900, expand=True),
                            service_date_tf,
                            btn_search,
                            btn_save,
                            btn_export,
                            btn_print,
                        ],
                        alignment=ft.MainAxisAlignment.START,
                        spacing=15,
                    ),
                    padding=ft.padding.only(bottom=15),
                ),
                ft.Divider(height=1, color=ft.Colors.GREY_400),
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text("قائمة المرضى المتاحين للإقامة:",
                                    size=16, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_800),
                            ft.Container(
                                content=ft.Column(controls=[data_grid], scroll=ft.ScrollMode.ADAPTIVE),
                                border=ft.border.all(2, ft.Colors.BLUE_100),
                                border_radius=8,
                                padding=10,
                                expand=True,
                            ),
                        ],
                        expand=True,
                    ),
                    expand=True,
                ),
                ft.Container(
                    content=info_text, padding=ft.padding.only(top=15),
                    alignment=ft.alignment.center_right,
                ),
            ],
        ),
    )
