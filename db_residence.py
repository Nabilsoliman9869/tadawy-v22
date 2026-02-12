# -*- coding: utf-8 -*-
import logging
from datetime import datetime
import flet as ft

from config import CONN_STR
from db_core import get_conn

__all__ = ["make_residence_tab"]

log = logging.getLogger(__name__)
log.warning("UI_RES v3 loaded")        # تأكيد أن النسخة الجديدة اشتغلت
log.warning("UI_RES path: %s", __file__)

# ===== GUIDs ثابتة للخدمات =====
GUID_SUPERVISION_MEDICAL  = "02C54783-474E-42E4-BBBC-2B2211E2BA83"  # اشراف طبي
GUID_SUPERVISION_RESIDENT = "22BC14F2-7BE7-4F62-AF26-887555D79672"  # اشراف نواب
GUID_ROUND_CONSULTANT     = "73271500-DC6C-4236-894D-F9FFDBB736E6"  # مرور استشاري
GUID_OTHER_STAY_EXPENSES  = "C2D01F98-EA9C-44C3-99F7-B7ACD1ED23AE"  # مصاريف اقامة اخرى

# في حالة مادة الإقامة مش راجعة من مركز الكلفة
GUID_ACCOM_ITEM_FALLBACK  = "00000000-0000-0000-0000-000000000001"


def _load_inpatients():
    """
    يُرجع قائمة من المرضى المنومين بالشكل:
    [{pid,name,room,bed,accom_item}, ...]
    عدّل الاستعلام حسب جداولك الفعلية إن لزم.
    """
    rows = []
    cn = get_conn(CONN_STR)
    if not cn:
        log.warning("DB not available while loading inpatients; returning empty list.")
        return rows

    try:
        cur = cn.cursor()
        # عدّل FROM/JOIN/الأسماء حسب قاعدة بياناتك
        cur.execute("""
            SELECT TOP 200
                   CAST(p.PatientGuide AS nvarchar(36)) AS pid,
                   COALESCE(p.PatientName, '-') AS pname,
                   COALESCE(r.RoomName, '-') AS room_name,
                   COALESCE(b.BedName,  '-') AS bed_name,
                   CAST(COALESCE(cc.ItemGuid, NULL) AS nvarchar(36)) AS accom_item
            FROM dbo.CurrentInpatients p WITH (NOLOCK)
            LEFT JOIN dbo.Rooms r WITH (NOLOCK) ON r.RoomId = p.RoomId
            LEFT JOIN dbo.Beds  b WITH (NOLOCK) ON b.BedId  = p.BedId
            -- الربط بين مركز الكلفة ومادة الإقامة
            LEFT JOIN dbo.CostCenterAccommodation cc WITH (NOLOCK)
                   ON cc.CostCenterId = p.CostCenterId
            ORDER BY p.AdmitDate DESC
        """)
        for pid, pname, room_name, bed_name, accom_item in cur.fetchall():
            rows.append({
                "pid": pid,
                "name": pname,
                "room": room_name,
                "bed":  bed_name,
                "accom_item": accom_item or GUID_ACCOM_ITEM_FALLBACK,
            })
    except Exception as ex:
        log.exception("Failed to load inpatients: %s", ex)
    finally:
        try:
            cn.close()
        except:
            pass

    return rows


