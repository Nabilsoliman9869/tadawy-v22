# ui_reports.py
# -*- coding: utf-8 -*-
import logging
from datetime import date, datetime
import re
import pyodbc
import flet as ft

from db_core import get_conn
from config import CONN_STR
from reports_acl import get_user_reports

# ---------------- helpers: code normalization ----------------
def _split_code(code_raw: str):
    """
    يرجّع (display_code, sp_name)
      display_code: ما نبحث به عن الاسم في TBLRPT_ROLE_DEFAULTS
      sp_name: اسم الإجراء للتنفيذ
    يقبل صيغ مثل: SP:ProcName أو ProcName.
    """
    c = (code_raw or "").strip()
    up = c.upper()
    if up.startswith("SP:") or up.startswith("PROC:"):
        sp = c.split(":", 1)[1].strip()
        return sp, sp
    return c, c


def _normalize_reports(reports_raw):
    """
    يقبل:
      - list[dict]: [{"code":"X", "name":"..."}]
      - list[str]:  ["X","Y"]
    ويرجّع list[dict] بالشكل:
      {"code": raw, "name": name, "sp": sp_name, "dcode": display_code}
    """
    out = []
    for r in (reports_raw or []):
        if isinstance(r, dict):
            raw = str(r.get("code") or "").strip()
            dcode, sp = _split_code(raw)
            name = (r.get("name") or dcode or "").strip()
            if dcode:
                out.append({"code": raw, "name": name, "sp": sp, "dcode": dcode})
        elif isinstance(r, str):
            raw = r.strip()
            dcode, sp = _split_code(raw)
            if dcode:
                out.append({"code": raw, "name": dcode, "sp": sp, "dcode": dcode})
    # dedup by dcode
    seen = set(); dedup = []
    for r in out:
        k = r["dcode"].upper()
        if k in seen:
            continue
        seen.add(k); dedup.append(r)
    dedup.sort(key=lambda x: x["name"])
    return dedup


