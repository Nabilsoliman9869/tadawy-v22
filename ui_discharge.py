# ui_discharge.py
# -*- coding: utf-8 -*-
import uuid
import logging
from datetime import date

import flet as ft
from db_core import get_conn
from config import CONN_STR

# ========= ثوابت =========
ADMISSION_MAIN_GUID  = "710B78C2-77FD-4EDE-9879-E32543D28690"  # MainGuide الحجز الداخلي (TBL022)
DISCHARGE_TYPEGUID   = "AA7CA2B0-95D3-43FA-B777-28C2FD2F7F9E"   # TypeGuide بطاقة الخروج (TBL085)
RETURNS_MAINGUID     = "B828AFD5-7038-4521-9FBE-F70157DE0F26"   # MainGuide فواتير المرتجع (للتجميع/التفاصيل)
EXIT_REASON_CATEGORY_GUID = "CE81F40B-669C-4FD1-9EE7-07577A512041"  # تصنيف أسباب الخروج (TBL081.CategoryType)

def _snack(page: ft.Page, msg: str, ok=False):
    page.snack_bar = ft.SnackBar(
        ft.Text(msg),
        bgcolor=(ft.Colors.GREEN_100 if ok else ft.Colors.RED_100),
        behavior=ft.SnackBarBehavior.FLOATING,
        show_close_icon=True,
    )
    page.snack_bar.open = True
    page.update()

def _like(q: str) -> str:
    return f"%{q or ''}%"

def _next_cardnumber_85_by_type(cn, type_guid: str) -> int:
    """أعلى CardNumber لنفس النوع + 1 مع قفل للقراءة المتوازية."""
    cur = cn.cursor()
    cur.execute("""
        SELECT ISNULL(MAX(TRY_CONVERT(INT, CardNumber)),0)+1
        FROM dbo.TBL085 WITH (UPDLOCK, HOLDLOCK)
        WHERE TypeGuide = ?
    """, (type_guid,))
    r = cur.fetchone()
    return int(r[0] if r and r[0] is not None else 1)