def _post_residence_batch(invoice_guid: str, batch_rows: list[dict], bill_date: datetime | None) -> int:
    """
    يرحّل البيانات إلى جدول الحركة (مثال TBL093).
    لكل سطر:
      - لو days>0: يضيف سطر بمادة الإقامة (accom_item)
      - وبعدين لكل خدمة (استشاري/نواب/طبي/أخرى) لو الكمية>0 يضيف سطر مستقل.
    عدّل اسم الجدول/الأعمدة لو مختلفة عندك.
    """
    if not batch_rows:
        return 0

    cn = get_conn(CONN_STR)
    if not cn:
        raise RuntimeError("تعذر الاتصال بقاعدة البيانات")

    inserted = 0
    try:
        cur = cn.cursor()
        for row in batch_rows:
            pid        = row.get("pid")
            accom_item = row.get("accom_item") or GUID_ACCOM_ITEM_FALLBACK
            days       = int(row.get("days")  or 0)
            q_cons     = int(row.get("q_cons")  or 0)
            q_res      = int(row.get("q_res")   or 0)
            q_med      = int(row.get("q_med")   or 0)
            q_other    = int(row.get("q_other") or 0)

            # سطر الإقامة
            if days > 0:
                cur.execute("""
                    INSERT INTO dbo.TBL093
                      (MainGuide, invoiceGuide01, TypeID, BooleanValue01,
                       Item05, CardNumber2, CardNumber1, DateValue01, MeasurementDate)
                    VALUES
                      (?, ?, 0, 1,
                       ?, ?, ?, ?, GETDATE())
                """, (
                    pid,
                    invoice_guid,
                    accom_item, days,
                    0,
                    bill_date or datetime.now()
                ))
                inserted += 1

            # سطور الخدمات المرتبطة
            for item_guid, qty in [
                (GUID_ROUND_CONSULTANT,     q_cons),
                (GUID_SUPERVISION_RESIDENT, q_res),
                (GUID_SUPERVISION_MEDICAL,  q_med),
                (GUID_OTHER_STAY_EXPENSES,  q_other),
            ]:
                if qty > 0:
                    cur.execute("""
                        INSERT INTO dbo.TBL093
                          (MainGuide, invoiceGuide01, TypeID, BooleanValue01,
                           Item05, CardNumber2, CardNumber1, DateValue01, MeasurementDate)
                        VALUES
                          (?, ?, 0, 1,
                           ?, ?, ?, ?, GETDATE())
                    """, (
                        pid,
                        invoice_guid,
                        item_guid, qty,
                        0,
                        bill_date or datetime.now()
                    ))
                    inserted += 1

        cn.commit()
    except Exception as ex:
        try:
            cn.rollback()
        except:
            pass
        log.exception("post_residence_batch failed: %s", ex)
        raise
    finally:
        try:
            cn.close()
        except:
            pass

    return inserted


