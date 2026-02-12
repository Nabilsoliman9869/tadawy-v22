# -*- coding: utf-8 -*-
"""
Inquiries Tab (استعلامات)
- قسم 1: استعلام مريض (TBL016) بالاسم/الهواتف/الرقم القومي/رقم الملف
- قسم 2: استعلام خدمة/صنف (TBL007) + عرض سعر حسب الجهة (TBL092) أو سعر المستهلك (TBL007)
"""

import flet as ft
import logging
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN

from db_core import get_conn
from config import CONN_STR

__all__ = ["make_inquiries_tab"]

# ===== إعدادات تقريب =====
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"
def _q2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x or 0)).quantize(PRICE_Q, rounding=mode)
def fmt_money(x): return f"{_q2(Decimal(str(x or 0))):.2f}"

# ===== أدوات عامة =====
def _table_cols(cn, table):
    if not cn: return {}
    cur = cn.cursor()
    cur.execute("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", (f"dbo.{table}",))
    return {r[0].lower(): r[0] for r in cur.fetchall()}

def _pick(cols_map, *candidates):
    for c in candidates:
        if c and c.lower() in cols_map:
            return cols_map[c.lower()]
    return None

# ======= قسم (أ): استعلام المرضى =======
def search_patients(cn, q: str, limit=40):
    if not cn: return []
    like = f"%{q}%"
    name_expr = ("COALESCE(AgentName, RTRIM(LTRIM(COALESCE(FirstName + N' ', N'') + "
                 "COALESCE(FatherName + N' ', N'') + COALESCE(LastName, N''))), LatinName)")
    sql = f"""
        SELECT TOP (?)
            CAST(CardGuide AS nvarchar(36)) AS Id,
            {name_expr} AS N,
            CAST(ISNULL(CardNumber,'') AS nvarchar(50)) AS FileNo,
            CAST(ISNULL(Mobile,'')     AS nvarchar(50)) AS Mobile,
            CAST(ISNULL(Phone,'')      AS nvarchar(50)) AS Phone,
            CAST(ISNULL(Phone2,'')     AS nvarchar(50)) AS Phone2,
            CAST(ISNULL(IDNumber,'')   AS nvarchar(50)) AS IDNumber
        FROM dbo.TBL016 WITH (NOLOCK)
        WHERE
            {name_expr} LIKE ? OR
            ISNULL(Mobile,'')   LIKE ? OR
            ISNULL(Phone,'')    LIKE ? OR
            ISNULL(Phone2,'')   LIKE ? OR
            ISNULL(IDNumber,'') LIKE ? OR
            ISNULL(CardNumber,'') LIKE ?
        ORDER BY {name_expr}
    """
    cur = cn.cursor()
    cur.execute(sql, (int(limit), like, like, like, like, like, like))
    rows = []
    for r in cur.fetchall():
        rows.append({
            "Id": str(r.Id),
            "Name": str(getattr(r, "N", "") or ""),
            "FileNo": str(getattr(r, "FileNo", "") or ""),
            "Mobile": str(getattr(r, "Mobile", "") or ""),
            "Phone":  str(getattr(r, "Phone", "") or ""),
            "Phone2": str(getattr(r, "Phone2", "") or ""),
            "IDNumber": str(getattr(r, "IDNumber", "") or ""),
        })
    return rows

