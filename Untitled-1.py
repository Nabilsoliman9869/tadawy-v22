# -*- coding: utf-8 -*-
"""
POS Flet App — SQL Server (v2.4)
- Tabs تؤثر على INSERT (TBL022.MainGuide)
- تحذير قبل الانتقال بين الأنماط
- شريط حالة سفلي لما يتم
- بحث متعامل ذكي (اسم/جزء من الاسم/رقم البطاقة) من TBL016 + منع الحفظ بدون اختيار صحيح
- بحث صنف موحّد + دعم بحث دقيق بالباركود/الكود
- تسعير ديناميكي (TBL020 -> TBL017 -> TBL007) إن توفّر، وإلا أعمدة سعر شائعة
- ترقيم فواتير لكل نمط مستقل
"""

import uuid
import pyodbc
import flet as ft
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN

# ---------- Colors & Icons ----------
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

# ---------- Pricing ----------
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"
def quantize2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x)).quantize(PRICE_Q, rounding=mode)
def fmt_money(x): return f"{quantize2(Decimal(str(x))):.2f}"

# ---------- DB Connection ----------
SERVER   = '26.247.132.18,1477'
DATABASE = 'ElTadawy2025'
USERNAME = 'Sa'
PASSWORD = 'Admin@123'
DRIVER   = '{ODBC Driver 17 for SQL Server}'
CONN_STR = (
    f"DRIVER={DRIVER};SERVER={SERVER};DATABASE={DATABASE};"
    f"UID={USERNAME};PWD={PASSWORD};TrustServerCertificate=yes;"
    f"Connection Timeout=30;"
)
def get_conn():
    try: return pyodbc.connect(CONN_STR, autocommit=False, timeout=30)
    except pyodbc.Error as e:
        print("DB connection error:", e); return None

# ---------- tiny utils ----------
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

# ---------- Auth & ACL ----------
def auth_user(cn, username, password):
    if not cn: return None
    cur = cn.cursor()
    cur.execute("""
        SELECT UsGuide, UserName
        FROM dbo.TBL013
        WHERE UserName = ? AND CAST(Notes AS nvarchar(MAX)) = ?
    """, (username, password))
    return cur.fetchone()

def fetch_acl(cn, user_guide):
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

# ---------- Lookups ----------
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
        if not tokens: return []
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