# --------- DB execution with reconnect & fallback params ----------
def _exec_sp_with_reconnect(sp_name: str, params: dict, cn_holder: dict):
    """
    ينفّذ EXEC dbo.<sp_name> مع باراميترات اختيارية.
    يعيد cursor جاهز مع .description ونتائج.
    يعيد فتح الاتصال تلقائيًا إذا لزم.
    """
    sp = (sp_name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", sp):
        raise RuntimeError("كود التقرير غير صحيح. استخدم اسم الإجراء المخزن كما هو.")

    def _open():
        cn = get_conn(CONN_STR)
        if not cn:
            raise RuntimeError("فشل الاتصال بقاعدة البيانات.")
        cn_holder["cn"] = cn
        return cn

    cn = cn_holder.get("cn") or _open()
    cur = cn.cursor()

    def _do_exec(with_params: bool):
        if with_params and params:
            names = list(params.keys())
            assigns = ", ".join(f"@{n} = ?" for n in names)
            sql = f"EXEC dbo.{sp} {assigns}"
            values = [params[n] for n in names]
            cur.execute(sql, values)
        else:
            cur.execute(f"EXEC dbo.{sp}")

    try:
        try:
            _do_exec(with_params=True)
        except Exception as ex1:
            logging.warning("report exec with params failed, retry without params: %s", ex1)
            _do_exec(with_params=False)
    except pyodbc.OperationalError:
        # reconnect and retry once
        try:
            cn.close()
        except:
            pass
        cn = _open(); cur = cn.cursor()
        _do_exec(with_params=bool(params))
    return cur


# ---------- UI ----------
AR_LABELS = {
    # تقارير الخروج
    "BillDate":        "تاريخ الدخول",
    "BillNumber":      "رقم إذن الدخول",
    "PatientName":     "اسم المريض",
    "DoctorName":      "سرير-غرفة",
    "ProjectName":     "تصنيف الدخول",
    "CompanionName":   "اسم الجهة",
    "ExitDate":        "تاريخ الخروج",
    "ExitCardNumber":  "رقم إذن الخروج",
    "ExitResoneName":  "سبب الخروج",
    # تفصيل/ملخص صرف أصناف (إن ظهرت بالإنجليزية)
    "ItemName":        "الصنف",
    "Qty":             "الكمية",
    "Price":           "السعر",
    "LineTotal":       "الإجمالي",
    "IssuedQty":       "المصروف",
    "PrevReturnedQty": "مرتجع سابق",
    "WarehouseName":   "المخزن",
    "CostCenter":      "سرير/غرفة",
    "AgentName":       "المريض/العميل",
    "BillDateX":       "تاريخ الحركة",
    "InvoiceNo":       "رقم الفاتورة",
    "LastIssuedTo":    "آخر مصروف إليه",
    "LastPurchasePrice": "آخر سعر شراء",
}
HIDE_COLS = {"LockRelations", "AdmissionType", "InvoiceGuide"}  # نخفيها من الجدول

def _is_guid_col(col_name: str):
    n = (col_name or "").lower()
    # أخفي أي عمود يدل على GUID/Guide أو يحتوي "معرف"
    return n.endswith("guide") or "guid" in n or "mainguide" in n or "invoiceguide" in n or "معرف" in (col_name or "")

def _fmt_cell(val):
    if isinstance(val, (datetime, date)):
        return val.strftime("%Y-%m-%d")
    if val is None:
        return ""
    return str(val)


def make_reports_tab(page: ft.Page, current_user: dict) -> ft.Control:
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Container(padding=14, content=ft.Text("فشل الاتصال بقاعدة البيانات.", color=ft.Colors.RED))

    user_guide = (current_user or {}).get("UsGuide") or ""
    roles = (current_user or {}).get("Roles") or []

    # جلب قائمة التقارير
    try:
        reports_raw = get_user_reports(cn, user_guide, roles)
    except Exception:
        logging.exception("get_user_reports failed")
        reports_raw = []

    reports = _normalize_reports(reports_raw)

    # تحميل أسماء العرض (العربية) من TBLRPT_ROLE_DEFAULTS بناءً على dcode
    try:
        missing = [r["dcode"] for r in reports]
        if missing:
            cur = cn.cursor()
            marks = ",".join("?" for _ in missing)
            cur.execute(f"""
                SELECT UPPER(ReportCode) AS C, ISNULL(ReportName, ReportCode) AS N
                FROM dbo.TBLRPT_ROLE_DEFAULTS WITH (NOLOCK)
                WHERE UPPER(ReportCode) IN ({marks})
            """, [m.upper() for m in missing])
            name_map = {str(c).upper(): str(n) for c, n in cur.fetchall()}
            for r in reports:
                r["name"] = name_map.get(r["dcode"].upper(), r["name"])
    except Exception:
        logging.exception("load report names failed")

    # ===== فلاتر عامة =====
    state_dd = ft.Dropdown(
        label="الحالة",
        width=180,
        options=[
            ft.dropdown.Option(key="ALL", text="الكل"),
            ft.dropdown.Option(key="OPEN", text="موجود"),
            ft.dropdown.Option(key="LOCKED", text="خروج"),
        ],
        value="ALL",
    )
    from_date = ft.TextField(label="من تاريخ (YYYY-MM-DD)", width=180, text_align=ft.TextAlign.RIGHT)
    to_date   = ft.TextField(label="إلى تاريخ (YYYY-MM-DD)", width=180, text_align=ft.TextAlign.RIGHT)
    only_no_reason = ft.Checkbox(label="بدون سبب خروج فقط", value=False)

    # ===== فلاتر متقدمة للتقارير الصيدلية/المستلزمات =====
    store_tf     = ft.TextField(label="Store GUID (اختياري)", width=200, text_align=ft.TextAlign.RIGHT)
    agent_tf     = ft.TextField(label="Agent GUID (اختياري)", width=200, text_align=ft.TextAlign.RIGHT)
    item_tf      = ft.TextField(label="Item GUID (اختياري)",  width=200, text_align=ft.TextAlign.RIGHT)
    typeguide_tf = ft.TextField(label="TypeGuide (اختياري)",  width=220, text_align=ft.TextAlign.RIGHT)
    curr_tf      = ft.TextField(label="Currency GUID (اختياري)", width=220, text_align=ft.TextAlign.RIGHT)

    # فلاتر خاصة لـ Inventory_Turnover (أسماء باراميترات مختلفة)
    gr_tf    = ft.TextField(label="Gr (مجموعة)", width=160, text_align=ft.TextAlign.RIGHT)
    it2_tf   = ft.TextField(label="It (مادة)",   width=160, text_align=ft.TextAlign.RIGHT)
    store2_tf= ft.TextField(label="Store (مستودع)", width=160, text_align=ft.TextAlign.RIGHT)
    pos_tf   = ft.TextField(label="Pos (فرع/نقطة)", width=160, text_align=ft.TextAlign.RIGHT)

    # نتيجة
    table = ft.DataTable(columns=[ft.DataColumn(ft.Text("النتائج"))],
                         rows=[ft.DataRow(cells=[ft.DataCell(ft.Text("اختر تقريرًا ثم اضغط تشغيل"))])])

    # أطر تمرير (أفقي + رأسي)
    vscroll_col = ft.Column(controls=[table], scroll=ft.ScrollMode.ALWAYS, expand=True)
    hscroll_row = ft.Row(controls=[vscroll_col], scroll=ft.ScrollMode.ALWAYS, expand=True)
    table_host = ft.Container(content=hscroll_row, border=ft.border.all(1, ft.Colors.GREY_300),
                              border_radius=8, padding=6, height=460)

    def _set_wait(msg="جاري التنفيذ ..."):
        table.columns = [ft.DataColumn(ft.Text("الحالة"))]
        table.rows = [ft.DataRow(cells=[ft.DataCell(ft.Text(msg))])]
        page.update()

    def _set_error(err: str):
        table.columns = [ft.DataColumn(ft.Text("خطأ"))]
        table.rows = [ft.DataRow(cells=[ft.DataCell(ft.Text(err))])]
        page.update()

    def _parse_date(s: str | None):
        s = (s or "").strip()
        if not s:
            return None
        try:
            dt = datetime.strptime(s, "%Y-%m-%d")
            return dt.date()
        except Exception:
            return None

    def _build_params_for(sp_name_upper: str):
        """
        يبني باراميترات ملائمة بناءً على اسم التقرير.
        - DISCHARGE: DateFrom/DateTo + LockedOnly + ExitReasonIsNull
        - ITEM_ISSUES/INVENTORY_TURNOVER: FromDate/ToDate (+ البدائل ذات الشرطة السفلية) + Store/Agent/Item/TypeGuide/Currency
        """
        params = {}
        fd = _parse_date(from_date.value)
        td = _parse_date(to_date.value)

        if "DISCHARGE" in sp_name_upper or "PAT_DISCHARGESWITHREASON" in sp_name_upper:
            if fd: params["DateFrom"] = fd
            if td: params["DateTo"]   = td
            st = state_dd.value or "ALL"
            if st == "OPEN":
                params["LockedOnly"] = 0
            elif st == "LOCKED":
                params["LockedOnly"] = 1
            if only_no_reason.value:
                params["ExitReasonIsNull"] = 1
            return params

        # صيدلية/مستلزمات + Inventory_Turnover
        # أسماء قياسية:
        if fd: params["FromDate"] = fd
        if td: params["ToDate"]   = td
        if store_tf.value.strip():     params["Store"]    = store_tf.value.strip()
        if agent_tf.value.strip():     params["Agent"]    = agent_tf.value.strip()
        if item_tf.value.strip():      params["Item"]     = item_tf.value.strip()
        if typeguide_tf.value.strip(): params["TypeGuide"]= typeguide_tf.value.strip()
        if curr_tf.value.strip():      params["Currency"] = curr_tf.value.strip()

        # Inventory_Turnover يسند أسماء مختلفة: From_Date/To_Date/Gr/It/Store/Pos
        if "INVENTORY_TURNOVER" in sp_name_upper:
            # لو وضعت GUIDs العامة بالأعلى، ننسخها لأسماء هذا الإجراء
            if fd: params["From_Date"] = fd
            if td: params["To_Date"]   = td
            if gr_tf.value.strip():     params["Gr"]    = gr_tf.value.strip()
            if it2_tf.value.strip():    params["It"]    = it2_tf.value.strip()
            if store2_tf.value.strip(): params["Store"] = store2_tf.value.strip()
            if pos_tf.value.strip():    params["Pos"]   = pos_tf.value.strip()

        return params

    def run_report(sp_name: str):
        _set_wait()
        try:
            sp_up = (sp_name or "").upper().strip()
            params = _build_params_for(sp_up)

            cn_holder = {"cn": cn}
            cur = _exec_sp_with_reconnect(sp_name, params, cn_holder)
            rows = cur.fetchall()
            cols = [d[0] for d in (cur.description or [])] if cur.description else []

            # إن لم تُرجع أعمدة
            if not cols:
                table.columns = [ft.DataColumn(ft.Text("النتيجة"))]
                table.rows = [ft.DataRow(cells=[ft.DataCell(ft.Text("لا توجد بيانات"))])]
                page.update()
                return

            # إخفاء الأعمدة غير المرغوبة + ترجمة العناوين
            visible_cols = []
            headers = []
            for c in cols:
                if c in HIDE_COLS or _is_guid_col(c):
                    continue
                visible_cols.append(c)
                headers.append(ft.DataColumn(ft.Text(AR_LABELS.get(c, c))))

            # تأمين على الأقل عمود مرئي واحد
            if not visible_cols:
                visible_cols = [cols[0]]
                headers = [ft.DataColumn(ft.Text(AR_LABELS.get(cols[0], cols[0])))]
            table.columns = headers
            table.rows = []

            for r in rows:
                cells = []
                for c in visible_cols:
                    i = cols.index(c)
                    val = r[i] if i < len(r) else None
                    cells.append(ft.DataCell(ft.Text(_fmt_cell(val))))
                table.rows.append(ft.DataRow(cells=cells))

            page.update()

        except Exception as ex:
            logging.exception("run_report failed")
            _set_error(str(ex))
            page.snack_bar = ft.SnackBar(ft.Text(f"فشل تشغيل التقرير: {ex}"), bgcolor=ft.Colors.RED_100)
            page.snack_bar.open = True
            page.update()

    # قائمة التقارير (يمين)
    reports_list = ft.ListView(height=420, spacing=6, padding=8, controls=[])
    if not reports:
        reports_list.controls.append(
            ft.ListTile(
                title=ft.Text("لا توجد تقارير مفعّلة لهذا المستخدم."),
                subtitle=ft.Text("راجع TBLRPT_ROLE_DEFAULTS و/أو TBL125.ReportsOverride"),
            )
        )
    else:
        for r in reports:
            title = r.get("name") or r.get("dcode") or "بدون اسم"
            sp    = r.get("sp")   or r.get("dcode") or ""
            btn = ft.FilledButton("تشغيل", icon=ft.Icons.PLAY_ARROW,
                                  on_click=lambda e, proc=sp: run_report(proc))
            reports_list.controls.append(
                ft.ListTile(title=ft.Text(title), subtitle=ft.Text(sp), trailing=btn)
            )

    # زر إعادة تحميل القائمة
    def reload_reports(e=None):
        reports_list.controls.clear()
        try:
            rr = _normalize_reports(get_user_reports(cn, user_guide, roles))
            if rr:
                # أسماء العرض من defaults
                try:
                    miss = [x["dcode"] for x in rr]
                    cur = cn.cursor()
                    marks = ",".join("?" for _ in miss)
                    cur.execute(f"""
                        SELECT UPPER(ReportCode) AS C, ISNULL(ReportName, ReportCode) AS N
                        FROM dbo.TBLRPT_ROLE_DEFAULTS WITH (NOLOCK)
                        WHERE UPPER(ReportCode) IN ({marks})
                    """, [m.upper() for m in miss])
                    nm = {str(c).upper(): str(n) for c, n in cur.fetchall()}
                    for x in rr:
                        x["name"] = nm.get(x["dcode"].upper(), x["name"])
                except Exception:
                    logging.exception("reload names failed")

                for x in rr:
                    title = x.get("name") or x.get("dcode") or "بدون اسم"
                    sp    = x.get("sp")   or x.get("dcode") or ""
                    btn = ft.FilledButton("تشغيل", icon=ft.Icons.PLAY_ARROW,
                                          on_click=lambda e, proc=sp: run_report(proc))
                    reports_list.controls.append(ft.ListTile(title=ft.Text(title), subtitle=ft.Text(sp), trailing=btn))
            else:
                reports_list.controls.append(
                    ft.ListTile(title=ft.Text("لا توجد تقارير مفعّلة."), subtitle=ft.Text("حدّث TBLRPT_ROLE_DEFAULTS / Overrides"))
                )
        except Exception as ex:
            logging.exception("reload reports failed")
            page.snack_bar = ft.SnackBar(ft.Text(f"فشل تحديث التقارير: {ex}"))
            page.snack_bar.open = True
        page.update()

    reload_btn = ft.OutlinedButton("تحديث قائمة التقارير", icon=ft.Icons.REFRESH, on_click=reload_reports)

    # ---- التخطيط العام ----
    root = ft.Container(
        padding=14,
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Text("التقارير", size=18, weight=ft.FontWeight.BOLD),
                ft.Divider(),
                ft.ResponsiveRow(
                    [
                        ft.Container(
                            content=ft.Column(
                                spacing=8,
                                controls=[
                                    ft.Text("قائمة التقارير", weight=ft.FontWeight.BOLD),
                                    reload_btn,
                                    ft.Container(content=reports_list,
                                                 border=ft.border.all(1, ft.Colors.GREY_300),
                                                 border_radius=8, padding=6, height=460),
                                ],
                            ),
                            col=4,
                        ),
                        ft.Container(
                            content=ft.Column(
                                spacing=10,
                                controls=[
                                    ft.Text("فلاتر عامة", weight=ft.FontWeight.BOLD),
                                    ft.Row([state_dd, from_date, to_date, only_no_reason], wrap=True, spacing=10),
                                    ft.Text("فلاتر متقدمة (اختيارية)", weight=ft.FontWeight.BOLD),
                                    ft.Row([store_tf, agent_tf, item_tf, typeguide_tf, curr_tf], wrap=True, spacing=10),
                                    ft.Text("Inventory_Turnover (اختياري)", weight=ft.FontWeight.BOLD),
                                    ft.Row([gr_tf, it2_tf, store2_tf, pos_tf], wrap=True, spacing=10),
                                    ft.Text("النتائج", weight=ft.FontWeight.BOLD),
                                    table_host,
                                ],
                            ),
                            col=8,
                        ),
                    ],
                    run_spacing=10,
                ),
            ],
        ),
    )
    return root
