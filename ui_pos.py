# -*- coding: utf-8 -*-
"""
ui_pos.py — POS (TBL022/023) مستقل عن صرف/مرتجع
- تسجيل دخول (يُفترض إن المستخدم داخل أصلاً في main ويتمرر current_user)
- سحب الصلاحيات من TBL125 (مجموعات الأصناف/المتعاملين/المخازن/المشاريع/مراكز الكلفة)
- سحب أنماط البيع المسموحة للمستخدم من TBL020 (عبر TBL125.Bill_kind)
- بحث متعامل ذكي من TBL016
- بحث أصناف ذكي + مطابقة دقيقة باركود/كود من TBL007
- تسعير ديناميكي حسب TBL020.PriceType/2 -> TBL017 -> TBL007
- حفظ في TBL022 (رأس) وTBL023 (سطور)
"""

import uuid
import logging
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from datetime import datetime

import flet as ft

from db_core import get_conn
from config import CONN_STR

# ---------------- Colors & helpers ----------------
COLORS = {
    "BLUE":   "#1976d2",
    "GREEN":  "#2e7d32",
    "RED":    "#d32f2f",
    "ORANGE": "#ef6c00",
    "PURPLE": "#6a1b9a",
    "TEAL":   "#00897b",
    "WHITE":  "#ffffff",
    "GREY":   "#f3f4f6",
    "BORDER": "#e0e0e0",
    "TEXT":   "#222222",
    "WARN":   "#ffb300",
    "OK":     "#2e7d32",
    "ERR":    "#c62828",
    "INFO":   "#1976d2",
}
ACCENT_PALETTE = [COLORS["BLUE"], COLORS["GREEN"], COLORS["ORANGE"], COLORS["PURPLE"], COLORS["TEAL"], COLORS["RED"]]

def ICON(name: str):
    try:
        return getattr(ft.Icons, name)
    except Exception:
        return name.lower()

# --------- pricing ---------
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"  # أو "INVOICE_BANKERS"
def _quantize2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x)).quantize(PRICE_Q, rounding=mode)
def _fmt_money(x): return f"{_quantize2(Decimal(str(x))):.2f}"

# ---------------- DB helpers ----------------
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

def _clean_ids(seq):
    return [str(x).strip() for x in (seq or []) if x and str(x).strip().upper() not in ("", "NONE", "NULL")]

def _split_ids(value: str):
    if not value: return []
    txt = str(value)
    for sep in [';', ' ', '\n', '\t']: txt = txt.replace(sep, ',')
    return [p.strip() for p in txt.split(',') if p.strip()]

# ---------------- ACL & lookups ----------------
def fetch_acl(cn, user_guide):
    """يرجع قوائم: BillKinds / ItemGroups / AgentGroups / StoreGroups / Projects / CostCenters"""
    if not cn: 
        return {"BillKinds": [], "ItemGroups": [], "AgentGroups": [], "StoreGroups": [], "Projects": [], "CostCenters": []}
    cur = cn.cursor()
    cur.execute("""
        SELECT Item_Group, Bill_kind, AGENT_GROUP, STORE_GROUP, Pojects, CostCenters
        FROM dbo.TBL125 WHERE MainGuide = ?
    """, (user_guide,))
    rows = cur.fetchall()
    acl = {k:set() for k in ("BillKinds","ItemGroups","AgentGroups","StoreGroups","Projects","CostCenters")}
    for r in rows:
        if getattr(r,"Bill_kind",None):  acl["BillKinds"].add(str(r.Bill_kind))
        if getattr(r,"Item_Group",None): acl["ItemGroups"].add(str(r.Item_Group))
        if getattr(r,"AGENT_GROUP",None):acl["AgentGroups"].add(str(r.AGENT_GROUP))
        for tok in _split_ids(getattr(r,"STORE_GROUP",None)): acl["StoreGroups"].add(tok)
        for pid in _split_ids(getattr(r,"Pojects",None)):    acl["Projects"].add(pid)
        for cid in _split_ids(getattr(r,"CostCenters",None)):acl["CostCenters"].add(cid)
    return {k:list(v) for k,v in acl.items()}

def fetch_user_billtypes(cn, user_guide):
    """الأنماط المسموحة للمستخدم عبر TBL125.Bill_kind"""
    if not cn: return []
    cur = cn.cursor()
    cur.execute("""
        SELECT DISTINCT t.CardGuide, t.InvoiceName,
               t.DefaultStore, t.DefaultCurrency, t.DefaultGroup, t.AgentsGroup,
               t.PriceType, t.PriceType2
        FROM dbo.TBL020 t 
        JOIN dbo.TBL125 a ON a.Bill_kind = t.CardGuide
        WHERE a.MainGuide = ?
        ORDER BY t.InvoiceName
    """, (user_guide,))
    return cur.fetchall()

