# -*- coding: utf-8 -*-
"""
POS Reception — TBL022/023 (Independent from Issue/Return)
- Requires: patient (TBL016), payer/project (TBL049), doctor/costcenter (TBL005)
- Inserts header to TBL022 and lines to TBL023
- Copies Project & CostCenter from header to each line (if columns exist in TBL023)
- Pricing hook per requirement:
    1) If Project (SrhPrjct) and Product present -> TBL092.NumberValue02 for (AgentGuide=Project AND ItemGuide01=Product)
    2) Else -> TBL007.EndUserPrice
"""

import uuid
import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN

import flet as ft

from db_core import get_conn
from config import CONN_STR, ROLE_RECP  # تأكد أن ROLE_RECP="RECP" موجودة في config.py

# ---------------- Colors / Icons ----------------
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
def ICON(name: str):
    try:
        return getattr(ft.Icons, name)
    except Exception:
        return name.lower()

# ---------------- Pricing ----------------
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"
def _q2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x)).quantize(PRICE_Q, rounding=mode)
def fmt_money(x): return f"{_q2(Decimal(str(x))):.2f}"

# ---------------- Small utils ----------------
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

# ---------------- ACL / Lookups ----------------
def fetch_acl(cn, user_guide):
    if not cn:
        return {"BillKinds": [], "ItemGroups": [], "AgentGroups": [], "StoreGroups": [], "Projects": [], "CostCenters": []}
    cur = cn.cursor()
    cur.execute("""
        SELECT Item_Group, Bill_kind, AGENT_GROUP, STORE_GROUP, Pojects, CostCenters, Role
        FROM dbo.TBL125 WHERE CONVERT(varchar(36), MainGuide) = ?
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

def fetch_stores(cn, allowed_stores=None):
    if not cn: return []
    cols = _table_cols(cn, 'TBL008')
    id_col = _pick(cols,'CardGuide','ID','Guid','GUID')
    if not id_col: return []
    name_candidates = ['WarehouseName','LatinName','ArabicName','Name','ArName','EngName']
    name_cols = [cols[c.lower()] for c in name_candidates if c.lower() in cols]
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    where, params = "", []
    if allowed_stores:
        toks = _clean_ids(allowed_stores)
        if not toks: return []
        marks = ",".join("?" for _ in toks)
        cond = [f"{id_col} IN ({marks})"]; params += toks
        for nc in name_cols: cond.append(f"{nc} IN ({marks})"); params += toks
        where = "WHERE (" + " OR ".join(cond) + ")"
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

def fetch_projects_names(cn, allowed_projects=None):
    if not cn: return []
    id_col, name_col = "CardGuide", "ProjectName"
    where, params = "", []
    if allowed_projects:
        tokens = _clean_ids(allowed_projects)
        if tokens:
            marks = ",".join("?" for _ in tokens)
            where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
            params = tokens + tokens
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 400 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N
        FROM dbo.TBL049 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def fetch_costcenters_names(cn, allowed_cc=None):
    if not cn: return []
    id_col, name_col = "CardGuide", "CostCenter"
    where, params = "", []
    if allowed_cc:
        tokens = _clean_ids(allowed_cc)
        if tokens:
            marks = ",".join("?" for _ in tokens)
            where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
            params = tokens + tokens
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP 400 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N
        FROM dbo.TBL005 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

def fetch_parties(cn, q, limit=40):
    """بحث مريض/عميل: اسم/كود/رقم بطاقة (TBL016)"""
    if not cn: return []
    cols = _table_cols(cn, 'TBL016')
    id_col = _pick(cols, 'CardGuide','ID','Guid','GUID')
    if not id_col: return []
    name_cols = [c for c in [
        _pick(cols,'AgentName'), _pick(cols,'ArabicName'), _pick(cols,'LatinName'),
        _pick(cols,'Name'), _pick(cols,'ArName'), _pick(cols,'EngName')
    ] if c] or [f"CAST({id_col} AS nvarchar(36))"]
    disp_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))"
    where, params = "", []
    if q:
        likes = [f"{c} LIKE ?" for c in name_cols]
        params += [f"%{q}%"]*len(name_cols)
        where = "WHERE (" + " OR ".join(likes) + ")"
    cur = cn.cursor()
    cur.execute(f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS Id,
            {disp_expr} AS N
        FROM dbo.TBL016 WITH (NOLOCK) {where} ORDER BY N
    """, params)
    return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]

