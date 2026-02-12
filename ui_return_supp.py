# -*- coding: utf-8 -*-
import re
import uuid
import logging
from datetime import datetime

import flet as ft
from db_core import get_conn
from config import (
    CONN_STR,
    MAIN_GUID_ADMISSION,
    ROLE_SUPP,               # "SUPP"
    TYPEGUID_SUPP_ISSUE,     # صرف مستلزمات
    TYPEGUID_SUPP_RETURN,    # مرتجع مستلزمات
)
from ui_helpers import card, snack, rebuild_selected_table, update_total


# ========= أدوات مساعدة عامة (مطابقة لملف الصرف) =========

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
    if "مستلزم" in r:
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

def _fetch_user_groups_and_store(user_guide: str, role_prefix: str):
    groups = []
    store_guid = None

    ug = _extract_guid(user_guide)
    if not ug:
        logging.error("_fetch_user_groups_and_store: user_guide غير صالح: %r", user_guide)
        return groups, store_guid

    cn = get_conn(CONN_STR)
    if not cn:
        return groups, store_guid

    try:
        cur = cn.cursor()
        cur.execute(
            """
            SELECT
                CONVERT(varchar(1000), Item_Group)  AS Item_Group,
                CONVERT(varchar(100),  STORE_GROUP) AS Store_Group,
                CONVERT(varchar(100),  Role)        AS Role
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE CONVERT(varchar(36), MainGuide) = ?
            """,
            (ug,),
        )
        for g, s, r in cur.fetchall():
            if not _role_matches(r, role_prefix):
                continue

            g_str = str(g or "")
            if g_str:
                for p in re.split(r"[;,\u060C|\s]+", g_str):
                    p = p.strip()
                    if _is_guid(p) and p not in groups:
                        groups.append(p)

            s_str = str(s or "").strip()
            if (not store_guid) and _is_guid(s_str):
                store_guid = s_str

    except Exception as ex:
        logging.error("_fetch_user_groups_and_store error: %s", ex)
    finally:
        try:
            cn.close()
        except:
            pass

    logging.info("TBL125 -> groups=%s | store=%s", groups, store_guid)
    return groups, store_guid


# ========= بحث المرضى + ملخص الصرف السابق =========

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

def get_issue_lines_summary(invoice_guide: str):
    """
    ملخص الصرف السابق للمستلزمات لهذه التذكرة (لأغراض المرتجع).
    """
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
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
            )
            SELECT T7.CardGuide, COALESCE(T7.ProductName, T7.LatinName) AS ItemName,
                   CAST(ISNULL(I.Price,0) AS float)       AS Price,
                   CAST(ISNULL(I.IssuedQty,0) AS float)   AS IssuedQty,
                   CAST(ISNULL(R.ReturnedQty,0) AS float) AS PrevReturnedQty
            FROM Issued I
            LEFT JOIN Returned R ON R.ItemGuid = I.ItemGuid
            LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = I.ItemGuid
            ORDER BY ItemName;
        """, (invoice_guide, TYPEGUID_SUPP_ISSUE, invoice_guide, TYPEGUID_SUPP_RETURN))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("get_issue_lines_summary (SUPP) error: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass


# ========= الحفظ =========

def save_supp_return_to_archive_and_post(
    invoice_guide: str, items: list, user_guide: str, store_guid: str,
    notes: str = "مرتجع مستلزمات (Flet)"
) -> bool:
    if not items:
        return False
    if not store_guid:
        logging.error("save_supp_return_to_archive_and_post: STORE_GROUP غير مضبوط للمستخدم/الدور.")
        return False

    cn = get_conn(CONN_STR)
    if not cn:
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)

        archive_guid = str(uuid.uuid4())
        card_no = _reserve_card_number(cur, TYPEGUID_SUPP_RETURN)

        cur.execute(
            """
            INSERT INTO dbo.TBL085
                (CardGuide, TypeGuide, CardNumber, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                archive_guid,
                TYPEGUID_SUPP_RETURN,
                card_no,
                invoice_guide,
                store_guid,
                notes,
                datetime.now(),
                user_guide,
                total_sum,
            ),
        )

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

        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception:
            logging.warning("SP_Addpharmacyservices not available for SUPP")

        cn.commit()
        return True
    except Exception as ex:
        logging.error("save_supp_return error: %s", ex)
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