def get_billtype_meta(cn, billtype_guid):
    if not cn: return None
    cur = cn.cursor()
    cur.execute("""
        SELECT CardGuide, InvoiceName, DefaultStore, DefaultCurrency, DefaultGroup, AgentsGroup,
               PriceType, PriceType2
        FROM dbo.TBL020 WITH (NOLOCK) WHERE CardGuide = ?
    """, (billtype_guid,))
    return cur.fetchone()

def fetch_projects_names(cn, allowed_projects=None):
    if not cn: return []
    id_col, name_col = "CardGuide", "ProjectName"
    where, params = "", []
    if allowed_projects is not None:
        tokens = _clean_ids(allowed_projects)
        if not tokens: return []
        marks = ",".join("?" for _ in tokens)
        where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
        params = tokens + tokens
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N
        FROM dbo.TBL049 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def fetch_costcenters_names(cn, allowed_cc=None):
    if not cn: return []
    id_col, name_col = "CardGuide", "CostCenter"
    where, params = "", []
    if allowed_cc is not None:
        tokens = _clean_ids(allowed_cc)
        if not tokens: return []
        marks = ",".join("?" for _ in tokens)
        where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
        params = tokens + tokens
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N
        FROM dbo.TBL005 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def fetch_stores(cn, allowed_stores=None):
    if not cn: return []
    cols = _table_cols(cn, 'TBL008')
    id_col = _pick(cols,'CardGuide','ID','Guid','GUID')
    if not id_col: return []
    name_candidates = ['WarehouseName','LatinName','ArabicName','Name','ArName','EngName']
    name_cols = [cols[c.lower()] for c in name_candidates if c.lower() in cols]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    where, params = "", []
    if allowed_stores is not None:
        tokens = _clean_ids(allowed_stores)
        if tokens:
            marks = ",".join("?" for _ in tokens)
            conditions = [f"{id_col} IN ({marks})"]; params.extend(tokens)
            for nc in name_cols:
                conditions.append(f"{nc} IN ({marks})"); params.extend(tokens)
            where = "WHERE (" + " OR ".join(conditions) + ")"
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_expr} AS N
        FROM dbo.TBL008 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def fetch_currencies(cn):
    if not cn: return []
    cur = cn.cursor()
    cur.execute("""
        SELECT CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(CurrencyName,LatinName,CurrencyShortcut,CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL001 WITH (NOLOCK) ORDER BY N
    """)
    return [(str(r.Id), str(r.N or '')) for r in cur.fetchall()]

def fetch_parties_by_group(cn, agent_groups):
    if not cn: return []
    where, params = "", []
    if agent_groups:
        marks = ",".join("?" for _ in agent_groups)
        where = f"WHERE MainGroupGuide IN ({marks})"; params = agent_groups
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 400 CAST(CardGuide AS nvarchar(36)) AS Id,
               COALESCE(AgentName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
        FROM dbo.TBL016 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(r.N or '')) for r in cur.fetchall()]

# ---------------- Items: pricing & search ----------------
def resolve_price_columns(cn, billtype_guid):
    if not billtype_guid: return []
    cur = cn.cursor()
    cur.execute("SELECT PriceType, PriceType2 FROM dbo.TBL020 WITH (NOLOCK) WHERE CardGuide = ?", (billtype_guid,))
    row = cur.fetchone()
    type_values = []
    for v in (getattr(row, 'PriceType', None), getattr(row, 'PriceType2', None)) if row else []:
        try:
            if v is not None: type_values.append(int(v))
        except: pass
    price_columns = []
    if type_values:
        marks = ",".join("?" for _ in type_values)
        cur.execute(f"""
            SELECT PriceColumnName 
            FROM dbo.TBL017 WITH (NOLOCK) 
            WHERE PriceOrder IN ({marks}) ORDER BY PriceOrder
        """, type_values)
        price_columns = [str(r.PriceColumnName).strip() for r in cur.fetchall() if getattr(r,'PriceColumnName',None)]
    cols007 = _table_cols(cn, 'TBL007')
    valid = [cols007[c.lower()] for c in price_columns if c and c.lower() in cols007]
    if not valid:
        for cand in ('EndUserPrice','AgentPrice','WholePrice','EndUserPrice2','WholePrice2','AgentPrice2','SalesPrice','UnitPrice','Price'):
            if cand.lower() in cols007: valid.append(cols007[cand.lower()])
    # unique order
    seen=set(); out=[]
    for c in valid:
        if c not in seen: out.append(c); seen.add(c)
    return out