def make_residence_tab(page: ft.Page, session: dict) -> ft.Control:
    # إدخالات أعلى الشاشة
    bill_date_input    = ft.TextField(
        label="تاريخ الفاتورة (YYYY-MM-DD)",
        width=220,
        value=datetime.now().strftime("%Y-%m-%d"),
    )
    invoice_guid_input = ft.TextField(
        label="Invoice GUID",
        width=360,
        hint_text="أدخل GUID الفاتورة",
    )
    msg = ft.Text("", size=13, color=ft.Colors.BLUE_800)

    # تحميل المرضى
    data = _load_inpatients()
    editors: list[dict] = []
    table_rows: list[ft.DataRow] = []

    def _num_field(init_val="0", width=82):
        return ft.TextField(
            value=str(init_val),
            width=width,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
        )

    # نبني الصفوف: (كلها أرقام — لا CheckBox)
    for r in data:
        tf_days  = _num_field("1", 70)
        tf_cons  = _num_field("0", 70)
        tf_res   = _num_field("0", 70)
        tf_med   = _num_field("0", 70)
        tf_other = _num_field("0", 110)  # مصاريف إقامة أخرى

        editors.append({
            "pid":        r["pid"],
            "name":       r["name"],
            "room":       r["room"],
            "bed":        r["bed"],
            "accom_item": r["accom_item"],
            "days":   tf_days,
            "q_cons": tf_cons,
            "q_res":  tf_res,
            "q_med":  tf_med,
            "q_other": tf_other,
        })

        table_rows.append(
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(r["name"] or "-")),
                    ft.DataCell(ft.Text(r["room"] or "-")),
                    ft.DataCell(ft.Text(r["bed"]  or "-")),
                    ft.DataCell(ft.Text(r["accom_item"] or GUID_ACCOM_ITEM_FALLBACK)),
                    ft.DataCell(tf_days),
                    ft.DataCell(tf_cons),
                    ft.DataCell(tf_res),
                    ft.DataCell(tf_med),
                    ft.DataCell(tf_other),
                ]
            )
        )

    table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("المريض")),
            ft.DataColumn(ft.Text("الغرفة")),
            ft.DataColumn(ft.Text("السرير")),
            ft.DataColumn(ft.Text("مادة الإقامة (GUID)")),
            ft.DataColumn(ft.Text("أيام")),
            ft.DataColumn(ft.Text("مرور استشاري")),
            ft.DataColumn(ft.Text("إشراف نواب")),
            ft.DataColumn(ft.Text("إشراف طبي")),
            ft.DataColumn(ft.Text("مصاريف إقامة أخرى")),
        ],
        rows=table_rows,
        data_row_max_height=48,
        heading_row_height=46,
        column_spacing=14,
        show_bottom_border=True,
        divider_thickness=0.8,
    )

    # Scroll على الجدول
    scroll_area = ft.Container(
        height=460,
        padding=10,
        bgcolor=ft.Colors.WHITE,
        border_radius=10,
        content=ft.ListView(
            expand=1,
            spacing=8,
            controls=[table],
        ),
    )

    def do_refresh(e=None):
        nonlocal data, editors
        msg.value = "جاري التحديث..."
        msg.color = ft.Colors.BLUE_800
        page.update()

        data = _load_inpatients()
        editors.clear()
        table.rows.clear()

        for r in data:
            tf_days  = _num_field("1", 70)
            tf_cons  = _num_field("0", 70)
            tf_res   = _num_field("0", 70)
            tf_med   = _num_field("0", 70)
            tf_other = _num_field("0", 110)
            editors.append({
                "pid":        r["pid"],
                "name":       r["name"],
                "room":       r["room"],
                "bed":        r["bed"],
                "accom_item": r["accom_item"],
                "days":   tf_days,
                "q_cons": tf_cons,
                "q_res":  tf_res,
                "q_med":  tf_med,
                "q_other": tf_other,
            })
            table.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(r["name"] or "-")),
                        ft.DataCell(ft.Text(r["room"] or "-")),
                        ft.DataCell(ft.Text(r["bed"]  or "-")),
                        ft.DataCell(ft.Text(r["accom_item"] or GUID_ACCOM_ITEM_FALLBACK)),
                        ft.DataCell(tf_days),
                        ft.DataCell(tf_cons),
                        ft.DataCell(tf_res),
                        ft.DataCell(tf_med),
                        ft.DataCell(tf_other),
                    ]
                )
            )

        msg.value = "تم التحديث."
        msg.color = ft.Colors.GREEN_700
        page.update()

    def do_save(e):
        msg.value = ""
        page.update()

        try:
            bd = datetime.strptime((bill_date_input.value or "").strip(), "%Y-%m-%d")
        except Exception:
            bd = datetime.now()

        invoice_guid = (invoice_guid_input.value or "").strip()
        if not invoice_guid:
            msg.value = "أدخل Invoice GUID أولاً."
            msg.color = ft.Colors.RED_700
            page.update()
            return

        batch = []
        for ed in editors:
            try:
                batch.append({
                    "pid":        ed["pid"],
                    "accom_item": ed["accom_item"],
                    "days":   int(ed["days"].value  or 0),
                    "q_cons": int(ed["q_cons"].value or 0),
                    "q_res":  int(ed["q_res"].value  or 0),
                    "q_med":  int(ed["q_med"].value  or 0),
                    "q_other":int(ed["q_other"].value or 0),
                })
            except Exception:
                pass

        try:
            n = _post_residence_batch(invoice_guid, batch, bd)
            msg.value = f"تم الترحيل: {n} سطر(أسطر) للفاتورة."
            msg.color = ft.Colors.GREEN_700
        except Exception as ex:
            msg.value = f"فشل الترحيل: {ex}"
            msg.color = ft.Colors.RED_700

        page.update()

    header = ft.Row(
        wrap=True,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text("الإقامة اليومية — v3 (حقول أرقام)", size=18, weight=ft.FontWeight.BOLD),
            ft.Row(spacing=8, controls=[bill_date_input, invoice_guid_input]),
            ft.Row(spacing=8, controls=[
                ft.OutlinedButton("تحديث", icon=ft.Icons.REFRESH, on_click=do_refresh),
                ft.FilledButton("حفظ وترحيل", icon=ft.Icons.SAVE, on_click=do_save),
            ]),
        ],
    )

    return ft.Container(
        padding=16,
        content=ft.Column(
            spacing=12,
            controls=[header, scroll_area, ft.Text("", size=2), msg],
        ),
    )