# ========= واجهة المرتجع =========

def make_return_tab(page: ft.Page, current_user: dict):
    # جلب مجموعات المستخدم والمخزن لدور المستلزمات
    groups, store_guid = _fetch_user_groups_and_store(current_user.get("UsGuide") or "", ROLE_SUPP)
    logging.info("SUPP Return: groups=%s | store=%s", groups, store_guid)

    selected_patient = {"rec": None}
    selected_items = []
    last_patient_results = []
    per_row_qty_fields = {}

    patient_search = ft.TextField(
        label="بحث (رقم تذكرة / اسم / رقم ملف)",
        expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH,
    )
    patient_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("رقم التذكرة")),
                 ft.DataColumn(ft.Text("اسم المريض")),
                 ft.DataColumn(ft.Text("الإجراء"))],
        rows=[],
    )
    items_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("الصنف")),
                 ft.DataColumn(ft.Text("السعر")),
                 ft.DataColumn(ft.Text("المصروف سابقًا")),
                 ft.DataColumn(ft.Text("مرتجع سابق")),
                 ft.DataColumn(ft.Text("المرتجع الحالي")),
                 ft.DataColumn(ft.Text("إجراء"))],
        rows=[],
    )
    qty_field_global = ft.TextField(
        label="الكمية للمرتجع (افتراضي)", value="1", width=150,
        text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER
    )
    selected_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("الصنف")),
                 ft.DataColumn(ft.Text("المصروف سابقًا")),
                 ft.DataColumn(ft.Text("مرتجع سابق")),
                 ft.DataColumn(ft.Text("المرتجع الحالي")),
                 ft.DataColumn(ft.Text("السعر")),
                 ft.DataColumn(ft.Text("الإجمالي")),
                 ft.DataColumn(ft.Text("حذف"))],
        rows=[],
    )
    total_lbl = ft.Text("الإجمالي: 0.00", weight=ft.FontWeight.BOLD)

    def on_patient_search_change(e):
        nonlocal last_patient_results
        q = (e.control.value or "").strip()
        patient_table.rows.clear(); last_patient_results = []
        if len(q) < 2:
            page.update(); return

        raw = search_patients(q) or []
        seen, dedup = set(), []
        for r in raw:
            key = r.get("InvoiceGuide") or r.get("ID")
            if key not in seen:
                seen.add(key); dedup.append(r)
        last_patient_results = dedup

        if not dedup:
            patient_table.rows.append(
                ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج")),
                                  ft.DataCell(ft.Text("")),
                                  ft.DataCell(ft.Text(""))])
            )
        else:
            for p in dedup:
                btn = ft.FilledButton("اختيار", width=80, height=30,
                                      on_click=lambda _, rec=p: pick_patient_for_return(rec))
                patient_table.rows.append(
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text(str(p.get("BillNumber","")))),
                        ft.DataCell(ft.Text(p.get("PatientName",""))),
                        ft.DataCell(btn),
                    ])
                )
        page.update()

    def on_patient_submit(e):
        if last_patient_results:
            pick_patient_for_return(last_patient_results[0])

    def pick_patient_for_return(rec):
        selected_patient["rec"] = rec
        patient_search.value = f"{rec.get('PatientName','')} — تذكرة {rec.get('BillNumber','')}"
        patient_table.rows.clear()

        items_table.rows.clear(); per_row_qty_fields.clear()
        rows = get_issue_lines_summary(rec["InvoiceGuide"]) or []
        if not rows:
            items_table.rows.append(
                ft.DataRow(cells=[ft.DataCell(ft.Text("لا يوجد صرف سابق"))] + [ft.DataCell(ft.Text(""))]*5)
            )
        else:
            for it in rows:
                tf = ft.TextField(value=qty_field_global.value or "1", width=90,
                                  text_align=ft.TextAlign.RIGHT, keyboard_type=ft.KeyboardType.NUMBER)
                per_row_qty_fields[it["CardGuide"]] = tf
                btn = ft.FilledButton("إرجاع", width=80, height=30,
                                      on_click=lambda _, r=it: add_return_line(r))
                items_table.rows.append(
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text(it["ItemName"])),
                        ft.DataCell(ft.Text(f"{float(it['Price']):.2f}")),
                        ft.DataCell(ft.Text(str(it["IssuedQty"]))),
                        ft.DataCell(ft.Text(str(it["PrevReturnedQty"]))),
                        ft.DataCell(tf),
                        ft.DataCell(btn),
                    ])
                )
        patient_search.update(); patient_table.update(); items_table.update()

    def add_return_line(rec):
        try:
            tf = per_row_qty_fields.get(rec["CardGuide"])
            q_str = (tf.value if tf else qty_field_global.value) or "1"
            q = int(q_str.strip())
            if q <= 0:
                snack(page, "الكمية يجب أن تكون > 0"); return
        except Exception:
            snack(page, "الكمية غير صحيحة"); return

        issued = float(rec.get("IssuedQty") or 0)
        prev   = float(rec.get("PrevReturnedQty") or 0)
        max_ret = max(0.0, issued - prev)
        if q > max_ret:
            snack(page, f"لا يمكن إرجاع أكثر من {max_ret} للصنف المحدد"); return

        price = float(rec.get("Price") or 0); total = price * q
        for ex in selected_items:
            if ex["guid"] == rec["CardGuide"]:
                ex["qty"] += q; ex["total"] = ex["qty"] * ex["price"]; break
        else:
            selected_items.append({
                "guid": rec["CardGuide"], "name": rec["ItemName"], "qty": q,
                "price": price, "total": total, "issued_qty": issued, "prev_return_qty": prev
            })
        rebuild_selected_table(selected_table, total_lbl, selected_items); page.update()

    def save_return(_):
        if not selected_patient["rec"]:
            snack(page, "اختر تذكرة مريض أولًا"); return
        if not selected_items:
            snack(page, "أضف أصنافًا للمرتجع"); return
        if not store_guid:
            snack(page, "لا يوجد STORE_GROUP مضبوط لدور المستلزمات في TBL125 — لا يمكن الحفظ"); return

        ok = save_supp_return_to_archive_and_post(
            selected_patient["rec"]["InvoiceGuide"],
            selected_items,
            current_user.get("UsGuide") or "",
            store_guid,
            "مرتجع مستلزمات (Flet)",
        )
        if ok:
            snack(page, "تم حفظ المرتجع", ok=True)
            selected_items.clear(); selected_table.rows.clear()
            update_total(total_lbl, selected_items)
            items_table.rows.clear(); patient_table.rows.clear()
            patient_search.value = ""; selected_patient["rec"] = None
            page.update()
        else:
            snack(page, "فشل حفظ المرتجع")

    # ربط
    patient_search.on_change = on_patient_search_change
    patient_search.on_submit = on_patient_submit

    return ft.Container(
        padding=14,
        content=ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("مرتجع مستلزمات", size=18, weight=ft.FontWeight.BOLD),
                        ft.Container(
                            bgcolor=ft.Colors.AMBER_700, border_radius=16,
                            padding=ft.padding.symmetric(horizontal=10, vertical=6),
                            content=ft.Row(spacing=6, controls=[
                                ft.Icon(ft.Icons.RESTORE, color=ft.Colors.WHITE, size=16),
                                ft.Text("TBL085", color=ft.Colors.WHITE, size=12),
                            ]),
                        ),
                    ],
                ),
                card("اختيار التذكرة",
                     patient_search,
                     ft.Container(content=patient_table, height=200,
                                  border=ft.border.all(1, ft.Colors.GREY_300),
                                  border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
                card("الأصناف المصروفة سابقًا",
                     ft.Row(spacing=8, controls=[qty_field_global]),
                     ft.Container(content=ft.ListView(controls=[items_table], auto_scroll=False, expand=True),
                                  height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                                  border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50)),
                card("سطور المرتجع",
                     ft.Container(content=ft.ListView(controls=[selected_table], auto_scroll=False, expand=True),
                                  height=280, border=ft.border.all(1, ft.Colors.GREY_300),
                                  border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                     ft.Row(alignment=ft.MainAxisAlignment.END, spacing=20, controls=[
                         total_lbl,
                         ft.FilledButton("حفظ المرتجع", icon=ft.Icons.SAVE,
                                         bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE,
                                         on_click=save_return)
                     ])),
            ],
        ),
    )