# ======= قسم (ب): استعلام الخدمات/الأصناف + التسعير =======
def search_projects(cn, q: str, limit=40):
    if not cn: return []
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP (?) CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(ProjectName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL049 WITH (NOLOCK)
        WHERE (ProjectName LIKE ? OR LatinName LIKE ?)
        ORDER BY N
    """, (int(limit), f"%{q}%", f"%{q}%"))
    return [(str(r.Id), str(getattr(r, "N", "") or "")) for r in cur.fetchall()]

def search_items(cn, q: str, limit=100):
    if not cn: return []
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return []
    name_candidates = ('productname','itemname','displayname','arabicname','latinname','engname','name','arname','statementname')
    name_cols = [cols[c] for c in cols.keys() if c in name_candidates]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    bc_candidates   = ('barcode','barcode1','barcode2','bar_code','code','cardcode','itemcode','productcode')
    bc_cols = [cols[c] for c in cols.keys() if c in bc_candidates]
    like_cols = (name_cols or []) + (bc_cols or [])
    where, params = "1=1", []
    if like_cols and q:
        like_expr = " OR ".join([f"{c} LIKE ?" for c in like_cols])
        where = f"({like_expr})"
        params = [f"%{q}%"] * len(like_cols)
    sql = f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS ProductGuide,
            {name_expr} AS N
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
        ORDER BY N
    """
    cur = cn.cursor(); cur.execute(sql, params)
    return [(str(r.ProductGuide), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def find_item_by_exact_code(cn, code: str):
    if not cn: return None
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return None
    name_candidates = ('productname','itemname','displayname','arabicname','latinname','engname','name','arname','statementname')
    name_cols = [cols[c] for c in cols if c in name_candidates]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    eq_cols = [c for c in [
        _pick(cols,'Barcode'), _pick(cols,'Barcode1'), _pick(cols,'Barcode2'),
        _pick(cols,'Barcode3'), _pick(cols,'CardCode'), _pick(cols,'Code'), _pick(cols,'ItemCode')
    ] if c]
    if not eq_cols:
        return None
    where = "(" + " OR ".join([f"{c} = ?" for c in eq_cols]) + ")"
    params = [code for _ in eq_cols]
    sql = f"""
        SELECT TOP 1 CAST({id_col} AS nvarchar(36)) AS ProductGuide, {name_expr} AS N
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
    """
    cur = cn.cursor(); cur.execute(sql, params)
    r = cur.fetchone()
    return (str(r.ProductGuide), str(getattr(r,'N', str(r.ProductGuide)))) if r else None

def get_price_for_project_or_enduser(cn, product_guid: str, project_guid: str|None):
    try:
        if not cn or not product_guid:
            return _q2(Decimal('0')), _q2(Decimal('0'))

        cur = cn.cursor()

        # سعر المستهلك (من TBL007)
        cols007 = _table_cols(cn, 'TBL007')
        id_col = _pick(cols007, 'CardGuide','ProductID','ID','Guid')
        enduser_col = cols007.get('enduserprice')
        if enduser_col:
            cur.execute(f"SELECT CAST(ISNULL({enduser_col},0) AS float) AS P FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?", (product_guid,))
            r = cur.fetchone()
            price_cons = _q2(Decimal(str(getattr(r,'P', 0) or 0))) if r else _q2(Decimal('0'))
        else:
            fallback_cols = [cols007[c] for c in (
                'wholeprice','agentprice','salesprice','unitprice','price','enduserprice2',
                'wholeprice2','agentprice2'
            ) if c in cols007]
            price_expr = "COALESCE(" + ",".join(fallback_cols) + ", 0)" if fallback_cols else "0"
            cur.execute(f"SELECT CAST({price_expr} AS float) AS P FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?", (product_guid,))
            r = cur.fetchone()
            price_cons = _q2(Decimal(str(getattr(r,'P', 0) or 0))) if r else _q2(Decimal('0'))

        # سعر الجهة (من TBL092) إن وُجدت جهة
        price_proj = None
        if project_guid:
            cur.execute("""
                SELECT TOP 1 CAST(ISNULL(NumberValue02, 0) AS float) AS P
                FROM dbo.TBL092 WITH (NOLOCK)
                WHERE AgentGuide = ? AND ItemGuide01 = ?
            """, (project_guid, product_guid))
            r = cur.fetchone()
            if r and getattr(r, 'P', None) is not None:
                price_proj = _q2(Decimal(str(r.P)))

        return (price_proj if price_proj is not None else price_cons, price_cons)

    except Exception as ex:
        logging.warning("get_price_for_project_or_enduser error: %s", ex)
        return _q2(Decimal('0')), _q2(Decimal('0'))

# ===== واجهة التبويب =====
def make_inquiries_tab(page: ft.Page, current_user: dict) -> ft.Control:
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Container(padding=16, content=ft.Text("تعذر الاتصال بقاعدة البيانات", color=ft.Colors.RED))

    # ----- (أ) استعلام مريض -----
    tf_patient = ft.TextField(label="ابحث عن مريض (اسم / هاتف / رقم قومي / رقم ملف)", width=520, text_align=ft.TextAlign.RIGHT)
    lv_patients = ft.ListView(height=220, padding=6, spacing=2, controls=[])
    sugg_patients = ft.Container(visible=False, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=8, bgcolor=ft.Colors.GREY_50, content=lv_patients)
    txt_patient_sel = ft.Text("—")

    def _on_patient_change(e):
        q = (tf_patient.value or "").strip()
        lv_patients.controls.clear()
        if len(q) < 2:
            sugg_patients.visible = False; page.update(); return
        try:
            rows = search_patients(cn, q, limit=40)
        except Exception as ex:
            logging.warning("search_patients error: %s", ex)
            rows = []
        for pat in rows[:60]:
            disp = f"{pat['Name']} | ملف: {pat['FileNo'] or '—'} | جوال: {pat['Mobile'] or '—'} | قومي: {pat['IDNumber'] or '—'}"
            lv_patients.controls.append(
                ft.ListTile(title=ft.Text(disp), on_click=lambda ev, p=pat: _pick_patient(p))
            )
        sugg_patients.visible = bool(lv_patients.controls)
        page.update()

    def _pick_patient(p):
        txt_patient_sel.value = f"المريض: {p['Name']} — ملف: {p['FileNo'] or '—'} — جوال: {p['Mobile'] or '—'} — قومي: {p['IDNumber'] or '—'}"
        tf_patient.value = p['Name']
        sugg_patients.visible = False
        page.update()

    tf_patient.on_change = _on_patient_change

    # ----- (ب) استعلام خدمة/صنف + تسعير -----
    # الجهة (Sponsor)
    tf_project = ft.TextField(label="الجهة (Sponsor) — ابحث بالاسم", width=380, text_align=ft.TextAlign.RIGHT)
    sugg_projects_lv = ft.ListView(height=160, padding=6, spacing=2, controls=[])
    sugg_projects = ft.Container(visible=False, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=8, bgcolor=ft.Colors.GREY_50, content=sugg_projects_lv)
    selected_project = {"guid": None, "name": ""}

    # الصنف/الخدمة
    tf_item = ft.TextField(label="الصنف/الخدمة — اسم/باركود/كود", width=520, text_align=ft.TextAlign.RIGHT)
    sugg_items_lv = ft.ListView(height=220, padding=6, spacing=2, controls=[])
    sugg_items = ft.Container(visible=False, border=ft.border.all(1, ft.Colors.GREY_300), border_radius=8, bgcolor=ft.Colors.GREY_50, content=sugg_items_lv)
    selected_item = {"guid": None, "name": ""}

    # النتائج
    txt_sel = ft.Text("—")
    txt_price_proj = ft.Text("—", weight=ft.FontWeight.BOLD)
    txt_price_cons = ft.Text("—")

    def _recalc_prices():
        if not selected_item["guid"]:
            txt_sel.value = "اختر صنف/خدمة أولًا"
            txt_price_proj.value = "—"
            txt_price_cons.value = "—"
        else:
            prj = selected_project["guid"]
            price, price_cons = get_price_for_project_or_enduser(cn, selected_item["guid"], prj)
            txt_sel.value = f"الصنف: {selected_item['name']}" + (f" | الجهة: {selected_project['name']}" if prj else " | (بدون جهة)")
            txt_price_proj.value = fmt_money(price)
            txt_price_cons.value = fmt_money(price_cons)
        page.update()

    # بحث جهة
    def on_project_change(e):
        q = (tf_project.value or "").strip()
        sugg_projects_lv.controls.clear()
        if len(q) < 2:
            sugg_projects.visible = False; page.update(); return
        rows = search_projects(cn, q, limit=30)
        for gid, name in rows:
            sugg_projects_lv.controls.append(ft.ListTile(title=ft.Text(name), on_click=lambda ev, g=gid, n=name: pick_project(g, n)))
        sugg_projects.visible = bool(rows); page.update()

    def pick_project(g, n):
        selected_project["guid"] = g
        selected_project["name"] = n
        tf_project.value = n
        sugg_projects.visible = False
        _recalc_prices()

    tf_project.on_change = on_project_change

    def clear_project(e):
        selected_project["guid"] = None
        selected_project["name"] = ""
        tf_project.value = ""
        _recalc_prices()

    # بحث صنف/خدمة
    def on_item_change(e):
        q = (tf_item.value or "").strip()
        sugg_items_lv.controls.clear()
        if not q:
            sugg_items.visible = False; page.update(); return
        exact = None
        if len(q) >= 4:
            try: exact = find_item_by_exact_code(cn, q)
            except Exception: exact = None
        rows = []
        try: rows = search_items(cn, q, limit=100)
        except Exception as ex: logging.warning("search_items error: %s", ex)
        if exact and exact not in rows:
            rows = [exact] + rows
        for gid, name in rows[:50]:
            sugg_items_lv.controls.append(ft.ListTile(title=ft.Text(name), on_click=lambda ev, g=gid, n=name: pick_item(g, n)))
        sugg_items.visible = bool(rows); page.update()

    def pick_item(g, n):
        selected_item["guid"] = g
        selected_item["name"] = n
        tf_item.value = n
        sugg_items.visible = False
        _recalc_prices()

    tf_item.on_change = on_item_change

    # كارت ملخص الأسعار
    summary_card = ft.Card(
        content=ft.Container(
            padding=12,
            content=ft.Column(spacing=8, controls=[
                ft.Text("النتيجة", size=16, weight=ft.FontWeight.BOLD),
                txt_sel,
                ft.Row(spacing=14, controls=[ft.Text("السعر حسب الجهة (Sponsor):", weight=ft.FontWeight.BOLD), txt_price_proj]),
                ft.Row(spacing=14, controls=[ft.Text("سعر المستهلك:", weight=ft.FontWeight.BOLD), txt_price_cons]),
            ])
        )
    )

    root = ft.Container(
        padding=14,
        content=ft.Column(spacing=12, controls=[
            ft.Text("استعلامات", size=18, weight=ft.FontWeight.BOLD),

            ft.Text("أولًا: استعلام عن مريض", size=14, weight=ft.FontWeight.BOLD),
            ft.Row(spacing=10, controls=[
                ft.Container(ft.Column([tf_patient, sugg_patients], spacing=6), expand=1),
            ]),
            ft.Container(padding=6, content=txt_patient_sel, bgcolor=ft.Colors.GREY_50, border_radius=8),

            ft.Divider(),

            ft.Text("ثانيًا: تسعير خدمة/صنف حسب الجهة", size=14, weight=ft.FontWeight.BOLD),
            ft.Row(spacing=10, controls=[
                ft.Container(ft.Column([ft.Text("الجهة (Sponsor)"), tf_project, sugg_projects], spacing=6), expand=1),
                ft.IconButton(icon=ft.Icons.CLEAR, tooltip="إلغاء الجهة", on_click=clear_project),
            ]),
            ft.Row(spacing=10, controls=[
                ft.Container(ft.Column([ft.Text("الصنف/الخدمة"), tf_item, sugg_items], spacing=6), expand=1),
            ]),
            ft.Divider(),
            summary_card
        ])
    )
    return root