def get_price_for_product(cn, product_guid, billtype_guid):
    cols = resolve_price_columns(cn, billtype_guid)
    cols007 = _table_cols(cn, 'TBL007')
    id_col = _pick(cols007, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return Decimal('0.00')
    price_expr = ("COALESCE(" + ", ".join(cols) + ", 0)") if cols else ("COALESCE(" + (cols007.get('enduserprice') or '0') + ",0)" if 'enduserprice' in cols007 else "0")
    sql = f"SELECT CAST({price_expr} AS float) AS P FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?"
    cur = cn.cursor(); cur.execute(sql, (product_guid,))
    r = cur.fetchone()
    return _quantize2(Decimal(str(getattr(r,'P',0) or 0))) if r else Decimal('0.00')

def search_items(cn, query, item_groups=None, limit=50, billtype_guid=None):
    if not cn: return []
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols,'CardGuide','ProductID','ID','Guid')
    if not id_col: return []
    # dynamic name/barcode cols
    name_candidates = ('productname','itemname','displayname','arabicname','latinname','engname','name','arname',
                       'tradename','scientificname','genericname','shortname','productname001','item','name1','cardname')
    bc_candidates   = ('barcode','barcode1','barcode2','bar_code','code','cardcode','itemcode','productcode')
    name_cols = [cols[k] for k in cols.keys() if k in name_candidates]
    bc_cols   = [cols[k] for k in cols.keys() if k in bc_candidates]
    group_col = _pick(cols, 'GroupGuid','GroupGUID','GroupGuide','MainGroupGuide','MainGroupGUID','GroupID')
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    bc_expr   = "COALESCE(" + ",".join(bc_cols) + f", CAST({id_col} AS nvarchar(36)))" if bc_cols else f"CAST({id_col} AS nvarchar(36))"

    like_cols = (name_cols or []) + (bc_cols or [])
    where, params = "1=1", []
    q = (query or "").strip()
    if q and like_cols:
        like_expr = " OR ".join([f"{c} LIKE ?" for c in like_cols])
        where = f"({like_expr})"; params = [f"%{q}%"] * len(like_cols)
    ig = _clean_ids(item_groups)
    if ig and group_col:
        marks = ",".join("?" for _ in ig)
        where += f" AND {group_col} IN ({marks})"
        params.extend(ig)

    price_cols = resolve_price_columns(cn, billtype_guid)
    price_alias = "COALESCE(" + ", ".join(price_cols) + ", 0) AS PriceResolved" if price_cols else None
    select_price = f", {price_alias}" if price_alias else ""
    sql = f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS ProductGuide,
            {name_expr} AS N,
            {bc_expr}   AS BC
            {select_price}
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
        ORDER BY N
    """
    cur = cn.cursor(); cur.execute(sql, params)
    out = []
    for r in cur.fetchall():
        nm = str(getattr(r,'N','') or '')
        bc = str(getattr(r,'BC','') or '')
        disp = nm if (not bc) or (bc.strip().lower()==nm.strip().lower()) else f"{nm} [{bc}]"
        if price_alias:
            price = _quantize2(Decimal(str(getattr(r,'PriceResolved',0) or 0)))
        else:
            price = get_price_for_product(cn, str(r.ProductGuide), billtype_guid)
        out.append((str(r.ProductGuide), disp, price))
    return out

def find_product_by_code_or_barcode(cn, key, item_groups=None):
    if not cn: return None
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return None
    name_cols = [c for c in [
        _pick(cols,'ProductName'), _pick(cols,'LatinName'), _pick(cols,'StatementName'),
        _pick(cols,'ArabicName'), _pick(cols,'Name'), _pick(cols,'EngName'),
    ] if c] or [f"CAST({id_col} AS nvarchar(36))"]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))"
    eq_cols = [c for c in [
        _pick(cols,'Barcode'), _pick(cols,'Barcode1'), _pick(cols,'Barcode2'),
        _pick(cols,'Barcode3'), _pick(cols,'CardCode'), _pick(cols,'Code'), _pick(cols,'ItemCode')
    ] if c]
    if not eq_cols: return None
    where = "(" + " OR ".join([f"{c} = ?" for c in eq_cols]) + ")"
    params = [key for _ in eq_cols]
    group_col = _pick(cols, 'GroupGuid','GroupGUID','GroupGuide','MainGroupGuide','MainGroupGUID','GroupID')
    ig = _clean_ids(item_groups)
    if ig and group_col:
        marks = ",".join("?" for _ in ig)
        where += f" AND {group_col} IN ({marks})"
        params.extend(ig)
    sql = f"""
        SELECT TOP 1 CAST({id_col} AS nvarchar(36)) AS ProductGuide, {name_expr} AS N
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
    """
    cur = cn.cursor(); cur.execute(sql, params)
    r = cur.fetchone()
    return (str(r.ProductGuide), str(getattr(r,'N', str(r.ProductGuide)))) if r else None

# ---------------- Bill numbering ----------------
def _reserve_bill_number(cur, billtype_guid):
    # Sequence إن وجد
    try:
        cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
        return cur.fetchone()[0]
    except:
        # fallback لكل نمط على حدة
        cur.execute("""
            SELECT ISNULL(MAX(BillNumber),0)+1 
            FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK) 
            WHERE MainGuide = ?
        """, (billtype_guid,))
        return cur.fetchone()[0]

# ---------------- UI ----------------
def _dropdown_options(the_map: dict[str, str]):
    return [ft.dropdown.Option(text=v, key=k) for k, v in the_map.items()]

def make_pos_tab(page: ft.Page, current_user: dict) -> ft.Control:
    """
    تبويب نقاط البيع POS (مستقل عن صرف/مرتجع)
    current_user: dict يحتوي على "UsGuide" و "UserName" إلخ
    """
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Container(
            padding=16,
            content=ft.Column([
                ft.Text("خطأ اتصال بقاعدة البيانات", size=20, weight=ft.FontWeight.BOLD, color=COLORS["ERR"]),
                ft.Text("تأكد من إعدادات الاتصال في config.CONN_STR."),
            ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        )

    user_guide = str(current_user.get("UsGuide") or "").strip()
    # ACL & refs
    acl = fetch_acl(cn, user_guide)
    item_groups   = acl.get("ItemGroups") or []
    agent_groups  = acl.get("AgentGroups") or []
    store_groups  = acl.get("StoreGroups") or []
    project_ids   = acl.get("Projects") or []
    costcenter_ids= acl.get("CostCenters") or []

    billtypes = fetch_user_billtypes(cn, user_guide)
    if not billtypes:
        return ft.Container(
            padding=16,
            content=ft.Column([
                ft.Text("لا توجد أنماط POS مفعّلة لهذا المستخدم.", size=18, weight=ft.FontWeight.BOLD),
            ])
        )

    bill_tab_ids  = [str(bt.CardGuide) for bt in billtypes]
    bill_meta_map = {str(bt.CardGuide): bt for bt in billtypes}

    store_map = dict(fetch_stores(cn, store_groups))
    curr_map  = dict(fetch_currencies(cn))
    # parties/projects/cc تُفلتر لاحقاً حسب النمط المختار
    proj_map_all = dict(fetch_projects_names(cn, project_ids))
    cc_map_all   = dict(fetch_costcenters_names(cn, costcenter_ids))

    # ------------- State (بدون nonlocal) -------------
    state = {
        "current_billtype": bill_tab_ids[0],
        "accent_color": ACCENT_PALETTE[0],
        "invoice_items": [],              # [{name, qty, price, total, guid}]
        "total_amount": Decimal('0.00'),
        "item_groups_active": item_groups or None,
        "agent_groups_active": agent_groups or None,
        "search_data_cache": [],          # [(guid, name, price)]
        "search_selected": set(),         # {guid,...}
        "party_guid": None,
        "project_guid": None,
        "cc_guid": None,
    }

    # ------------- Controls -------------
    tabs_list = [ft.Tab(text=bt.InvoiceName) for bt in billtypes]
    bill_tabs = ft.Tabs(tabs=tabs_list, selected_index=0)

    accent_bar = ft.Container(height=4, bgcolor=state["accent_color"], border_radius=2, expand=True)
    billtype_title = ft.Text("—", size=22, weight=ft.FontWeight.BOLD, color=state["accent_color"])

    # Party search
    party_field = ft.TextField(
        label="ابحث عن المتعامل (اسم/رقم بطاقة)", width=420,
        on_change=lambda e: on_party_search(), on_submit=lambda e: on_party_submit()
    )
    party_suggestions_lv = ft.ListView(controls=[], height=160, spacing=2, padding=6)
    party_suggestions = ft.Container(
        visible=False, content=party_suggestions_lv,
        border=ft.border.all(1, COLORS["BORDER"]), border_radius=6, bgcolor=COLORS["GREY"]
    )

    store_dropdown    = ft.Dropdown(label="المخزن",  options=_dropdown_options(store_map), width=220)
    currency_dropdown = ft.Dropdown(label="العملة",  options=_dropdown_options(curr_map), width=160)
    project_dropdown  = ft.Dropdown(label="المشروع", options=_dropdown_options(proj_map_all), width=300,
                                    on_change=lambda e: state.update({"project_guid": project_dropdown.value}))
    costcenter_dropdown=ft.Dropdown(label="مركز الكلفة", options=_dropdown_options(cc_map_all), width=240,
                                    on_change=lambda e: state.update({"cc_guid": costcenter_dropdown.value}))
    notes_field       = ft.TextField(label="ملاحظة", width=320, multiline=True, min_lines=1, max_lines=3)

    # Item search
    item_search_field = ft.TextField(
        label="ابحث بالصنف أو الباركود", width=600,
        on_change=lambda e: on_item_search_change(),
        on_submit=lambda e: on_item_search_submit()
    )
    results_panel_list = ft.ListView(height=220, spacing=4, padding=8, controls=[])
    results_panel = ft.Container(visible=False, content=results_panel_list, bgcolor=COLORS["GREY"],
                                 border=ft.border.all(1, COLORS["BORDER"]), border_radius=8)
    add_selected_btn = ft.ElevatedButton(text="إضافة المحدد", icon=ICON("ADD"),
                                         on_click=lambda e: add_selected_results())

    # Items table
    items_table = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("الكمية"), numeric=True),
            ft.DataColumn(ft.Text("السعر"), numeric=True),
            ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
            ft.DataColumn(ft.Text("إجراءات")),
        ],
        rows=[],
    )

    # Barcode add
    barcode_field = ft.TextField(label="أدخل الباركود/الكود ثم Enter", width=300,
                                 on_submit=lambda e: add_by_barcode())
    barcode_btn = ft.ElevatedButton(text="إضافة بالباركود", icon=ICON("QR_CODE_SCANNER"),
                                    on_click=lambda e: add_by_barcode())

    # Footer actions
    total_text = ft.Text("0.00", size=18, weight=ft.FontWeight.BOLD)
    test_btn = ft.ElevatedButton(text="تجربة (Rollback)", on_click=lambda e: save_invoice(False))
    save_btn = ft.ElevatedButton(
        text="حفظ (Commit)", icon=ICON("SAVE"),
        on_click=lambda e: save_invoice(True),
        style=ft.ButtonStyle(color=COLORS["WHITE"], bgcolor=COLORS["GREEN"])
    )

    status_icon = ft.Icon(name=ICON("INFO"), color=COLORS["INFO"], size=18)
    status_text = ft.Text("جاهز.", size=14, color=COLORS["TEXT"])
    status_bar = ft.Container(
        bgcolor=COLORS["GREY"], padding=8, border=ft.border.only(top=ft.BorderSide(1, COLORS["BORDER"])),
        content=ft.Row([status_icon, status_text], spacing=8)
    )

    # ------------- UI tree -------------
    root = ft.Container(
        padding=16,
        content=ft.Column(spacing=10, controls=[
            ft.Row([bill_tabs, billtype_title], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            accent_bar,
            ft.Divider(),

            ft.ResponsiveRow([
                ft.Container(ft.Column([ft.Text("المتعامل"), party_field, party_suggestions], spacing=6), col=6),
                ft.Container(ft.Column([ft.Text("المخزن"),   store_dropdown], spacing=6), col=3),
                ft.Container(ft.Column([ft.Text("العملة"),   currency_dropdown], spacing=6), col=3),
            ], run_spacing=10),

            ft.ResponsiveRow([
                ft.Container(ft.Column([ft.Text("المشروع"),      project_dropdown], spacing=6), col=6),
                ft.Container(ft.Column([ft.Text("مركز الكلفة"),  costcenter_dropdown], spacing=6), col=3),
                ft.Container(ft.Column([ft.Text("ملاحظة"),       notes_field], spacing=6), col=3),
            ], run_spacing=10),

            ft.Divider(),

            ft.Row([item_search_field], alignment=ft.MainAxisAlignment.START),
            results_panel,
            ft.Row([barcode_field, barcode_btn, add_selected_btn], wrap=True, spacing=10),

            ft.Divider(),

            ft.Text("عناصر الفاتورة", size=16, weight=ft.FontWeight.BOLD),
            ft.Container(content=items_table, border=ft.border.all(1, COLORS["BORDER"]), border_radius=8, padding=8, height=360),

            ft.Divider(),

            ft.Row([
                ft.Row([ft.Text("الإجمالي الصافي:", size=16), total_text]),
                ft.Row([test_btn, save_btn], spacing=10)
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),

            status_bar,
        ])
    )

    # ------------- helpers (UI) -------------
    def set_status(msg: str, level: str = "info"):
        color = COLORS["INFO"]; icon = ICON("INFO")
        if level == "ok":    color, icon = COLORS["OK"],   ICON("CHECK_CIRCLE")
        if level == "warn":  color, icon = COLORS["WARN"], ICON("WARNING")
        if level == "err":   color, icon = COLORS["ERR"],  ICON("ERROR")
        status_icon.name  = icon
        status_icon.color = color
        status_text.value = str(msg)
        page.update()

    def drop_opts(the_map: dict[str, str]): return _dropdown_options(the_map)

    # ------------- Billtype switch -------------
    def switch_billtype(new_guid: str):
        if new_guid not in bill_tab_ids:
            return
        state["current_billtype"] = new_guid
        idx = bill_tab_ids.index(new_guid)
        state["accent_color"] = ACCENT_PALETTE[idx % len(ACCENT_PALETTE)]
        accent_bar.bgcolor = state["accent_color"]
        billtype_title.color = state["accent_color"]

        meta = bill_meta_map.get(new_guid)
        if meta:
            billtype_title.value = str(meta.InvoiceName)
            # agents for search:
            ag = getattr(meta, "AgentsGroup", None)
            state["agent_groups_active"] = _clean_ids([str(ag)]) if ag else (agent_groups or None)
            # item groups (افتراضي للنمط)
            dg = getattr(meta, "DefaultGroup", None)
            state["item_groups_active"] = _clean_ids([str(dg)]) if dg else (item_groups or None)
            # default store/currency
            try:
                if getattr(meta,"DefaultStore",None):
                    store_id = str(meta.DefaultStore)
                    for opt in store_dropdown.options:
                        if opt.key == store_id:
                            store_dropdown.value = opt.key; break
                if getattr(meta,"DefaultCurrency",None):
                    cur_id = str(meta.DefaultCurrency)
                    for opt in currency_dropdown.options:
                        if opt.key == cur_id:
                            currency_dropdown.value = opt.key; break
            except: pass

        page.update()
        set_status(f"تم تغيير النمط إلى: {billtype_title.value}", "ok")

    def on_bill_tab_change(e):
        new_index = bill_tabs.selected_index or 0
        new_guid = bill_tab_ids[new_index]
        # تحذير لو فيه بيانات
        if state["invoice_items"] or (party_field.value or "").strip() or (notes_field.value or "").strip():
            def confirm(_):
                dlg.open = False; page.update()
                # clear
                state["invoice_items"].clear()
                rebuild_items_table()
                recalc_total()
                party_field.value = ""; state["party_guid"] = None
                project_dropdown.value = None; state["project_guid"] = None
                costcenter_dropdown.value = None; state["cc_guid"] = None
                notes_field.value = ""
                item_search_field.value = ""
                results_panel.visible = False; results_panel_list.controls.clear()
                page.update()
                set_status("تم تصفير مدخلات النمط الحالي.", "info")
                switch_billtype(new_guid)

            def cancel(_):
                dlg.open = False; page.update()
                # ارجع للتبويب القديم
                if state["current_billtype"] in bill_tab_ids:
                    bill_tabs.selected_index = bill_tab_ids.index(state["current_billtype"])
                    page.update()
                set_status("تم إلغاء الانتقال.", "warn")

            dlg = ft.AlertDialog(
                modal=True, title=ft.Text("تحذير"),
                content=ft.Text("بالانتقال إلى نمط آخر سيتم تصفير المدخلات الحالية. هل أنت متأكد؟"),
                actions=[ft.TextButton("موافق", on_click=confirm), ft.TextButton("إلغاء", on_click=cancel)],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            page.dialog = dlg; dlg.open = True; page.update()
        else:
            switch_billtype(new_guid)

    bill_tabs.on_change = on_bill_tab_change
    switch_billtype(state["current_billtype"])

    # ------------- Party search -------------
    def active_agent_groups_for_search():
        meta = bill_meta_map.get(state["current_billtype"])
        if meta and getattr(meta, 'AgentsGroup', None):
            return [str(meta.AgentsGroup)]
        return list(agent_groups) if agent_groups else None

    def on_party_search():
        query = (party_field.value or "").strip()
        party_suggestions_lv.controls.clear()
        if len(query) < 2:
            party_suggestions.visible = False
            page.update(); return
        try:
            groups = active_agent_groups_for_search()
            rows = _search_parties(query, groups, limit=60)
        except Exception as ex:
            set_status(f"فشل بحث المتعاملين: {ex}", "err")
            return
        for gid, display, name_only in rows[:12]:
            party_suggestions_lv.controls.append(
                ft.ListTile(title=ft.Text(display), on_click=lambda ev, g=gid, n=name_only: _select_party(g, n))
            )
        party_suggestions.visible = bool(party_suggestions_lv.controls)
        page.update()

    def on_party_submit():
        lv = party_suggestions_lv
        if lv.controls:
            # حاول نجيب أول نتيجة بنفس الاستعلام
            try:
                groups = active_agent_groups_for_search()
                rows = _search_parties(party_field.value.strip(), groups, limit=1)
                if rows:
                    gid, _, name_only = rows[0]
                    _select_party(gid, name_only)
                    return
            except: pass
        set_status("اختر متعاملاً من القائمة بالضغط عليه أو Enter بعد ظهور النتائج.", "warn")

    def _select_party(guid, name):
        state["party_guid"] = guid
        party_field.value = str(name)
        party_suggestions.visible = False
        page.update()
        set_status("تم تحديد المتعامل.", "ok")

    def _search_parties(query, agent_groups=None, limit=40):
        cols = _table_cols(cn, 'TBL016')
        id_col = _pick(cols, 'CardGuide','ID','Guid','GUID')
        if not id_col: return []
        name_cols = [c for c in [
            _pick(cols,'AgentName'), _pick(cols,'ArabicName'), _pick(cols,'LatinName'),
            _pick(cols,'Name'), _pick(cols,'ArName'), _pick(cols,'EngName')
        ] if c] or [f"CAST({id_col} AS nvarchar(36))"]
        nid_cols = [c for c in [
            _pick(cols,'NationalID'), _pick(cols,'NationalId'), _pick(cols,'IdentityNo'),
            _pick(cols,'IDNo'), _pick(cols,'CardCode'), _pick(cols,'AgentCode')
        ] if c]
        disp_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))"
        where_parts, params = [], []
        q = (query or "").strip()
        if q:
            like_name = [f"{c} LIKE ?" for c in name_cols]; params += [f"%{q}%"]*len(name_cols)
            eq_like_nid = []
            for c in nid_cols:
                eq_like_nid.append(f"{c} = ?");  params.append(q)
                eq_like_nid.append(f"{c} LIKE ?"); params.append(f"%{q}%")
            where_parts.append("(" + " OR ".join(like_name + eq_like_nid) + ")")
        if agent_groups:
            marks = ",".join("?" for _ in agent_groups)
            where_parts.append(f"MainGroupGuide IN ({marks})")
            params += agent_groups
        where_sql = " WHERE " + " AND ".join(where_parts) if where_parts else ""
        sql = f"""
            SELECT TOP {int(limit)}
                CAST({id_col} AS nvarchar(36)) AS Id,
                {disp_expr} AS N
            FROM dbo.TBL016 WITH (NOLOCK) {where_sql}
            ORDER BY {disp_expr}
        """
        cur = cn.cursor(); cur.execute(sql, params)
        out = []
        for r in cur.fetchall():
            out.append((str(r.Id), str(getattr(r,'N','') or ''), str(getattr(r,'N','') or '')))
        return out

    # ------------- Items & totals -------------
    def rebuild_items_table():
        items_table.rows.clear()
        for idx, item in enumerate(state["invoice_items"]):
            delete_btn = ft.IconButton(icon=ICON("DELETE"), tooltip="حذف", on_click=lambda e, i=idx: delete_item(i))
            items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(item["name"]))),
                    ft.DataCell(ft.Text(f"{item['qty']}")),
                    ft.DataCell(ft.Text(_fmt_money(item['price']))),
                    ft.DataCell(ft.Text(_fmt_money(item['total']))),
                    ft.DataCell(delete_btn)
                ])
            )

    def recalc_total():
        if PRICING_POLICY.startswith("INVOICE"):
            total = _quantize2(sum((it["qty"] * it["price"]) for it in state["invoice_items"]))
        else:
            total = _quantize2(sum((it["total"] for it in state["invoice_items"]), Decimal("0")))
        total_text.value = _fmt_money(total)
        state["total_amount"] = total

    def add_line(name, qty: Decimal, price: Decimal, prodguid: str):
        nm = str(name or '')
        qty_d = Decimal(str(qty))
        price_d = _quantize2(Decimal(str(price)))
        line_total = _quantize2(qty_d * price_d)
        state["invoice_items"].append({"name": nm, "qty": qty_d, "price": price_d, "total": line_total, "guid": prodguid})
        recalc_total(); rebuild_items_table(); page.update()
        set_status(f"تم إضافة صنف. الإجمالي: {len(state['invoice_items'])}.", "info")

    def delete_item(index):
        if 0 <= index < len(state["invoice_items"]):
            state["invoice_items"].pop(index)
            recalc_total(); rebuild_items_table(); page.update()
            set_status(f"تم حذف صنف. المتبقي: {len(state['invoice_items'])}.", "warn")

    # ------------- Item search UI -------------
    def on_item_search_change():
        query = (item_search_field.value or "").strip()
        results_panel_list.controls.clear()
        if not query:
            results_panel.visible = False; page.update(); return
        try:
            groups_for_search = state["item_groups_active"] if state["item_groups_active"] else item_groups
            data = search_items(cn, query, groups_for_search, limit=120, billtype_guid=state["current_billtype"]) or []
            # Fallback لو مفيش نتائج بالمجموعات
            if not data and groups_for_search:
                data = search_items(cn, query, None, limit=120, billtype_guid=state["current_billtype"]) or []
        except Exception as ex:
            set_status(f"فشل البحث: {ex}", "err"); return

        # بدل إعادة ربط، عدّل المحتوى
        state["search_data_cache"].clear()
        state["search_data_cache"].extend(data)
        state["search_selected"].clear()

        for (pg, nm, pr) in state["search_data_cache"]:
            cb = ft.Checkbox(value=False, on_change=lambda ev, g=pg: toggle_select(g, ev.control.value))
            row = ft.Row(
                controls=[
                    cb,
                    ft.Text(nm, expand=True),
                    ft.Text(_fmt_money(pr)),
                    ft.IconButton(icon=ICON("ADD"), tooltip="إضافة",
                                  on_click=lambda ev, name=nm, price=pr, guid=pg: add_line(name, Decimal('1'), pr, guid))
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN
            )
            results_panel_list.controls.append(row)

        results_panel.visible = bool(state["search_data_cache"])
        page.update()

    def on_item_search_submit():
        q = (item_search_field.value or "").strip()
        if not q: return
        # مطابقة دقيقة أولاً
        exact = find_product_by_code_or_barcode(cn, q, state["item_groups_active"] or item_groups)
        if not exact and (state["item_groups_active"] or item_groups):
            exact = find_product_by_code_or_barcode(cn, q, None)
        if exact:
            prod, name = exact
            price = get_price_for_product(cn, prod, state["current_billtype"])
            add_line(name, Decimal('1'), price, prod)
            item_search_field.value = ""
            results_panel.visible = False; results_panel_list.controls.clear()
            page.update()
            return
        # لو نتيجة واحدة
        if len(state["search_data_cache"]) == 1:
            pg, nm, pr = state["search_data_cache"][0]
            add_line(nm, Decimal('1'), pr, pg)
            item_search_field.value = ""
            results_panel.visible = False; results_panel_list.controls.clear()
            page.update()

    def toggle_select(product_guid, checked: bool):
        if checked: state["search_selected"].add(product_guid)
        else: state["search_selected"].discard(product_guid)

    def add_selected_results():
        if not state["search_selected"]:
            set_status("لم يتم اختيار عناصر من النتائج.", "warn"); return
        for pg, nm, pr in state["search_data_cache"]:
            if pg in state["search_selected"]:
                add_line(nm, Decimal('1'), pr, pg)
        item_search_field.value = ""
        results_panel.visible = False; results_panel_list.controls.clear()
        page.update()

    def add_by_barcode():
        code = (barcode_field.value or "").strip()
        if not code: return
        try:
            res = find_product_by_code_or_barcode(cn, code, state["item_groups_active"] or item_groups)
            if not res and (state["item_groups_active"] or item_groups):
                res = find_product_by_code_or_barcode(cn, code, None)
            if not res:
                smart = search_items(cn, code, state["item_groups_active"] or item_groups, limit=1, billtype_guid=state["current_billtype"])
                if not smart and (state["item_groups_active"] or item_groups):
                    smart = search_items(cn, code, None, limit=1, billtype_guid=state["current_billtype"])
                if smart:
                    pg, nm, pr = smart[0]
                    add_line(nm, Decimal('1'), pr, pg)
                    barcode_field.value = ""; page.update(); return
                set_status("لم يتم العثور على الصنف.", "warn"); return
            prod, name = res
            price = get_price_for_product(cn, prod, state["current_billtype"])
            add_line(name, Decimal('1'), price, prod)
            barcode_field.value = ""; page.update()
        except Exception as ex:
            set_status(f"فشل الإضافة بالباركود/الكود: {ex}", "err")

    # ------------- Save -------------
    def save_invoice(commit: bool):
        try:
            if not state["current_billtype"]:
                set_status("اختر نمط فاتورة", "warn"); return
            store = store_dropdown.value
            if not store:
                set_status("اختر مخزنًا", "warn"); return
            currency = currency_dropdown.value
            if not currency:
                set_status("اختر عملة", "warn"); return
            if not state["invoice_items"]:
                set_status("لا توجد عناصر", "warn"); return
            party = state["party_guid"]
            if not party:
                set_status("يجب اختيار المتعامل من نتائج البحث.", "warn"); return

            costcenter = state["cc_guid"]
            project    = state["project_guid"]
            notes      = (notes_field.value or "").strip() or None

            cur = cn.cursor()

            # dynamic store column names
            cols_022 = _table_cols(cn, 'TBL022')
            header_store_col = _pick(cols_022, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreGuide'
            cols_023 = _table_cols(cn, 'TBL023')
            detail_store_col = _pick(cols_023, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreID'

            bill_number = _reserve_bill_number(cur, state["current_billtype"])
            bill_guid   = str(uuid.uuid4())
            now = datetime.now()

            cur.execute(f"""
                INSERT INTO dbo.TBL022(
                    MainGuide, CardGuide, AgentGuide, BillDate, CurrencyGuide, {header_store_col}, PayMethod,
                    BillNumber, PostToAccount, Posted, Notes, CostCenter, Project
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (state["current_billtype"], bill_guid, party, now, currency, store, 2, bill_number, None, 1, notes, costcenter, project))

            for it in state["invoice_items"]:
                q = float(it["qty"])
                p = _quantize2(it["price"])
                t = _quantize2(it["total"])
                cur.execute(f"""
                    INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {detail_store_col}, SalesPrice)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (bill_guid, q, t, it["guid"], store, p))

            if commit:
                cn.commit()
                set_status(f"تم الحفظ! رقم الفاتورة: {bill_number}", "ok")
                # reset
                state["invoice_items"].clear(); rebuild_items_table(); recalc_total()
                party_field.value = ""; state["party_guid"] = None
                project_dropdown.value = None; state["project_guid"] = None
                costcenter_dropdown.value = None; state["cc_guid"] = None
                notes_field.value = ""
                item_search_field.value = ""; results_panel.visible = False; results_panel_list.controls.clear()
                page.update()
            else:
                cn.rollback()
                set_status("اختبار (Rollback) ناجح.", "info")

        except Exception as ex:
            try: cn.rollback()
            except: pass
            logging.exception("POS save error")
            set_status(f"حدث خطأ أثناء الحفظ: {ex}", "err")

    return root
