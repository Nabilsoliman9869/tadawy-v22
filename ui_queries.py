# ui_inquiries.py
# -*- coding: utf-8 -*-
import logging
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN

import flet as ft
from db_core import get_conn
from config import CONN_STR

# ---------- إعدادات عامة ----------
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"
def _q2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x or "0")).quantize(PRICE_Q, rounding=mode)
def fmt_money(x): return f"{_q2(Decimal(str(x))):.2f}"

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

# ---------- بحث الجهة (TBL049) ----------
def search_projects(cn, q, allowed_projects=None, limit=60):
    if not cn: return []
    where, params = ["1=1"], []
    if q:
        where.append("(ProjectName LIKE ? OR LatinName LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    if allowed_projects:
        toks = [t.strip() for t in (allowed_projects or []) if t and str(t).strip()]
        if toks:
            marks = ",".join("?" for _ in toks)
            where.append(f"(CAST(CardGuide AS nvarchar(36)) IN ({marks}))")
            params += toks
    sql = f"""
        SELECT TOP {int(limit)}
            CAST(CardGuide AS nvarchar(36)) AS Id,
            COALESCE(ProjectName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL049 WITH (NOLOCK)
        WHERE {" AND ".join(where)}
        ORDER BY N
    """
    cur = cn.cursor(); cur.execute(sql, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

# ---------- تسعير الصنف حسب الجهة ----------
def get_cash_price(cn, product_guid: str) -> Decimal:
    # TBL007.EndUserPrice أو أقرب عمود متاح
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col:
        return Decimal('0.00')
    cur = cn.cursor()
    if 'enduserprice' in cols:
        cur.execute(f"SELECT CAST(ISNULL({cols['enduserprice']},0) AS float) FROM dbo.TBL007 WITH(NOLOCK) WHERE {id_col} = ?", (product_guid,))
        r = cur.fetchone()
        return _q2(Decimal(str(r[0] if r else 0)))
    # fallback
    cand_cols = [c for c in ('WholePrice','AgentPrice','SalesPrice','UnitPrice','Price','EndUserPrice2','WholePrice2','AgentPrice2') if c.lower() in cols]
    if cand_cols:
        expr = "COALESCE(" + ",".join(cols[c.lower()] for c in cand_cols) + ",0)"
        cur.execute(f"SELECT CAST({expr} AS float) FROM dbo.TBL007 WITH(NOLOCK) WHERE {id_col} = ?", (product_guid,))
        r = cur.fetchone()
        return _q2(Decimal(str(r[0] if r else 0)))
    return Decimal('0.00')

def get_project_price(cn, product_guid: str, project_guid: str | None) -> Decimal | None:
    if not cn or not product_guid or not project_guid:
        return None
    cur = cn.cursor()
    cur.execute("""
        SELECT TOP 1 CAST(ISNULL(NumberValue02,0) AS float) AS P
        FROM dbo.TBL092 WITH (NOLOCK)
        WHERE AgentGuide = ? AND ItemGuide01 = ?
    """, (project_guid, product_guid))
    r = cur.fetchone()
    if not r:
        return None
    return _q2(Decimal(str(r[0])))

# ---------- بحث أصناف/خدمات (TBL007) ----------
def search_items(cn, query, limit=80):
    if not cn: return []
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return []

    # أسماء ممكنة للعرض
    name_candidates = ('productname','statementname','itemname','arabicname','latinname','engname','name','arname')
    name_cols = [cols[c] for c in cols.keys() if c in name_candidates]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"

    # باركود/أكواد
    bc_candidates = ('barcode','barcode1','barcode2','barcode3','cardcode','code','itemcode','productcode')
    bc_cols = [cols[c] for c in cols.keys() if c in bc_candidates]

    where, params = "1=1", []
    likes_cols = (name_cols or []) + (bc_cols or [])
    if query and likes_cols:
        like = " OR ".join([f"{c} LIKE ?" for c in likes_cols])
        where = f"({like})"
        params = [f"%{query}%"] * len(likes_cols)

    sql = f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS ProductGuide,
            {name_expr} AS ItemName
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
        ORDER BY ItemName
    """
    cur = cn.cursor(); cur.execute(sql, params)
    return [(str(r.ProductGuide), str(getattr(r,'ItemName','') or '')) for r in cur.fetchall()]

# ---------- بحث المرضى (TBL016) ----------
def search_patients(cn, q, limit=60):
    if not cn: return []
    cols = _table_cols(cn, 'TBL016')
    id_col   = _pick(cols,'CardGuide','ID','Guid','GUID')
    name_col = _pick(cols,'AgentName','ArabicName','LatinName','Name','ArName','EngName') or id_col
    mobile   = _pick(cols,'Mobile','Phone','Phone1','Phone2')
    idnum    = _pick(cols,'IDNumber','NationalID','CivilID')
    file_no  = _pick(cols,'CardNumber','FileNo','FileNumber')

    disp = "COALESCE(" + ",".join([c for c in [name_col, file_no] if c]) + f", CAST({id_col} AS nvarchar(36)))"

    where, params = ["1=1"], []
    if q:
        needles = []
        for c in [name_col, mobile, idnum, file_no]:
            if c: needles.append(f"{c} LIKE ?")
        if needles:
            where.append("(" + " OR ".join(needles) + ")")
            params += [f"%{q}%"] * len(needles)

    sql = f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS Id,
            {disp} AS N,
            {file_no if file_no else 'NULL'} AS FileNo,
            {mobile if mobile else 'NULL'} AS Mobile,
            {idnum  if idnum  else 'NULL'} AS IDNumber
        FROM dbo.TBL016 WITH (NOLOCK)
        WHERE {" AND ".join(where)}
        ORDER BY N
    """
    cur = cn.cursor(); cur.execute(sql, params)
    out = []
    for r in cur.fetchall():
        out.append({
            "Id": str(r.Id),
            "Name": str(getattr(r,'N','') or ''),
            "FileNo": str(getattr(r,'FileNo','') or ''),
            "Mobile": str(getattr(r,'Mobile','') or ''),
            "IDNumber": str(getattr(r,'IDNumber','') or ''),
        })
    return out

# ---------- UI ----------
def make_inquiries_tab(page: ft.Page, current_user: dict) -> ft.Control:
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Container(padding=14, content=ft.Text("لا يمكن الاتصال بقاعدة البيانات.", color=ft.Colors.RED))

    # ===== قسم: استعلام مريض =====
    patient_q = ft.TextField(label="ابحث عن مريض (اسم / موبايل / رقم قومي / رقم ملف)", width=520, text_align=ft.TextAlign.RIGHT)
    patient_list = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الاسم")),
            ft.DataColumn(ft.Text("رقم الملف")),
            ft.DataColumn(ft.Text("الموبايل")),
            ft.DataColumn(ft.Text("الرقم القومي")),
        ],
        rows=[], column_spacing=12
    )

    def do_patient_search(e=None):
        q = (patient_q.value or "").strip()
        rows = search_patients(cn, q, limit=80)
        patient_list.rows.clear()
        if not rows:
            patient_list.rows.append(ft.DataRow(cells=[ft.DataCell(ft.Text("لا نتائج"))] + [ft.DataCell(ft.Text(""))]*3))
        else:
            for r in rows:
                patient_list.rows.append(
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text(r["Name"])),
                        ft.DataCell(ft.Text(r["FileNo"])),
                        ft.DataCell(ft.Text(r["Mobile"])),
                        ft.DataCell(ft.Text(r["IDNumber"])),
                    ])
                )
        page.update()

    patient_q.on_change = lambda e: (len((patient_q.value or "").strip()) >= 2 and do_patient_search())
    patient_q.on_submit = do_patient_search

    # ===== قسم: استعلام صنف/خدمة مع سعر الجهة =====
    project_field = ft.TextField(label="(اختياري) ابحث عن جهة راعية لعرض سعرها", width=420, text_align=ft.TextAlign.RIGHT)
    project_suggest = ft.Container(visible=False,
                                   border=ft.border.all(1, ft.Colors.GREY_300),
                                   border_radius=6, bgcolor=ft.Colors.GREY_100,
                                   content=ft.ListView(height=140, spacing=2, padding=6, controls=[]))
    selected_project = {"id": None, "name": None}

    def on_project_change(e=None):
        q = (project_field.value or "").strip()
        lv: ft.ListView = project_suggest.content
        lv.controls.clear()
        if len(q) < 1:
            project_suggest.visible = False; page.update(); return
        rows = search_projects(cn, q, allowed_projects=None, limit=30)
        for gid, name in rows[:12]:
            lv.controls.append(
                ft.ListTile(
                    title=ft.Text(name),
                    on_click=lambda ev, g=gid, n=name: select_project(g, n)
                )
            )
        project_suggest.visible = bool(lv.controls)
        page.update()

    def select_project(gid, name):
        selected_project["id"] = gid
        selected_project["name"] = name
        project_field.value = name
        project_suggest.visible = False
        page.update()
        # إعادة حساب الأسعار إن كانت نتائج أصناف معروضة
        if items_table.rows:
            recalc_items_prices()

    project_field.on_change = on_project_change
    project_field.on_submit = on_project_change

    item_q = ft.TextField(label="ابحث عن صنف / خدمة (اسم/باركود/كود)", width=520, text_align=ft.TextAlign.RIGHT)
    items_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف/الخدمة")),
            ft.DataColumn(ft.Text("سعر نقدي"), numeric=True),
            ft.DataColumn(ft.Text("سعر الجهة"), numeric=True),
            ft.DataColumn(ft.Text("المصدر")),  # نقدي/جهة/— 
        ],
        rows=[], column_spacing=16
    )
    cached_items = []  # [(guid, name)]

    def do_items_search(e=None):
        q = (item_q.value or "").strip()
        items_table.rows.clear()
        if len(q) < 1:
            page.update(); return
        data = search_items(cn, q, limit=120)
        # خزّن لتسريع إعادة التسعير عند تغيير الجهة
        cached_items.clear()
        cached_items.extend(data[:80])

        for guid, name in cached_items:
            cash = get_cash_price(cn, guid)
            proj = get_project_price(cn, guid, selected_project["id"])
            src  = "سعر نقدي" if proj is None else "سعر الجهة"
            price_disp = proj if proj is not None else cash
            items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(name)),
                    ft.DataCell(ft.Text(fmt_money(cash))),
                    ft.DataCell(ft.Text(fmt_money(price_disp))),
                    ft.DataCell(ft.Text(src)),
                ])
            )
        page.update()

    def recalc_items_prices():
        # يُعاد حساب عمود "سعر الجهة" والمصدر فقط
        rows = []
        for guid, name in cached_items:
            cash = get_cash_price(cn, guid)
            proj = get_project_price(cn, guid, selected_project["id"])
            src  = "سعر نقدي" if proj is None else "سعر الجهة"
            price_disp = proj if proj is not None else cash
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(name)),
                    ft.DataCell(ft.Text(fmt_money(cash))),
                    ft.DataCell(ft.Text(fmt_money(price_disp))),
                    ft.DataCell(ft.Text(src)),
                ])
            )
        items_table.rows = rows
        page.update()

    item_q.on_change = lambda e: (len((item_q.value or "").strip()) >= 2 and do_items_search())
    item_q.on_submit = do_items_search

    # ===== التخطيط العام =====
    return ft.Container(
        padding=14,
        content=ft.Column(spacing=14, controls=[
            ft.Text("استعلامات", size=18, weight=ft.FontWeight.BOLD),
            ft.Container(
                border=ft.border.all(1, ft.Colors.GREY_300), border_radius=8, padding=10,
                content=ft.Column(spacing=8, controls=[
                    ft.Text("استعلام مريض", weight=ft.FontWeight.BOLD),
                    ft.Row([patient_q], alignment=ft.MainAxisAlignment.START),
                    ft.Container(content=patient_list, height=220),
                ])
            ),
            ft.Container(
                border=ft.border.all(1, ft.Colors.GREY_300), border_radius=8, padding=10,
                content=ft.Column(spacing=8, controls=[
                    ft.Text("استعلام صنف/خدمة مع سعر الجهة", weight=ft.FontWeight.BOLD),
                    ft.Column([
                        ft.Row([project_field], alignment=ft.MainAxisAlignment.START),
                        project_suggest,
                    ], spacing=4),
                    ft.Row([item_q], alignment=ft.MainAxisAlignment.START),
                    ft.Container(content=items_table, height=300),
                ])
            ),
        ])
    )