# ========= بحث التذاكر المفتوحة =========
def search_open_admissions(token: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        name_expr = ("COALESCE(T16.AgentName, RTRIM(LTRIM(COALESCE(T16.FirstName + N' ', N'') + "
                     "COALESCE(T16.FatherName + N' ', N'') + COALESCE(T16.LastName, N''))), T16.LatinName)")
        like = _like(token)
        cur.execute(f"""
            SELECT TOP 50
                T22.CardGuide       AS InvoiceGuide,
                ISNULL(T22.BillNumber,'') AS BillNumber,
                T22.BillDate,
                {name_expr}         AS PatientName,
                CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) AS PatientFileNo
            FROM dbo.TBL022 T22 WITH(NOLOCK)
            JOIN dbo.TBL016 T16 WITH(NOLOCK) ON T16.CardGuide = T22.AgentGuide
            WHERE T22.MainGuide = ? AND ISNULL(T22.LockRelations,0)=0
              AND (
                    {name_expr} LIKE ?
                 OR CAST(ISNULL(T22.BillNumber,'') AS nvarchar(50)) LIKE ?
                 OR CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) LIKE ?
              )
            ORDER BY T22.BillDate DESC, TRY_CONVERT(INT, T22.BillNumber) DESC;
        """, (ADMISSION_MAIN_GUID, like, like, like))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("search_open_admissions error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

def load_recent_open_admissions(limit=30):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        name_expr = ("COALESCE(T16.AgentName, RTRIM(LTRIM(COALESCE(T16.FirstName + N' ', N'') + "
                     "COALESCE(T16.FatherName + N' ', N'') + COALESCE(T16.LastName, N''))), T16.LatinName)")
        cur.execute(f"""
            SELECT TOP (?) 
                T22.CardGuide       AS InvoiceGuide,
                ISNULL(T22.BillNumber,'') AS BillNumber,
                T22.BillDate,
                {name_expr}         AS PatientName,
                CAST(ISNULL(T16.CardNumber,'') AS nvarchar(50)) AS PatientFileNo
            FROM dbo.TBL022 T22 WITH(NOLOCK)
            JOIN dbo.TBL016 T16 WITH(NOLOCK) ON T16.CardGuide = T22.AgentGuide
            WHERE T22.MainGuide = ? AND ISNULL(T22.LockRelations,0)=0
            ORDER BY T22.BillDate DESC, TRY_CONVERT(INT, T22.BillNumber) DESC;
        """, (int(limit), ADMISSION_MAIN_GUID))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("load_recent_open_admissions error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ========= ملخص تجميعي حسب الصنف (TBL007) =========
def fetch_item_summary(invoice_guid: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            ;WITH Base AS (
                SELECT
                    T23.ProductGuide                 AS ItemGuid,
                    SUM(ISNULL(T23.Quantity,0))      AS IssuedQty,
                    SUM(ISNULL(T23.TotalValue,0))    AS IssuedVal
                FROM dbo.TBL022 T22 WITH(NOLOCK)
                JOIN dbo.TBL023 T23 WITH(NOLOCK) ON T23.MainGuide = T22.CardGuide
                JOIN dbo.TBL085 T85 WITH(NOLOCK) ON TRY_CONVERT(uniqueidentifier, T23.BillCustom5) = T85.CardGuide
                WHERE T22.CardGuide = ?
                GROUP BY T23.ProductGuide
            ),
            Ret AS (
                SELECT
                    T23.ProductGuide                 AS ItemGuid,
                    SUM(ISNULL(T23.Quantity,0))      AS ReturnedQty,
                    SUM(ISNULL(T23.TotalValue,0))    AS ReturnedVal
                FROM dbo.TBL022 R22 WITH(NOLOCK)
                JOIN dbo.TBL023 T23 WITH(NOLOCK) ON T23.MainGuide = R22.CardGuide
                WHERE T23.SourceBill = ?
                GROUP BY T23.ProductGuide
            )
            SELECT
                CONVERT(nvarchar(36), COALESCE(Base.ItemGuid, Ret.ItemGuid)) AS ItemGuid,
                COALESCE(T7.ProductName, T7.LatinName, CONVERT(nvarchar(36), COALESCE(Base.ItemGuid, Ret.ItemGuid))) AS ItemName,
                CAST(ISNULL(Base.IssuedQty,0)   AS float) AS IssuedQty,
                CAST(ISNULL(Base.IssuedVal,0)   AS float) AS IssuedVal,
                CAST(ISNULL(Ret.ReturnedQty,0)  AS float) AS ReturnedQty,
                CAST(ISNULL(Ret.ReturnedVal,0)  AS float) AS ReturnedVal,
                CAST(ISNULL(Base.IssuedQty,0) - ISNULL(Ret.ReturnedQty,0) AS float) AS NetQty,
                CAST(ISNULL(Base.IssuedVal,0) - ISNULL(Ret.ReturnedVal,0) AS float) AS NetVal
            FROM Base
            FULL OUTER JOIN Ret ON Ret.ItemGuid = Base.ItemGuid
            LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = COALESCE(Base.ItemGuid, Ret.ItemGuid)
            ORDER BY ItemName;
        """, (invoice_guid, invoice_guid))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_item_summary error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ========= تفاصيل مع اسم المخزن من TBL008.WarehouseName =========
def fetch_details_view(invoice_guid: str):
    cn = get_conn(CONN_STR)
    if not cn:
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            ;WITH W AS (
                SELECT
                    T23.ProductGuide AS Item01,
                    T23.Quantity     AS NumberValue,
                    (T23.TotalValue / NULLIF(T23.Quantity, 0)) AS NumberValue2,
                    T23.TotalValue   AS NumberValue3,
                    T23.RecordDate   AS CardDate,
                    T23.StoreID      AS StoreGuide,
                    T85.CardNumber   AS CardNumber,
                    T22.CardGuide    AS invoiceGuide
                FROM dbo.TBL022 T22 WITH (NOLOCK)
                INNER JOIN dbo.TBL023 T23 WITH (NOLOCK) ON T22.CardGuide = T23.MainGuide
                INNER JOIN dbo.TBL085 T85 WITH (NOLOCK) ON CONVERT(uniqueidentifier, T23.BillCustom5) = T85.CardGuide
                WHERE T22.MainGuide = ? AND T22.CardGuide = ?
            ),
            SUB AS (
                SELECT
                    T023.SourceBill,
                    T023.ProductGuide,
                    SUM(T023.Quantity) AS NumberValue4
                FROM dbo.TBL022 AS T022 WITH (NOLOCK)
                INNER JOIN dbo.TBL023 AS T023 WITH (NOLOCK) ON T022.CardGuide = T023.MainGuide
                WHERE T022.MainGuide = ? AND T023.SourceBill = ?
                GROUP BY T023.SourceBill, T023.ProductGuide
            )
            SELECT
                W.Item01,
                COALESCE(T7.ProductName, T7.LatinName) AS ItemName,
                CAST(W.NumberValue   AS float) AS NumberValue,
                CAST(W.NumberValue2  AS float) AS NumberValue2,
                CAST(W.NumberValue3  AS float) AS NumberValue3,
                W.CardDate,
                W.StoreGuide,
                COALESCE(T8.WarehouseName, CONVERT(nvarchar(36), W.StoreGuide)) AS StoreName,
                W.CardNumber,
                CAST(COALESCE(SUB.NumberValue4, 0) AS float) AS NumberValue4,
                CAST(W.NumberValue - COALESCE(SUB.NumberValue4, 0) AS float) AS Float01
            FROM W
            LEFT JOIN SUB ON SUB.SourceBill = W.invoiceGuide AND SUB.ProductGuide = W.Item01
            LEFT JOIN dbo.TBL007 T7 WITH (NOLOCK) ON T7.CardGuide = W.Item01
            LEFT JOIN dbo.TBL008 T8 WITH (NOLOCK) ON T8.CardGuide = W.StoreGuide
            ORDER BY W.CardNumber;
        """, (ADMISSION_MAIN_GUID, invoice_guid, RETURNS_MAINGUID, invoice_guid))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("fetch_details_view error: %s", ex)
        return []
    finally:
        try: cn.close()
        except: pass

# ========= أسباب الخروج =========
def load_exit_reasons():
    cn = get_conn(CONN_STR)
    if not cn:
        logging.warning("load_exit_reasons: no DB connection")
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT TOP (10)
                   CONVERT(nvarchar(36), CardGuide) AS G,
                   COALESCE(CardName, LatinName, CONVERT(nvarchar(36), CardGuide)) AS N
            FROM dbo.TBL081 WITH(NOLOCK)
            WHERE CategoryType = TRY_CONVERT(uniqueidentifier, ?)
            ORDER BY N
        """, (EXIT_REASON_CATEGORY_GUID,))
        rows = [(str(r.G), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]
        logging.warning("ExitReasons loaded: %d row(s)", len(rows))
        return rows
    except Exception:
        logging.exception("load_exit_reasons error")
        return []
    finally:
        try: cn.close()
        except: pass

# ========= حفظ الخروج =========
def commit_discharge(invoice_guid: str, exit_date: date, user_guide: str, exit_reason_guid: str) -> int:
    """
    - يضيف بطاقة خروج في TBL085:
        CardGuide, TypeGuide, CardNumber(autonumber), InvoiceGuide, ByUser, Notes, DateValue01(تاريخ),
        ExitResone
    - يحدّث TBL022: LockRelations=1, BillNotes2, DateValue01, ExitResone
    - يرجّع CardNumber (رقم إذن الخروج).
    """
    cn = get_conn(CONN_STR)
    if not cn:
        raise RuntimeError("لا يوجد اتصال بقاعدة البيانات")
    try:
        cn.autocommit = False
        cur = cn.cursor()

        head_guid = str(uuid.uuid4()).upper()
        card_no   = _next_cardnumber_85_by_type(cn, DISCHARGE_TYPEGUID)  # ترقيم على CardNumber

        # إدراج بطاقة الخروج في TBL085 — بدون BillDate
        cur.execute("""
            INSERT INTO dbo.TBL085
                (CardGuide, TypeGuide, CardNumber, InvoiceGuide, ByUser, Notes, DateValue01, ExitResone)
            VALUES (?,?,?,?,?,?,?,?)
        """, (
            head_guid, DISCHARGE_TYPEGUID, str(card_no),
            invoice_guid, user_guide,
            "خروج المريض",  # Notes مختصرة
            exit_date, exit_reason_guid
        ))

        # تحديث تذكرة الدخول (TBL022)
        cur.execute("""
            UPDATE dbo.TBL022
            SET LockRelations = 1,
                BillNotes2 = CONCAT(N'تم خروج الحالة على اذن خروج (', ?, N') بتاريخ ', CONVERT(nvarchar(10), ?, 120)),
                DateValue01 = ?,
                ExitResone  = ?
            WHERE CardGuide = ?
        """, (str(card_no), exit_date, exit_date, exit_reason_guid, invoice_guid))

        cn.commit()
        return card_no
    except Exception as ex:
        try: cn.rollback()
        except: pass
        logging.exception("commit_discharge failed")
        raise
    finally:
        try: cn.close()
        except: pass

# ========= الواجهة =========
def make_discharge_tab(page: ft.Page, current_user: dict):
    selected = {"rec": None}

    # حقول الرأس
    dp_date = ft.DatePicker(value=date.today())
    btn_date = ft.FilledButton("تاريخ الخروج", icon=ft.Icons.CALENDAR_MONTH, on_click=lambda e: page.open(dp_date))
    tf_exit_no = ft.TextField(label="رقم إذن الخروج (تلقائي)", width=220, text_align=ft.TextAlign.RIGHT, read_only=True)
    dd_exit_reason = ft.Dropdown(label="سبب الخروج (مطلوب)", width=260)
    txt_status = ft.Text("", color=ft.Colors.BLUE_700)

    def load_exit_reason_options():
        opts = load_exit_reasons()
        if not opts:
            dd_exit_reason.options = [ft.dropdown.Option(key="", text="لا توجد أسباب خروج (تحقق من التصنيف/البيانات)")]
            dd_exit_reason.value = ""
        else:
            dd_exit_reason.options = [ft.dropdown.Option(key=g, text=n) for g, n in opts]
            dd_exit_reason.value = None
        page.update()

    # بحث التذاكر
    patient_search = ft.TextField(
        label="بحث (اسم/رقم ملف/رقم تذكرة)",
        expand=True, text_align=ft.TextAlign.RIGHT, suffix_icon=ft.Icons.SEARCH
    )
    patient_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("رقم التذكرة")),
                 ft.DataColumn(ft.Text("اسم المريض")),
                 ft.DataColumn(ft.Text("الإجراء"))],
        rows=[],
    )

    # ملخص
    summary_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("الصنف")),
                 ft.DataColumn(ft.Text("مصروف (كمية)")),
                 ft.DataColumn(ft.Text("مرتجع (كمية)")),
                 ft.DataColumn(ft.Text("صافي (كمية)")),
                 ft.DataColumn(ft.Text("قيمة المصروف")),
                 ft.DataColumn(ft.Text("قيمة المرتجع")),
                 ft.DataColumn(ft.Text("صافي القيمة"))],
        rows=[],
        heading_row_color=ft.Colors.BLUE_50,
    )

    # تفاصيل
    details_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("الصنف")),
                 ft.DataColumn(ft.Text("المصروف")),
                 ft.DataColumn(ft.Text("مرتجع")),
                 ft.DataColumn(ft.Text("المتبقي")),
                 ft.DataColumn(ft.Text("سعر/وحدة")),
                 ft.DataColumn(ft.Text("قيمة الصرف")),
                 ft.DataColumn(ft.Text("التاريخ")),
                 ft.DataColumn(ft.Text("المخزن")),
                 ft.DataColumn(ft.Text("بطاقة أرشيف"))],
        rows=[],
        heading_row_color=ft.Colors.GREY_100,
    )

    def clear_ui():
        selected["rec"] = None
        tf_exit_no.value = ""
        dd_exit_reason.value = None
        txt_status.value = ""
        summary_table.rows.clear()
        details_table.rows.clear()
        patient_table.rows.clear()
        patient_search.value = ""
        page.update()

    def load_recent():
        patient_table.rows.clear()
        raw = load_recent_open_admissions(30) or []
        if not raw:
            patient_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))
            ]))
        else:
            for r in raw:
                btn = ft.FilledButton("اختيار", width=80, height=30,
                                      on_click=lambda _, rec=r: pick_patient(rec))
                patient_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(r.get("BillNumber","")))),
                    ft.DataCell(ft.Text(r.get("PatientName",""))),
                    ft.DataCell(btn),
                ]))
        page.update()

    def on_patient_search_change(e):
        q = (e.control.value or "").strip()
        patient_table.rows.clear()
        if len(q) < 2:
            load_recent()
            return
        raw = search_open_admissions(q) or []
        if not raw:
            patient_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا نتائج")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text(""))
            ]))
        else:
            for r in raw:
                btn = ft.FilledButton("اختيار", width=80, height=30,
                                      on_click=lambda _, rec=r: pick_patient(rec))
                patient_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(r.get("BillNumber","")))),
                    ft.DataCell(ft.Text(r.get("PatientName",""))),
                    ft.DataCell(btn),
                ]))
        page.update()

    def pick_patient(rec):
        selected["rec"] = rec
        patient_search.value = f"{rec.get('PatientName','')} — تذكرة {rec.get('BillNumber','')}"
        patient_table.rows.clear()
        build_summary_and_details(rec["InvoiceGuide"])

    def build_summary_and_details(invoice_guid: str):
        # Summary (per item)
        summary_table.rows.clear()
        rows = fetch_item_summary(invoice_guid) or []
        totals = {"iq":0.0, "rq":0.0, "iv":0.0, "rv":0.0}
        if not rows:
            summary_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا توجد حركة")),
                ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")),
                ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")),
            ]))
        else:
            for r in rows:
                name = str(r.get("ItemName") or r.get("ItemGuid") or "—")
                iq = float(r.get("IssuedQty",0) or 0)
                rq = float(r.get("ReturnedQty",0) or 0)
                iv = float(r.get("IssuedVal",0) or 0)
                rv = float(r.get("ReturnedVal",0) or 0)
                summary_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(name)),
                    ft.DataCell(ft.Text(f"{iq:.2f}")),
                    ft.DataCell(ft.Text(f"{rq:.2f}")),
                    ft.DataCell(ft.Text(f"{(iq-rq):.2f}")),
                    ft.DataCell(ft.Text(f"{iv:.2f}")),
                    ft.DataCell(ft.Text(f"{rv:.2f}")),
                    ft.DataCell(ft.Text(f"{(iv-rv):.2f}")),
                ]))
                totals["iq"] += iq; totals["rq"] += rq; totals["iv"] += iv; totals["rv"] += rv

            summary_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("الإجمالي", weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text(f"{totals['iq']:.2f}")),
                ft.DataCell(ft.Text(f"{totals['rq']:.2f}")),
                ft.DataCell(ft.Text(f"{(totals['iq']-totals['rq']):.2f}")),
                ft.DataCell(ft.Text(f"{totals['iv']:.2f}")),
                ft.DataCell(ft.Text(f"{totals['rv']:.2f}")),
                ft.DataCell(ft.Text(f"{(totals['iv']-totals['rv']):.2f}")),
            ]))

        # Details
        details_table.rows.clear()
        det = fetch_details_view(invoice_guid) or []
        if not det:
            details_table.rows.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("لا تفاصيل")),
                ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")),
                ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")),
                ft.DataCell(ft.Text("")), ft.DataCell(ft.Text("")),
            ]))
        else:
            for d in det:
                # CardDate قد يكون datetime/None
                cd = d.get("CardDate")
                cd_txt = cd.strftime("%Y-%m-%d") if hasattr(cd, "strftime") else (str(cd) if cd is not None else "")
                details_table.rows.append(ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(d.get("ItemName","") or d.get("Item01","")))),
                    ft.DataCell(ft.Text(f"{float(d.get('NumberValue',0) or 0):.2f}")),
                    ft.DataCell(ft.Text(f"{float(d.get('NumberValue4',0) or 0):.2f}")),
                    ft.DataCell(ft.Text(f"{float(d.get('Float01',0) or 0):.2f}")),
                    ft.DataCell(ft.Text(f"{float(d.get('NumberValue2',0) or 0):.2f}")),
                    ft.DataCell(ft.Text(f"{float(d.get('NumberValue3',0) or 0):.2f}")),
                    ft.DataCell(ft.Text(cd_txt)),
                    ft.DataCell(ft.Text(str(d.get("StoreName","") or ""))),
                    ft.DataCell(ft.Text(str(d.get("CardNumber","") or ""))),
                ]))
        page.update()

    def do_commit(_):
        if not selected["rec"]:
            _snack(page, "اختر تذكرة مريض أولًا"); return
        if not dp_date.value:
            _snack(page, "اختر تاريخ الخروج"); return
        if not dd_exit_reason.value:
            _snack(page, "اختر سبب الخروج"); return
        try:
            card_no = commit_discharge(
                selected["rec"]["InvoiceGuide"],
                dp_date.value,
                current_user.get("UsGuide") or "",
                dd_exit_reason.value,
            )
            tf_exit_no.value = str(card_no)
            txt_status.value = f"تم إصدار إذن خروج رقم {card_no} وتم قفل التذكرة."
            page.update()
            _snack(page, f"تم الخروج — رقم البطاقة (85): {card_no}", ok=True)
            # تصفير الشاشة بعد إظهار الرقم
            clear_ui()
            load_recent()
            load_exit_reason_options()
        except Exception as ex:
            _snack(page, f"فشل الإنهاء: {ex}")

    # ربط
    patient_search.on_change = on_patient_search_change
    patient_search.on_submit = on_patient_search_change

    header_row = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        controls=[
            ft.Text("خروج مريض", size=18, weight=ft.FontWeight.BOLD),
            ft.Row(spacing=10, controls=[
                dd_exit_reason,
                btn_date, dp_date, tf_exit_no,
                ft.FilledButton("إتمام الخروج", icon=ft.Icons.CHECK_CIRCLE,
                                bgcolor=ft.Colors.GREEN_700, color=ft.Colors.WHITE,
                                on_click=do_commit)
            ])
        ],
    )

    ui = ft.Container(
        padding=14,
        content=ft.Column(
            spacing=16,
            controls=[
                header_row,
                ft.Text("اختيار التذكرة", weight=ft.FontWeight.BOLD),
                ft.Row([patient_search]),
                ft.Container(content=patient_table, height=220,
                             border=ft.border.all(1, ft.Colors.GREY_300),
                             border_radius=6, padding=5, bgcolor=ft.Colors.GREY_50),
                ft.Divider(),
                ft.Text("ملخص الحركة حسب الصنف", weight=ft.FontWeight.BOLD),
                ft.Container(content=ft.ListView(controls=[summary_table], expand=False), height=260),
                ft.Text("تفاصيل الأصناف", weight=ft.FontWeight.BOLD),
                ft.Container(content=ft.ListView(controls=[details_table], expand=False), height=300),
                ft.Row([ft.Container(expand=True), txt_status]),
            ],
        ),
    )

    load_recent()
    load_exit_reason_options()
    return ui