# ---------------- Pricing hook (per your SQL) ----------------
def get_reception_price_for_product(cn, product_guid: str, billtype_guid, project_guid: str):
    """
    SQL logic provided by you:
        IF Project(SrhPrjct) IS NOT NULL AND Product IS NOT NULL
            SELECT TOP 1 NumberValue02 FROM TBL092
            WHERE AgentGuide = Project AND ItemGuide01 = Product
        ELSE
            SELECT EndUserPrice FROM TBL007 WHERE CardGuide = Product
    """
    try:
        if not cn or not product_guid:
            return Decimal('0.00')

        cur = cn.cursor()

        # 1) سعر خاص حسب المشروع (TBL092)
        if project_guid:
            cur.execute("""
                SELECT TOP 1 CAST(ISNULL(NumberValue02, 0) AS float) AS P
                FROM dbo.TBL092 WITH (NOLOCK)
                WHERE AgentGuide = ? AND ItemGuide01 = ?
            """, (project_guid, product_guid))
            r = cur.fetchone()
            if r and getattr(r, 'P', None) is not None:
                return _q2(Decimal(str(r.P)))

        # 2) Fallback: EndUserPrice من TBL007
        cols007 = _table_cols(cn, 'TBL007')
        id_col = _pick(cols007, 'CardGuide','ProductID','ID','Guid')
        if not id_col:
            return Decimal('0.00')

        enduser_col = cols007.get('enduserprice')
        if enduser_col:
            cur.execute(f"""
                SELECT CAST(ISNULL({enduser_col}, 0) AS float) AS P
                FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?
            """, (product_guid,))
            r = cur.fetchone()
            return _q2(Decimal(str(getattr(r, 'P', 0) or 0))) if r else Decimal('0.00')
        else:
            # احتياط لو EndUserPrice غير موجود: خُد أول عمود سعر معروف
            fallback_cols = []
            for cand in ('WholePrice','AgentPrice','SalesPrice','UnitPrice','Price','EndUserPrice2','WholePrice2','AgentPrice2'):
                if cand.lower() in cols007:
                    fallback_cols.append(cols007[cand.lower()])
            price_expr = "COALESCE(" + ",".join(fallback_cols) + ", 0)" if fallback_cols else "0"
            cur.execute(f"""
                SELECT CAST({price_expr} AS float) AS P
                FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?
            """, (product_guid,))
            r = cur.fetchone()
            return _q2(Decimal(str(getattr(r, 'P', 0) or 0))) if r else Decimal('0.00')

    except Exception as ex:
        logging.warning("Reception price hook error: %s", ex)
        return Decimal('0.00')

# ---------------- Items search ----------------
def search_items(cn, query, item_groups=None, limit=80):
    if not cn: return []
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols,'CardGuide','ProductID','ID','Guid')
    if not id_col: return []
    name_candidates = ('productname','itemname','displayname','arabicname','latinname','engname','name','arname')
    bc_candidates   = ('barcode','barcode1','barcode2','bar_code','code','cardcode','itemcode','productcode')
    name_cols = [cols[k] for k in cols.keys() if k in name_candidates]
    bc_cols   = [cols[k] for k in cols.keys() if k in bc_candidates]
    group_col = _pick(cols, 'GroupGuid','GroupGUID','GroupGuide','MainGroupGuide','MainGroupGUID','GroupID')
    name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
    like_cols = (name_cols or []) + (bc_cols or [])
    where, params = "1=1", []
    if like_cols and query:
        like_expr = " OR ".join([f"{c} LIKE ?" for c in like_cols])
        where = f"({like_expr})"
        params = [f"%{query}%"] * len(like_cols)
    ig = _clean_ids(item_groups)
    if ig and group_col:
        marks = ",".join("?" for _ in ig)
        where += f" AND {group_col} IN ({marks})"
        params.extend(ig)
    sql = f"""
        SELECT TOP {int(limit)}
            CAST({id_col} AS nvarchar(36)) AS ProductGuide,
            {name_expr} AS N
        FROM dbo.TBL007 WITH (NOLOCK)
        WHERE {where}
        ORDER BY N
    """
    cur = cn.cursor(); cur.execute(sql, params)
    out = []
    for r in cur.fetchall():
        out.append((str(r.ProductGuide), str(getattr(r,'N','') or '')))
    return out