def fetch_user_billtypes(cn, user_guide):
    if not cn: return []
    cur = cn.cursor()
    cur.execute("""
        SELECT DISTINCT t.CardGuide, t.InvoiceName,
               t.DefaultStore, t.DefaultCurrency, t.DefaultGroup, t.AgentsGroup
        FROM dbo.TBL020 t JOIN dbo.TBL125 a ON a.Bill_kind = t.CardGuide
        WHERE a.MainGuide = ? ORDER BY t.InvoiceName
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

# ---------- Parties: smart search (name / national id / code) ----------
def search_parties(cn, query, agent_groups=None, limit=40):
    if not cn: return []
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

# ---------- Pricing helpers (dynamic) ----------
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
        cur.execute(f"SELECT PriceColumnName FROM dbo.TBL017 WITH (NOLOCK) WHERE PriceOrder IN ({marks}) ORDER BY PriceOrder", type_values)
        price_columns = [str(r.PriceColumnName).strip() for r in cur.fetchall() if getattr(r,'PriceColumnName',None)]
    cols007 = _table_cols(cn, 'TBL007')
    valid = [cols007[c.lower()] for c in price_columns if c and c.lower() in cols007]
    if not valid:
        for cand in ('EndUserPrice','AgentPrice','WholePrice','EndUserPrice2','WholePrice2','AgentPrice2','SalesPrice','UnitPrice','Price'):
            if cand.lower() in cols007: valid.append(cols007[cand.lower()])
    # unique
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
    return quantize2(Decimal(str(getattr(r,'P',0) or 0))) if r else Decimal('0.00')

# ---------- Items search ----------
def search_items(cn, query, item_groups=None, limit=50, billtype_guid=None):
    if not cn: return []
    cols = _table_cols(cn, 'TBL007')
    id_col = _pick(cols,'CardGuide','ProductID','ID','Guid')
    if not id_col: return []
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
    if like_cols:
        like_expr = " OR ".join([f"{c} LIKE ?" for c in like_cols])
        where = f"({like_expr})"
        params = [f"%{query}%"] * len(like_cols)
    ig = _clean_ids(item_groups)
    if ig and group_col:
        marks = ",".join("?" for _ in ig)
        where += f" AND {group_col} IN ({marks})"
        params.extend(ig)

    # نسحب السعر المحسوب إن أمكن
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
            price = quantize2(Decimal(str(getattr(r,'PriceResolved',0) or 0)))
        else:
            price = get_price_for_product(cn, str(r.ProductGuide), billtype_guid)
        out.append((str(r.ProductGuide), disp, price))
    return out

# ---------- Items: direct barcode/code exact match ----------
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

# ---------- App ----------
class POSApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.page.title = "Extra POS — SQL Server (v2.4)"
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.padding = 10
        self.page.scroll = ft.ScrollMode.AUTO
        self.page.rtl = True

        self.cn = get_conn()
        if not self.cn:
            self._show_connection_error(); return

        # State
        self.current_user = None
        self.acl = None
        self.allowed_billtypes = []
        self.billtype_meta = {}
        self.bill_tab_ids = []
        self.accent_color = ACCENT_PALETTE[0]

        self.item_groups = []
        self.item_groups_active = None
        self.agent_groups = []
        self.store_groups = []
        self.project_ids = []
        self.costcenter_ids = []

        self.store_map = {}
        self.curr_map = {}
        self.party_map = {}
        self.proj_map = {}
        self.cc_map = {}

        self.current_billtype = None
        self.invoice_items = []
        self.total_amount = Decimal('0.00')

        # Party selection
        self.selected_party_guid = None
        self.selected_project_guid = None
        self.selected_cc_guid = None

        # Search
        self.search_selected = set()
        self.search_data_cache = []

        # UI refs
        self.status_text = None
        self.status_icon = None
        self.accent_bar = None

        self._build_login_ui()

    # ---------- Login ----------
    def _show_connection_error(self):
        self.page.clean()
        msg = ft.Column([
            ft.Text("خطأ في الاتصال", size=24, weight=ft.FontWeight.BOLD, color=COLORS["ERR"]),
            ft.Text("تعذر الاتصال بقاعدة البيانات. تأكد من الاتصال والإعدادات."),
            ft.ElevatedButton("إعادة المحاولة", on_click=lambda e: self._retry_connection())
        ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.page.add(ft.Container(content=msg, alignment=ft.alignment.center, expand=True))
        self.page.update()

    def _retry_connection(self):
        self.cn = get_conn()
        if self.cn: self._build_login_ui()
        else: self._show_connection_error()

    def _build_login_ui(self):
        self.page.clean()
        self.user_field = ft.TextField(label="اسم المستخدم", width=320, text_align=ft.TextAlign.RIGHT)
        self.pass_field = ft.TextField(label="كلمة المرور", width=320, password=True, can_reveal_password=True, text_align=ft.TextAlign.RIGHT)
        login_btn = ft.ElevatedButton(text="دخول", on_click=self._do_login, width=220)
        
        # إضافة شريط حالة مؤقت للشاشة الأولى
        temp_status = ft.Container(
            content=ft.Row([
                ft.Icon(name=ICON("INFO"), color=COLORS["INFO"], size=18),
                ft.Text("أدخل بيانات الدخول للبدء", size=14, color=COLORS["TEXT"])
            ], spacing=8),
            bgcolor=COLORS["GREY"], padding=8, 
            border=ft.border.only(top=ft.BorderSide(1, COLORS["BORDER"]))
        )
        
        col = ft.Column(
            [ft.Text("تسجيل الدخول", size=24, weight=ft.FontWeight.BOLD),
             self.user_field, self.pass_field, login_btn, temp_status],
            alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=16
        )
        self.page.add(ft.Container(content=col, alignment=ft.alignment.center, expand=True))
        self.page.update()

    async def _do_login(self, e):
        if not self.cn: 
            self._show_snackbar("لا يوجد اتصال بقاعدة البيانات")
            return
            
        u, p = self.user_field.value.strip(), self.pass_field.value.strip()
        if not u or not p: 
            self._show_snackbar("أدخل اسم مستخدم وكلمة مرور.")
            return
        
        # عرض رسالة تقدم في snackbar بدلاً من status bar غير الموجود بعد
        self._show_snackbar("جاري التحقق من بيانات الدخول...")
        
        row = auth_user(self.cn, u, p)
        if not row: 
            self._show_snackbar("بيانات الدخول غير صحيحة.")
            return

        self.current_user = (str(row.UsGuide), row.UserName)
        self._show_snackbar("تم الدخول بنجاح، جاري تحميل الصلاحيات...")
        
        self.acl = fetch_acl(self.cn, self.current_user[0])
        self.item_groups   = self.acl.get("ItemGroups") or []
        self.agent_groups  = self.acl.get("AgentGroups") or []
        self.store_groups  = self.acl.get("StoreGroups") or []
        self.project_ids   = self.acl.get("Projects") or []
        self.costcenter_ids= self.acl.get("CostCenters") or []

        self._show_snackbar("جاري تحميل أنماط الفواتير...")
        bts = fetch_user_billtypes(self.cn, self.current_user[0])
        if not bts: 
            self._show_snackbar("لا توجد أنماط مفعلة لهذا المستخدم.")
            return
            
        self.allowed_billtypes = bts
        self.billtype_meta = {str(bt.CardGuide): bt for bt in bts}
        self.bill_tab_ids  = [str(bt.CardGuide) for bt in bts]

        self._show_snackbar("جاري تحميل البيانات الأساسية...")
        self.store_map = dict(fetch_stores(self.cn, self.store_groups))
        self.curr_map  = dict(fetch_currencies(self.cn))
        self.party_map = dict(fetch_parties_by_group(self.cn, self.agent_groups))
        self.proj_map  = dict(fetch_projects_names(self.cn, self.project_ids))
        self.cc_map    = dict(fetch_costcenters_names(self.cn, self.costcenter_ids))

        self._show_snackbar("جاري تحميل واجهة المستخدم...")
        self._build_pos_ui()
        self._set_status("جاهز للعمل - اختر نمط الفاتورة لبدء العمل", "ok")

    # ---------- POS UI ----------
    def _dropdown_options(self, the_map):
        return [ft.dropdown.Option(text=v, key=k) for k, v in the_map.items()]

    def _build_pos_ui(self):
        self.page.clean()

        # Tabs
        tabs_list = [ft.Tab(text=bt.InvoiceName) for bt in self.allowed_billtypes]
        self.bill_tabs = ft.Tabs(tabs=tabs_list, selected_index=0, on_change=self._on_bill_tab_change)

        # Accent bar
        self.accent_bar = ft.Container(height=4, bgcolor=self.accent_color, border_radius=2, expand=True)
        # Title
        self.billtype_title = ft.Text("—", size=22, weight=ft.FontWeight.BOLD, color=self.accent_color)

        # Party search (smart)
        self.party_field = ft.TextField(
            label="ابحث عن المتعامل (اسم/رقم بطاقة)",
            width=420,
            on_change=self._on_party_search,
            on_submit=self._on_party_submit,
            hint_text="اكتب جزء من الاسم أو رقم البطاقة ثم اختر من القائمة"
        )
        self.party_suggestions = ft.Container(
            visible=False,
            content=ft.ListView(controls=[], height=160, spacing=2, padding=6),
            border=ft.border.all(1, COLORS["BORDER"]), border_radius=6, bgcolor=COLORS["GREY"]
        )

        self.store_dropdown    = ft.Dropdown(label="المخزن",  options=self._dropdown_options(self.store_map), width=220, on_change=lambda e: self._set_status("تم تغيير المخزن.", "info"))
        self.currency_dropdown = ft.Dropdown(label="العملة",  options=self._dropdown_options(self.curr_map), width=160, on_change=lambda e: self._set_status("تم تغيير العملة.", "info"))
        self.project_dropdown  = ft.Dropdown(label="المشروع", options=self._dropdown_options(self.proj_map), width=300, on_change=lambda e: (self._select_project(e.control.value, self.proj_map.get(e.control.value,"")), self._set_status("تم اختيار مشروع.", "info")))
        self.costcenter_dropdown=ft.Dropdown(label="مركز الكلفة", options=self._dropdown_options(self.cc_map), width=240, on_change=lambda e: (self._select_costcenter(e.control.value, self.cc_map.get(e.control.value,"")), self._set_status("تم اختيار مركز كلفة.", "info")))
        self.notes_field       = ft.TextField(label="ملاحظة", width=320, multiline=True, min_lines=1, max_lines=3)

        # Smart item search
        self.item_search_field = ft.TextField(label="ابحث بالصنف أو الباركود", width=600, on_change=self._on_item_search_change, on_submit=self._on_item_search_submit)
        self.results_panel_list = ft.ListView(height=220, spacing=4, padding=8, controls=[])
        self.results_panel = ft.Container(visible=False, content=self.results_panel_list, bgcolor=COLORS["GREY"], border=ft.border.all(1, COLORS["BORDER"]), border_radius=8)
        self.add_selected_btn = ft.ElevatedButton(text="إضافة المحدد", icon=ICON("ADD"), on_click=lambda e: self._add_selected_results())

        # Items table
        self.items_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
                ft.DataColumn(ft.Text("الكمية"), numeric=True),
                ft.DataColumn(ft.Text("السعر"), numeric=True),
                ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
                ft.DataColumn(ft.Text("إجراءات")),
            ],
            rows=[],
        )

        # Barcode quick add
        self.barcode_field = ft.TextField(label="أدخل الباركود/الكود ثم Enter", width=300, on_submit=self._add_by_barcode)
        self.barcode_btn = ft.ElevatedButton(text="إضافة بالباركود", icon=ICON("QR_CODE_SCANNER"), on_click=self._add_by_barcode)

        # Footer actions
        self.total_text = ft.Text("0.00", size=18, weight=ft.FontWeight.BOLD)
        test_btn = ft.ElevatedButton(text="تجربة (Rollback)", on_click=lambda e: self.save_invoice(False))
        save_btn = ft.ElevatedButton(
            text="حفظ (Commit)", icon=ICON("SAVE"),
            on_click=lambda e: (self._set_status("راجِع جيدًا بيانات الإضافة قبل الحفظ.", "warn"), self.save_invoice(True)),
            style=ft.ButtonStyle(color=COLORS["WHITE"], bgcolor=COLORS["GREEN"])
        )

        # Status bar - الآن سيتم إنشاؤه هنا
        self.status_icon = ft.Icon(name=ICON("INFO"), color=COLORS["INFO"], size=18)
        self.status_text = ft.Text("جاري التهيئة...", size=14, color=COLORS["TEXT"])
        status_bar = ft.Container(
            bgcolor=COLORS["GREY"], padding=8, border=ft.border.only(top=ft.BorderSide(1, COLORS["BORDER"])),
            content=ft.Row([self.status_icon, self.status_text], spacing=8)
        )

        # Layout
        self.page.add(
            ft.Column([
                ft.Row([self.bill_tabs, self.billtype_title], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                self.accent_bar,
                ft.Divider(),

                ft.ResponsiveRow([
                    ft.Container(ft.Column([ft.Text("المتعامل"), self.party_field, self.party_suggestions], spacing=6), col=6),
                    ft.Container(ft.Column([ft.Text("المخزن"), self.store_dropdown], spacing=6), col=3),
                    ft.Container(ft.Column([ft.Text("العملة"), self.currency_dropdown], spacing=6), col=3),
                ], run_spacing=10),

                ft.ResponsiveRow([
                    ft.Container(ft.Column([ft.Text("المشروع"), self.project_dropdown], spacing=6), col=6),
                    ft.Container(ft.Column([ft.Text("مركز الكلفة"), self.costcenter_dropdown], spacing=6), col=3),
                    ft.Container(ft.Column([ft.Text("ملاحظة"), self.notes_field], spacing=6), col=3),
                ], run_spacing=10),

                ft.Divider(),

                ft.Row([self.item_search_field], alignment=ft.MainAxisAlignment.START),
                self.results_panel,
                ft.Row([self.barcode_field, self.barcode_btn, self.add_selected_btn], wrap=True, spacing=10),

                ft.Divider(),

                ft.Text("عناصر الفاتورة", size=16, weight=ft.FontWeight.BOLD),
                ft.Container(content=self.items_table, border=ft.border.all(1, COLORS["BORDER"]), border_radius=8, padding=8, height=360),

                ft.Divider(),

                ft.Row([
                    ft.Row([ft.Text("الإجمالي الصافي:", size=16), self.total_text]),
                    ft.Row([test_btn, save_btn], spacing=10)
                ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),

                status_bar,
            ], spacing=10)
        )

        # Select first billtype
        if self.allowed_billtypes:
            self._switch_billtype(self.bill_tab_ids[0])
        self.page.update()

    # ---------- Tabs handlers ----------
    def _on_bill_tab_change(self, e):
        new_index = self.bill_tabs.selected_index
        if new_index is None or new_index < 0 or new_index >= len(self.bill_tab_ids): return
        new_guid = self.bill_tab_ids[new_index]
        
        # تصفير البيانات تلقائياً بدون تحذير
        self._clear_current_bill_data()
        self._switch_billtype(new_guid)

    def _clear_current_bill_data(self):
        """تصفير جميع بيانات الفاتورة الحالية"""
        self._set_status("جاري تصفير البيانات للفاتورة الجديدة...", "info")
        
        self.invoice_items.clear()
        self._rebuild_items_table()
        self._recalculate_total()
        self.party_field.value = ""
        self.selected_party_guid = None
        self.project_dropdown.value = None
        self.selected_project_guid = None
        self.costcenter_dropdown.value = None
        self.selected_cc_guid = None
        self.notes_field.value = ""
        self.item_search_field.value = ""
        self._hide_results_panel()
        
        self._set_status("تم تصفير بيانات الفاتورة السابقة", "info")

    def _switch_billtype(self, billtype_guid: str):
        self.current_billtype = billtype_guid
        idx = self.bill_tab_ids.index(billtype_guid) if billtype_guid in self.bill_tab_ids else 0
        self.accent_color = ACCENT_PALETTE[idx % len(ACCENT_PALETTE)]
        self.accent_bar.bgcolor = self.accent_color
        self.billtype_title.color = self.accent_color

        self._set_status(f"جاري تحميل إعدادات النمط الجديد...", "info")
        
        meta = self.billtype_meta.get(billtype_guid)
        if meta:
            self.billtype_title.value = str(meta.InvoiceName)
            ag = getattr(meta, "AgentsGroup", None)
            if ag:
                self.party_map = dict(fetch_parties_by_group(self.cn, _clean_ids([str(ag)])))
            else:
                self.party_map = dict(fetch_parties_by_group(self.cn, self.agent_groups))
            dg = getattr(meta, "DefaultGroup", None)
            self.item_groups_active = _clean_ids([str(dg)]) if dg else (self.item_groups or None)
            try:
                if getattr(meta,"DefaultStore",None):
                    store_id = str(meta.DefaultStore)
                    for opt in self.store_dropdown.options:
                        if opt.key == store_id: self.store_dropdown.value = opt.key; break
                if getattr(meta,"DefaultCurrency",None):
                    cur_id = str(meta.DefaultCurrency)
                    for opt in self.currency_dropdown.options:
                        if opt.key == cur_id: self.currency_dropdown.value = opt.key; break
            except: pass

        self.page.update()
        self._set_status(f"تم التبديل إلى: {self.billtype_title.value} - جاهز للإضافة", "ok")

    # ---------- Party search ----------
    def _active_agent_groups_for_search(self):
        meta = self.billtype_meta.get(self.current_billtype)
        if meta and getattr(meta, 'AgentsGroup', None):
            return [str(meta.AgentsGroup)]
        return list(self.agent_groups) if self.agent_groups else None

    def _on_party_search(self, e):
        query = (self.party_field.value or "").strip()
        lv: ft.ListView = self.party_suggestions.content
        lv.controls.clear()
        if len(query) < 2:
            self.party_suggestions.visible = False
            self.page.update()
            return
        try:
            self._set_status("جاري البحث عن المتعاملين...", "info")
            groups = self._active_agent_groups_for_search()
            rows = search_parties(self.cn, query, groups, limit=60)
        except Exception as ex:
            self._show_snackbar(f"فشل بحث المتعاملين: {ex}")
            return
        for gid, display, name_only in rows[:12]:
            lv.controls.append(ft.ListTile(title=ft.Text(display), on_click=lambda ev, g=gid, n=name_only: self._select_party(g, n)))
        self.party_suggestions.visible = bool(lv.controls)
        self._set_status(f"تم العثور على {len(lv.controls)} متعامل", "info")
        self.page.update()

    def _on_party_submit(self, e):
        # Enter: لو فيه نتائج ظاهرة اختار أول نتيجة
        lv: ft.ListView = self.party_suggestions.content
        if lv.controls:
            tile = lv.controls[0]
            # عنوان البلاطة هو Text(display)
            txt = tile.title.value if hasattr(tile.title, "value") else ""
            # نلاقيها من جديد
            try:
                groups = self._active_agent_groups_for_search()
                rows = search_parties(self.cn, self.party_field.value.strip(), groups, limit=1)
                if rows:
                    gid, _, name_only = rows[0]
                    self._select_party(gid, name_only)
                    return
            except: pass
        self._show_snackbar("اختر متعاملاً من القائمة بالضغط عليها أو Enter بعد ظهور النتائج.")

    def _select_party(self, guid, name):
        self.selected_party_guid = guid
        self.party_field.value = str(name)
        self.party_suggestions.visible = False
        self.page.update()
        self._set_status("تم تحديد المتعامل بنجاح.", "ok")

    def _select_project(self, guid, name): self.selected_project_guid = guid
    def _select_costcenter(self, guid, name): self.selected_cc_guid = guid

    # ---------- Items & totals ----------
    def _rebuild_items_table(self):
        self.items_table.rows.clear()
        for idx, item in enumerate(self.invoice_items):
            delete_btn = ft.IconButton(icon=ICON("DELETE"), tooltip="حذف", on_click=lambda e, i=idx: self._delete_item(i))
            self.items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(item["name"]))),
                    ft.DataCell(ft.Text(f"{item['qty']}")),
                    ft.DataCell(ft.Text(fmt_money(item['price']))),
                    ft.DataCell(ft.Text(fmt_money(item['total']))),
                    ft.DataCell(delete_btn)
                ])
            )

    def _add_item_to_table(self, name, qty, price, prodguid):
        nm = str(name or '')
        qty_d = Decimal(str(qty))
        price_d = quantize2(Decimal(str(price)))
        line_total = quantize2(qty_d * price_d)
        self.invoice_items.append({"name": nm, "qty": qty_d, "price": price_d, "total": line_total, "guid": prodguid})
        self._recalculate_total()
        self._rebuild_items_table()
        self.page.update()
        self._set_status(f"تم إضافة الصنف: {nm} × {qty_d}", "info")

    def _delete_item(self, index):
        if 0 <= index < len(self.invoice_items):
            self.invoice_items.pop(index)
            self._recalculate_total(); self._rebuild_items_table(); self.page.update()
            self._set_status(f"تم حذف صنف. المتبقي: {len(self.invoice_items)}.", "warn")

    def _recalculate_total(self):
        if PRICING_POLICY.startswith("INVOICE"):
            total = quantize2(sum((it["qty"] * it["price"]) for it in self.invoice_items))
        else:
            total = quantize2(sum((it["total"] for it in self.invoice_items), Decimal("0")))
        self.total_text.value = fmt_money(total)
        self.total_amount = total

    # ---------- Item search UI ----------
    def _on_item_search_change(self, e):
        query = self.item_search_field.value.strip()
        lv = self.results_panel_list
        lv.controls.clear()
        if not query:
            self._hide_results_panel(); return
        try:
            self._set_status("جاري البحث عن الأصناف...", "info")
            groups_for_search = self.item_groups_active if self.item_groups_active else self.item_groups
            data = search_items(self.cn, query, groups_for_search, limit=120, billtype_guid=self.current_billtype)
        except Exception as ex:
            self._show_snackbar(f"فشل البحث: {ex}"); return
        self.search_data_cache = data
        self.search_selected = set()
        for pg, nm, pr in data:
            # إضافة حقل كمية لكل صنف
            qty_field = ft.TextField(
                value="1",
                width=80,
                text_align=ft.TextAlign.CENTER,
                height=40,
                content_padding=5
            )
            
            cb = ft.Checkbox(value=False, on_change=lambda ev, k=pg: self._toggle_select(k, ev.control.value))
            row = ft.Row(
                controls=[
                    cb,
                    ft.Text(str(nm), expand=True),
                    ft.Text(fmt_money(pr), width=100),
                    qty_field,  # حقل الكمية
                    ft.IconButton(icon=ICON("ADD"), tooltip="إضافة", on_click=lambda ev, name=nm, price=pr, guid=pg, qty_field=qty_field: self._add_from_search(name, price, guid, qty_field))
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER
            )
            lv.controls.append(row)
        self.results_panel.visible = True
        self._set_status(f"تم العثور على {len(data)} صنف", "info")
        self.page.update()

    def _on_item_search_submit(self, e):
        q = self.item_search_field.value.strip()
        if not q: return
        # لو المستخدم أدخل باركود/كود بالظبط: جرب المطابقة الدقيقة أولاً
        exact = find_product_by_code_or_barcode(self.cn, q, self.item_groups_active or self.item_groups)
        if exact:
            prod, name = exact
            price = get_price_for_product(self.cn, prod, self.current_billtype)
            # إضافة حقل كمية للباركود
            qty_value = Decimal("1")  # افتراضي
            self._add_item_to_table(name, qty_value, price, prod)
            self.item_search_field.value = ""
            self._hide_results_panel()
            self.page.update()
            return
        # غير كده: لو نتيجة واحدة من البحث، أضفها
        if len(self.search_data_cache) == 1:
            pg, nm, pr = self.search_data_cache[0]
            self._add_item_to_table(nm, Decimal('1'), pr, pg)
            self.item_search_field.value = ""
            self._hide_results_panel()
            self.page.update()

    def _toggle_select(self, product_guid, checked):
        if checked: self.search_selected.add(product_guid)
        else: self.search_selected.discard(product_guid)

    def _add_from_search(self, name, price, guid, qty_field):
        try:
            # الحصول على الكمية من حقل الإدخال
            qty_value = Decimal(str(qty_field.value or "1"))
            if qty_value <= 0:
                qty_value = Decimal("1")
        except:
            qty_value = Decimal("1")
        
        self._add_item_to_table(name, qty_value, price, guid)
        self.item_search_field.value = ""
        self._hide_results_panel()
        self.page.update()

    def _add_selected_results(self):
        if not self.search_selected:
            self._show_snackbar("لم يتم اختيار عناصر من النتائج."); return
        
        self._set_status("جاري إضافة الأصناف المحددة...", "info")
        added_count = 0
        
        for i, (pg, nm, pr) in enumerate(self.search_data_cache):
            if pg in self.search_selected:
                # البحث عن حقل الكمية المناسب في الصف
                if i < len(self.results_panel_list.controls):
                    row_control = self.results_panel_list.controls[i]
                    # البحث عن حقل الكمية في عناصر الصف
                    qty_field = None
                    for control in row_control.controls:
                        if isinstance(control, ft.TextField) and control.width == 80:
                            qty_field = control
                            break
                    
                    try:
                        qty_value = Decimal(str(qty_field.value or "1")) if qty_field else Decimal("1")
                        if qty_value <= 0:
                            qty_value = Decimal("1")
                    except:
                        qty_value = Decimal("1")
                    
                    self._add_item_to_table(nm, qty_value, pr, pg)
                    added_count += 1
        
        self.item_search_field.value = ""
        self._hide_results_panel()
        self._set_status(f"تم إضافة {added_count} صنف بنجاح", "ok")
        self.page.update()

    def _hide_results_panel(self):
        self.results_panel.visible = False
        self.results_panel_list.controls.clear()

    # ---------- Barcode quick add ----------
    def _add_by_barcode(self, e=None):
        code = (self.barcode_field.value or "").strip()
        if not code: return
        try:
            self._set_status("جاري البحث عن الصنف بالباركود...", "info")
            # مطابقة دقيقة أولاً
            res = find_product_by_code_or_barcode(self.cn, code, self.item_groups_active or self.item_groups)
            if not res:
                # fallback للبحث الذكي
                smart = search_items(self.cn, code, self.item_groups_active or self.item_groups, limit=1, billtype_guid=self.current_billtype)
                if smart:
                    prod, name, price = smart[0]
                    # إضافة حقل كمية للباركود
                    qty_value = Decimal("1")  # افتراضي
                    self._add_item_to_table(name, qty_value, price, prod)
                    self.barcode_field.value = ""; self.page.update(); 
                    self._set_status("تم إضافة الصنف بالباركود", "ok")
                    return
                self._show_snackbar("لم يتم العثور على الصنف."); return
            prod, name = res
            price = get_price_for_product(self.cn, prod, self.current_billtype)
            # إضافة حقل كمية للباركود
            qty_value = Decimal("1")  # افتراضي
            self._add_item_to_table(name, qty_value, price, prod)
            self.barcode_field.value = ""; self.page.update()
            self._set_status("تم إضافة الصنف بالباركود", "ok")
        except Exception as ex:
            self._show_snackbar(f"فشل الإضافة بالباركود/الكود: {ex}")

    # ---------- Status / Snackbar ----------
    def _set_status(self, msg: str, level: str = "info"):
        # التحقق من وجود status_icon قبل استخدامه
        if hasattr(self, 'status_icon') and self.status_icon is not None:
            color = COLORS["INFO"]; icon = ICON("INFO")
            if level == "ok":    color, icon = COLORS["OK"],   ICON("CHECK_CIRCLE")
            if level == "warn":  color, icon = COLORS["WARN"], ICON("WARNING")
            if level == "err":   color, icon = COLORS["ERR"],  ICON("ERROR")
            self.status_icon.name  = icon
            self.status_icon.color = color
            self.status_text.value = str(msg)
            self.page.update()
    
    def _show_snackbar(self, message):
        self.page.snack_bar = ft.SnackBar(ft.Text(str(message)))
        self.page.snack_bar.open = True
        self.page.update()

    # ---------- Save ----------
    def save_invoice(self, commit: bool):
        if not self.cn: self._show_snackbar("لا يوجد اتصال بقاعدة البيانات"); return
        try:
            if not self.current_billtype:
                self._show_snackbar("اختر نمط فاتورة"); return
            store = self.store_dropdown.value
            if not store:
                self._show_snackbar("اختر مخزنًا"); return
            currency = self.currency_dropdown.value
            if not currency:
                self._show_snackbar("اختر عملة"); return
            if not self.invoice_items:
                self._show_snackbar("لا توجد عناصر"); return
            party = getattr(self, 'selected_party_guid', None)
            if not party:
                self._show_snackbar("يجب اختيار المتعامل من نتائج البحث."); return

            costcenter = getattr(self, 'selected_cc_guid', None)
            project    = getattr(self, 'selected_project_guid', None)
            notes      = self.notes_field.value.strip() or None

            self._set_status("جاري حفظ الفاتورة...", "info")
            cur = self.cn.cursor()

            # dynamic store column names
            cols_022 = _table_cols(self.cn, 'TBL022')
            header_store_col = _pick(cols_022, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreGuide'
            cols_023 = _table_cols(self.cn, 'TBL023')
            detail_store_col = _pick(cols_023, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreID'

            # Bill number (by billtype)
            self._set_status("جاري ترقيم الفاتورة...", "info")
            bill_number = self._reserve_bill_number(cur)
            bill_guid   = str(uuid.uuid4())
            now = datetime.now()

            self._set_status("جاري حفظ رأس الفاتورة...", "info")
            cur.execute(f"""
                INSERT INTO dbo.TBL022(
                    MainGuide, CardGuide, AgentGuide, BillDate, CurrencyGuide, {header_store_col}, PayMethod,
                    BillNumber, PostToAccount, Posted, Notes, CostCenter, Project
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (self.current_billtype, bill_guid, party, now, currency, store, 2, bill_number, None, 1, notes, costcenter, project))

            self._set_status("جاري حفظ تفاصيل الفاتورة...", "info")
            for it in self.invoice_items:
                q = float(it["qty"])
                p = quantize2(it["price"])
                t = quantize2(it["total"])
                cur.execute(f"""
                    INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {detail_store_col}, SalesPrice)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (bill_guid, q, t, it["guid"], store, p))

            if commit:
                self.cn.commit()
                self._show_snackbar(f"تم الحفظ! رقم الفاتورة: {bill_number}")
                self._set_status("تم حفظ الفاتورة بنجاح.", "ok")
                self.invoice_items.clear()
                self._rebuild_items_table(); self._recalculate_total()
                self.party_field.value = ""; self.selected_party_guid = None
                self.project_dropdown.value = None; self.selected_project_guid = None
                self.costcenter_dropdown.value = None; self.selected_cc_guid = None
                self.notes_field.value = ""
                self.page.update()
            else:
                self.cn.rollback()
                self._show_snackbar("تم الاختبار بنجاح")
                self._set_status("اختبار (Rollback) ناجح.", "info")
        except Exception as ex:
            try: self.cn.rollback()
            except: pass
            self._show_snackbar(f"خطأ: {ex}")
            self._set_status("حدث خطأ أثناء الحفظ.", "err")

    def _reserve_bill_number(self, cur):
        # جرّب Sequence أولاً
        try:
            cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
            return cur.fetchone()[0]
        except:
            # لكل نمط فقط
            cur.execute("SELECT ISNULL(MAX(BillNumber),0)+1 FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK) WHERE MainGuide = ?", (self.current_billtype,))
            return cur.fetchone()[0]

# ---------- App entry ----------
def main(page: ft.Page):
    POSApp(page)

if __name__ == "__main__":
    ft.app(target=main, view=ft.AppView.WEB_BROWSER)