def find_product_by_code_or_barcode(cn, key, item_groups=None):
    if not cn: return None
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols, 'CardGuide','ProductID','ID','Guid')
    if not id_col: return None
    name_cols = [c for c in [
        _pick(cols,'ProductName'), _pick(cols,'LatinName'), _pick(cols,'ArabicName'),
        _pick(cols,'Name'), _pick(cols,'EngName')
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

# ---------------- Main UI class ----------------
class ReceptionPOS:
    def __init__(self, page: ft.Page, current_user: dict):
        self.page = page
        self.user = current_user or {}
        self.usguide = self.user.get("UsGuide") or ""

        self.cn = get_conn(CONN_STR)
        if not self.cn:
            self.root = ft.Container(content=ft.Text("تعذر الاتصال بقاعدة البيانات"), padding=20)
            return

        # state
        self.acl = fetch_acl(self.cn, self.usguide)
        self.store_map  = dict(fetch_stores(self.cn, self.acl.get("StoreGroups")))
        self.curr_map   = dict(fetch_currencies(self.cn))
        self.proj_map   = dict(fetch_projects_names(self.cn, self.acl.get("Projects")))
        self.cc_map     = dict(fetch_costcenters_names(self.cn, self.acl.get("CostCenters")))
        self.item_groups = self.acl.get("ItemGroups") or None

        self.selected_party = None
        self.invoice_items  = []  # {name, qty, price, total, guid}

        # build UI into self.root (do not page.add here; we return a control to Tabs)
        self._build_ui()

    # ----- helpers -----
    def _snack(self, msg):
        self.page.snack_bar = ft.SnackBar(ft.Text(str(msg)))
        self.page.snack_bar.open = True
        self.page.update()

    def _dropdown_options(self, the_map):
        return [ft.dropdown.Option(text=v, key=k) for k, v in the_map.items()]

    def _recalc(self):
        if PRICING_POLICY.startswith("INVOICE"):
            total = _q2(sum(Decimal(str(it["qty"])) * it["price"] for it in self.invoice_items))
        else:
            total = _q2(sum(it["total"] for it in self.invoice_items))
        self.total_text.value = fmt_money(total)

    def _rebuild_table(self):
        self.items_table.rows.clear()
        for idx, it in enumerate(self.invoice_items):
            self.items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(it["name"])),
                    ft.DataCell(ft.Text(str(it["qty"]))),
                    ft.DataCell(ft.Text(fmt_money(it["price"]))),
                    ft.DataCell(ft.Text(fmt_money(it["total"]))),
                    ft.DataCell(ft.IconButton(icon=ICON("DELETE"), on_click=lambda e, i=idx: self._del_line(i)))
                ])
            )

    def _del_line(self, i):
        if 0 <= i < len(self.invoice_items):
            self.invoice_items.pop(i)
            self._rebuild_table(); self._recalc()
            self.root.update()

    # ----- UI -----
    def _build_ui(self):
        # Party (patient)
        self.party_field = ft.TextField(label="ابحث عن مريض/عميل", width=420, on_change=self._on_party_search, on_submit=self._on_party_submit, text_align=ft.TextAlign.RIGHT)
        self.party_suggest = ft.Container(visible=False, border=ft.border.all(1, COLORS["BORDER"]), border_radius=6, bgcolor=COLORS["GREY"],
                                          content=ft.ListView(height=160, spacing=2, padding=6, controls=[]))

        # Project (payer) + CostCenter (doctor)
        self.project_dd   = ft.Dropdown(label="الجهة الراعية (Project)", options=self._dropdown_options(self.proj_map), width=360)
        self.costcenter_dd= ft.Dropdown(label="الطبيب (CostCenter)",    options=self._dropdown_options(self.cc_map), width=300)

        # Store/Currency
        self.store_dd     = ft.Dropdown(label="المخزن", options=self._dropdown_options(self.store_map), width=220)
        self.curr_dd      = ft.Dropdown(label="العملة", options=self._dropdown_options(self.curr_map), width=160)

        # Item search
        self.item_search  = ft.TextField(label="ابحث بالصنف/الباركود", width=520, on_change=self._on_item_change, on_submit=self._on_item_submit, text_align=ft.TextAlign.RIGHT)
        self.results_panel_list = ft.ListView(height=220, spacing=4, padding=8, controls=[])
        self.results_panel = ft.Container(visible=False, content=self.results_panel_list, bgcolor=COLORS["GREY"], border=ft.border.all(1, COLORS["BORDER"]), border_radius=8)
        self.add_selected_btn = ft.ElevatedButton("إضافة المحدد", icon=ICON("ADD"), on_click=lambda e: self._add_selected())
        self.search_cache = []
        self.search_selected = set()

        # Items table
        self.items_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
                ft.DataColumn(ft.Text("الكمية"), numeric=True),
                ft.DataColumn(ft.Text("السعر"), numeric=True),
                ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
                ft.DataColumn(ft.Text("إجراء")),
            ],
            rows=[],
        )

        # Barcode quick add
        self.barcode_field = ft.TextField(label="باركود/كود ثم Enter", width=280, on_submit=self._add_by_barcode, text_align=ft.TextAlign.RIGHT)
        self.barcode_btn   = ft.ElevatedButton("إضافة بالباركود", icon=ICON("QR_CODE_SCANNER"), on_click=self._add_by_barcode)

        # Footer
        self.total_text = ft.Text("0.00", size=18, weight=ft.FontWeight.BOLD)
        self.notes_field= ft.TextField(label="ملاحظة", width=320)
        btn_test = ft.ElevatedButton("تجربة (Rollback)", on_click=lambda e: self._save(commit=False))
        btn_save = ft.ElevatedButton("حفظ (Commit)", icon=ICON("SAVE"), on_click=lambda e: self._save(commit=True), style=ft.ButtonStyle(color=COLORS["WHITE"], bgcolor=COLORS["GREEN"]))

        # Root (returned to Tabs)
        self.root = ft.Container(
            padding=14,
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Text("نقطة بيع الاستقبال — TBL022/023", size=18, weight=ft.FontWeight.BOLD),
                    ft.Divider(),
                    ft.ResponsiveRow([
                        ft.Container(ft.Column([ft.Text("المريض/العميل"), self.party_field, self.party_suggest], spacing=6), col=6),
                        ft.Container(ft.Column([ft.Text("الجهة الراعية"), self.project_dd], spacing=6), col=3),
                        ft.Container(ft.Column([ft.Text("الطبيب (مركز كلفة)"), self.costcenter_dd], spacing=6), col=3),
                    ], run_spacing=10),
                    ft.ResponsiveRow([
                        ft.Container(ft.Column([ft.Text("المخزن"), self.store_dd], spacing=6), col=3),
                        ft.Container(ft.Column([ft.Text("العملة"), self.curr_dd], spacing=6), col=3),
                        ft.Container(ft.Column([ft.Text("ملاحظة"), self.notes_field], spacing=6), col=6),
                    ], run_spacing=10),
                    ft.Divider(),
                    ft.Row([self.item_search], alignment=ft.MainAxisAlignment.START),
                    self.results_panel,
                    ft.Row([self.barcode_field, self.barcode_btn, self.add_selected_btn], spacing=10),
                    ft.Divider(),
                    ft.Text("عناصر الفاتورة", size=16, weight=ft.FontWeight.BOLD),
                    ft.Container(content=self.items_table, border=ft.border.all(1, COLORS["BORDER"]), border_radius=8, padding=8, height=360),
                    ft.Divider(),
                    ft.Row([
                        ft.Row([ft.Text("الإجمالي:", size=16), self.total_text]),
                        ft.Row([btn_test, btn_save], spacing=10),
                    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ],
            ),
        )

    # ----- party search -----
    def _on_party_search(self, e):
        q = (self.party_field.value or "").strip()
        lv: ft.ListView = self.party_suggest.content
        lv.controls.clear()
        if len(q) < 2:
            self.party_suggest.visible = False; self.root.update(); return
        try:
            rows = fetch_parties(self.cn, q, limit=40)
            for gid, name in rows[:12]:
                lv.controls.append(ft.ListTile(title=ft.Text(name), on_click=lambda ev, g=gid, n=name: self._select_party(g, n)))
            self.party_suggest.visible = bool(lv.controls)
            self.root.update()
        except Exception as ex:
            logging.error("party search error: %s", ex)

    def _on_party_submit(self, e):
        lv: ft.ListView = self.party_suggest.content
        if lv.controls:
            rows = fetch_parties(self.cn, self.party_field.value.strip(), limit=1)
            if rows:
                gid, name = rows[0]
                self._select_party(gid, name)

    def _select_party(self, guid, name):
        self.selected_party = guid
        self.party_field.value = name
        self.party_suggest.visible = False
        self.root.update()

    # ----- item search -----
    def _on_item_change(self, e):
        q = (self.item_search.value or "").strip()
        lv = self.results_panel_list; lv.controls.clear()
        if not q:
            self.results_panel.visible = False; self.root.update(); return
        try:
            data = search_items(self.cn, q, self.item_groups, limit=120)
        except Exception as ex:
            logging.error("item search error: %s", ex); return
        self.search_cache = data; self.search_selected = set()
        for pg, nm in data:
            add_btn = ft.IconButton(icon=ICON("ADD"), tooltip="إضافة", on_click=lambda ev, guid=pg, name=nm: self._add_item(name, guid, Decimal('1')))
            cb = ft.Checkbox(value=False, on_change=lambda ev, k=pg: self._toggle_select(k, ev.control.value))
            lv.controls.append(ft.Row([cb, ft.Text(nm, expand=True), add_btn], alignment=ft.MainAxisAlignment.SPACE_BETWEEN))
        self.results_panel.visible = True; self.root.update()

    def _on_item_submit(self, e):
        q = (self.item_search.value or "").strip()
        if not q: return
        exact = find_product_by_code_or_barcode(self.cn, q, self.item_groups)
        if exact:
            prod, name = exact
            price = get_reception_price_for_product(self.cn, prod, billtype_guid=None, project_guid=self.project_dd.value)
            self._add_item(name, prod, Decimal('1'), price)
            self.item_search.value = ""
            self.results_panel.visible = False; self.results_panel_list.controls.clear()
            self.root.update()
            return
        if len(self.search_cache) == 1:
            pg, nm = self.search_cache[0]
            price = get_reception_price_for_product(self.cn, pg, None, self.project_dd.value)
            self._add_item(nm, pg, Decimal('1'), price)
            self.item_search.value = ""
            self.results_panel.visible = False; self.results_panel_list.controls.clear()
            self.root.update()

    def _toggle_select(self, guid, checked):
        if checked: self.search_selected.add(guid)
        else: self.search_selected.discard(guid)

    def _add_selected(self):
        if not self.search_selected: return
        for pg, nm in self.search_cache:
            if pg in self.search_selected:
                price = get_reception_price_for_product(self.cn, pg, None, self.project_dd.value)
                self._add_item(nm, pg, Decimal('1'), price)
        self.item_search.value = ""
        self.results_panel.visible = False; self.results_panel_list.controls.clear()
        self.root.update()

    def _add_by_barcode(self, e=None):
        code = (self.barcode_field.value or "").strip()
        if not code: return
        res = find_product_by_code_or_barcode(self.cn, code, self.item_groups)
        if not res:
            self._snack("لم يتم العثور على الصنف"); return
        prod, name = res
        price = get_reception_price_for_product(self.cn, prod, None, self.project_dd.value)
        self._add_item(name, prod, Decimal('1'), price)
        self.barcode_field.value = ""; self.root.update()

    def _add_item(self, name, guid, qty: Decimal, price: Decimal = None):
        if price is None:
            price = get_reception_price_for_product(self.cn, guid, None, self.project_dd.value)
        qty = Decimal(str(qty))
        total = _q2(qty * price)
        self.invoice_items.append({"name": name, "qty": qty, "price": price, "total": total, "guid": guid})
        self._rebuild_table(); self._recalc(); self.root.update()

    # ----- save -----
    def _reserve_bill_number(self, cur):
        try:
            cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
            return cur.fetchone()[0]
        except:
            cur.execute("SELECT ISNULL(MAX(BillNumber),0)+1 FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK)")
            return cur.fetchone()[0]

    def _save(self, commit: bool):
        if not self.cn:
            self._snack("لا يوجد اتصال بقاعدة البيانات"); return
        try:
            if not self.selected_party:
                self._snack("اختر المريض/العميل من نتائج البحث."); return
            if not self.project_dd.value:
                self._snack("اختر الجهة الراعية (المشروع)."); return
            if not self.costcenter_dd.value:
                self._snack("اختر الطبيب (مركز الكلفة)."); return
            if not self.store_dd.value:
                self._snack("اختر المخزن."); return
            if not self.curr_dd.value:
                self._snack("اختر العملة."); return
            if not self.invoice_items:
                self._snack("لا توجد عناصر."); return

            project = self.project_dd.value
            costc   = self.costcenter_dd.value
            store   = self.store_dd.value
            curr    = self.curr_dd.value
            notes   = (self.notes_field.value or "").strip() or None

            cur = self.cn.cursor()

            cols_022 = _table_cols(self.cn, 'TBL022')
            col_store_022 = _pick(cols_022, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreGuide'
            col_proj_022  = _pick(cols_022, 'Project','ProjectGuide','ProjectID') or 'Project'
            col_cc_022    = _pick(cols_022, 'CostCenter','CostCenterGuide','CostCenterID') or 'CostCenter'

            cols_023 = _table_cols(self.cn, 'TBL023')
            col_store_023 = _pick(cols_023, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreID'
            col_proj_023  = _pick(cols_023, 'Project','ProjectGuide','ProjectID')    # optional
            col_cc_023    = _pick(cols_023, 'CostCenter','CostCenterGuide','CostCenterID')  # optional

            bill_guid = str(uuid.uuid4())
            bill_no   = self._reserve_bill_number(cur)
            now       = datetime.now()

            # Header (TBL022)
            cur.execute(f"""
                INSERT INTO dbo.TBL022(
                    CardGuide, AgentGuide, BillDate, CurrencyGuide, {col_store_022}, PayMethod,
                    BillNumber, Posted, Notes, {col_proj_022}, {col_cc_022}
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (bill_guid, self.selected_party, now, curr, store, 2, bill_no, 1, notes, project, costc))

            # Lines (TBL023) — copy Project/CostCenter from header if columns exist
            for it in self.invoice_items:
                q = float(it["qty"]); p = _q2(it["price"]); t = _q2(it["total"])
                if col_proj_023 and col_cc_023:
                    cur.execute(f"""
                        INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {col_store_023}, SalesPrice, {col_proj_023}, {col_cc_023})
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (bill_guid, q, t, it["guid"], store, p, project, costc))
                elif col_proj_023:
                    cur.execute(f"""
                        INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {col_store_023}, SalesPrice, {col_proj_023})
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (bill_guid, q, t, it["guid"], store, p, project))
                elif col_cc_023:
                    cur.execute(f"""
                        INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {col_store_023}, SalesPrice, {col_cc_023})
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (bill_guid, q, t, it["guid"], store, p, costc))
                else:
                    cur.execute(f"""
                        INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {col_store_023}, SalesPrice)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (bill_guid, q, t, it["guid"], store, p))

            if commit:
                self.cn.commit()
                self._snack(f"تم الحفظ! رقم الفاتورة: {bill_no}")
                # reset
                self.invoice_items.clear(); self._rebuild_table(); self._recalc()
                self.party_field.value = ""; self.selected_party = None
                self.project_dd.value = None; self.costcenter_dd.value = None
                self.item_search.value = ""; self.results_panel.visible = False; self.results_panel_list.controls.clear()
                self.root.update()
            else:
                self.cn.rollback()
                self._snack("تمت تجربة الحفظ (Rollback) بنجاح.")
        except Exception as ex:
            try: self.cn.rollback()
            except: pass
            logging.exception("Reception POS save error")
            self._snack(f"خطأ أثناء الحفظ: {ex}")

# --------------- Entry ---------------
def make_pos_reception_tab(page: ft.Page, current_user: dict):
    app = ReceptionPOS(page, current_user)
    return app.root
