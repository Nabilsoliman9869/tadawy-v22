# -*- coding: utf-8 -*-
"""
pos_helpers.py — لوجيك نقاط البيع (POS) مستقل تمامًا
- يجلب صلاحيات المستخدم من TBL125 (الأنماط/مجموعات الأصناف/المخازن/المشروعات/مراكز الكلفة)
- يبحث المتعاملين TBL016، والأصناف TBL007 (بالمجموعات)
- يحسب الأعمدة الصحيحة للأسعار ديناميكيًا من TBL020/TBL017 أو يسقط على أعمدة شائعة
- حفظ إلى TBL022/TBL023 (إن رغبت تستخدمه من الواجهة)
"""

import re
import logging
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from typing import Dict, List, Tuple, Iterable
from datetime import datetime

from db_core import get_conn
from config import CONN_STR

# ======== إعدادات التسعير ========
PRICE_Q = Decimal("0.01")
PRICING_POLICY = "LINE_HALF_UP"  # أو INVOICE_HALF_UP / *_BANKERS

def _q2(x: Decimal) -> Decimal:
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x)).quantize(PRICE_Q, rounding=mode)

# ======== أدوات صغيرة ========
_GUID = r"[0-9A-Fa-f]{8}-([0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}"

def _is_guid(s: str) -> bool:
    return bool(s and re.fullmatch(_GUID, str(s).strip()))

def _extract_guid(s: str) -> str:
    if not s: return ""
    m = re.search(_GUID, str(s))
    return m.group(0) if m else ""

def _table_cols(cn, table) -> Dict[str, str]:
    cur = cn.cursor()
    cur.execute("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?)", (f"dbo.{table}",))
    return {r[0].lower(): r[0] for r in cur.fetchall()}

def _pick(cols_map: Dict[str,str], *cands) -> str | None:
    for c in cands:
        if c and c.lower() in cols_map: return cols_map[c.lower()]
    return None

def _clean_ids(seq: Iterable[str] | None) -> List[str]:
    return [str(x).strip() for x in (seq or []) if x and str(x).strip().upper() not in ("", "NONE", "NULL")]

def _split_ids(value: str | None) -> List[str]:
    if not value: return []
    txt = str(value)
    for sep in [';', ' ', '\n', '\t']: txt = txt.replace(sep, ',')
    return [p.strip() for p in txt.split(',') if p.strip()]

# ======== جلب صلاحيات المستخدم (ACL) من TBL125 ========
def fetch_acl(user_guide: str) -> Dict[str, List[str]]:
    """
    يرجّع:
      {
        "BillKinds":   [guid...],   # أنماط مسموحة (TBL020.CardGuide)
        "ItemGroups":  [guid...],   # مجموعات أصناف POS
        "AgentGroups": [guid...],
        "StoreGroups": [guid or name...],
        "Projects":    [guid or name...],
        "CostCenters": [guid or name...],
      }
    """
    ug = _extract_guid(user_guide)
    acl = {k:set() for k in ("BillKinds","ItemGroups","AgentGroups","StoreGroups","Projects","CostCenters")}
    cn = get_conn(CONN_STR)
    if not cn: return {k:[] for k in acl}

    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT Item_Group, Bill_kind, AGENT_GROUP, STORE_GROUP, Pojects, CostCenters
            FROM dbo.TBL125 WITH (NOLOCK)
            WHERE MainGuide = TRY_CONVERT(uniqueidentifier, ?)
        """, (ug,))
        for r in cur.fetchall():
            if getattr(r,"Bill_kind",None):   acl["BillKinds"].add(str(r.Bill_kind))
            if getattr(r,"Item_Group",None):  acl["ItemGroups"].add(str(r.Item_Group))
            if getattr(r,"AGENT_GROUP",None): acl["AgentGroups"].add(str(r.AGENT_GROUP))
            for tok in _split_ids(getattr(r,"STORE_GROUP",None)):  acl["StoreGroups"].add(tok)
            for pid in _split_ids(getattr(r,"Pojects",None)):      acl["Projects"].add(pid)
            for cid in _split_ids(getattr(r,"CostCenters",None)):  acl["CostCenters"].add(cid)
    except Exception as ex:
        logging.error("fetch_acl error: %s", ex)
    finally:
        try: cn.close()
        except: pass

    return {k:list(v) for k,v in acl.items()}

def fetch_user_billtypes(user_guide: str):
    """أنماط المستخدم (TBL020) عبر TBL125.Bill_kind"""
    ug = _extract_guid(user_guide)
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT DISTINCT t.CardGuide, t.InvoiceName,
                            t.DefaultStore, t.DefaultCurrency, t.DefaultGroup, t.AgentsGroup,
                            t.PriceType, t.PriceType2
            FROM dbo.TBL020 t
            JOIN dbo.TBL125 a ON a.Bill_kind = t.CardGuide
            WHERE a.MainGuide = TRY_CONVERT(uniqueidentifier, ?)
            ORDER BY t.InvoiceName
        """, (ug,))
        return cur.fetchall()
    finally:
        try: cn.close()
        except: pass

# ======== لوك أب: مخازن/عملات/مشروعات/مراكز كلفة/عملاء ========
def fetch_stores(allowed_stores=None):
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        cols = _table_cols(cn, 'TBL008')
        id_col = _pick(cols,'CardGuide','ID','Guid','GUID')
        if not id_col: return []
        name_candidates = ['WarehouseName','LatinName','ArabicName','Name','ArName','EngName']
        name_cols = [cols[c.lower()] for c in name_candidates if c.lower() in cols]
        name_expr = "COALESCE(" + ",".join(name_cols) + f", CAST({id_col} AS nvarchar(36)))" if name_cols else f"CAST({id_col} AS nvarchar(36))"
        where, params = "", []
        tokens = _clean_ids(allowed_stores) if allowed_stores is not None else None
        if tokens:
            marks = ",".join("?" for _ in tokens)
            conds = [f"{id_col} IN ({marks})"]; params += tokens
            for nc in name_cols:
                conds.append(f"{nc} IN ({marks})"); params += tokens
            where = "WHERE (" + " OR ".join(conds) + ")"
        cur = cn.cursor()
        cur.execute(f"SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_expr} AS N FROM dbo.TBL008 WITH(NOLOCK) {where} ORDER BY N", params)
        return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]
    finally:
        try: cn.close()
        except: pass

def fetch_currencies():
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        cur = cn.cursor()
        cur.execute("""
            SELECT CAST(CardGuide AS nvarchar(36)) AS Id,
                   COALESCE(CurrencyName,LatinName,CurrencyShortcut,CAST(CardGuide AS nvarchar(36))) AS N
            FROM dbo.TBL001 WITH (NOLOCK) ORDER BY N
        """)
        return [(str(r.Id), str(r.N or '')) for r in cur.fetchall()]
    finally:
        try: cn.close()
        except: pass

def fetch_projects(allowed=None):
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        id_col, name_col = "CardGuide", "ProjectName"
        where, params = "", []
        if allowed is not None:
            tokens = _clean_ids(allowed)
            if not tokens: return []
            marks = ",".join("?" for _ in tokens)
            where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
            params = tokens + tokens
        cur = cn.cursor()
        cur.execute(f"SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N FROM dbo.TBL049 WITH(NOLOCK) {where} ORDER BY N", params)
        return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]
    finally:
        try: cn.close()
        except: pass

def fetch_costcenters(allowed=None):
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        id_col, name_col = "CardGuide", "CostCenter"
        where, params = "", []
        if allowed is not None:
            tokens = _clean_ids(allowed)
            if not tokens: return []
            marks = ",".join("?" for _ in tokens)
            where = f"WHERE (CAST({id_col} AS nvarchar(36)) IN ({marks}) OR {name_col} IN ({marks}))"
            params = tokens + tokens
        cur = cn.cursor()
        cur.execute(f"SELECT TOP 300 CAST({id_col} AS nvarchar(36)) AS Id, {name_col} AS N FROM dbo.TBL005 WITH(NOLOCK) {where} ORDER BY N", params)
        return [(str(r.Id), str(getattr(r,'N','') or '')) for r in cur.fetchall()]
    finally:
        try: cn.close()
        except: pass

def fetch_parties_by_group(agent_groups: List[str] | None):
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
        where, params = "", []
        if agent_groups:
            ids = _clean_ids(agent_groups)
            if ids:
                marks = ",".join("?" for _ in ids)
                where = f"WHERE MainGroupGuide IN ({marks})"; params = ids
        cur = cn.cursor()
        cur.execute(f"""
            SELECT TOP 400 CAST(CardGuide AS nvarchar(36)) AS Id,
                   COALESCE(AgentName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
            FROM dbo.TBL016 WITH (NOLOCK) {where} ORDER BY N
        """, params)
        return [(str(r.Id), str(r.N or '')) for r in cur.fetchall()]
    finally:
        try: cn.close()
        except: pass

# ======== التسعير الديناميكي ========
def _resolve_price_columns(billtype_guid: str) -> List[str]:
    if not billtype_guid: return []
    cn = get_conn(CONN_STR)
    if not cn: return []
    out = []
    try:
        cur = cn.cursor()
        cur.execute("SELECT PriceType, PriceType2 FROM dbo.TBL020 WITH (NOLOCK) WHERE CardGuide = ?", (billtype_guid,))
        row = cur.fetchone()
        types = []
        for v in (getattr(row,'PriceType',None), getattr(row,'PriceType2',None)) if row else []:
            try:
                if v is not None: types.append(int(v))
            except: pass
        price_cols = []
        if types:
            marks = ",".join("?" for _ in types)
            cur.execute(f"SELECT PriceColumnName FROM dbo.TBL017 WITH (NOLOCK) WHERE PriceOrder IN ({marks}) ORDER BY PriceOrder", types)
            price_cols = [str(r.PriceColumnName).strip() for r in cur.fetchall() if getattr(r,'PriceColumnName',None)]
        cols007 = _table_cols(cn, 'TBL007')
        out = [cols007[c.lower()] for c in price_cols if c and c.lower() in cols007]
        if not out:
            # fallback أعمدة شائعة
            for cand in ('EndUserPrice','AgentPrice','WholePrice','EndUserPrice2','WholePrice2','AgentPrice2','SalesPrice','UnitPrice','Price'):
                if cand.lower() in cols007: out.append(cols007[cand.lower()])
    finally:
        try: cn.close()
        except: pass
    # unique
    seen=set(); keep=[]
    for c in out:
        if c not in seen: keep.append(c); seen.add(c)
    return keep

def get_price_for_product(product_guid: str, billtype_guid: str) -> Decimal:
    cols = _resolve_price_columns(billtype_guid)
    cn = get_conn(CONN_STR)
    if not cn: return Decimal('0.00')
    try:
        cols007 = _table_cols(cn, 'TBL007')
        id_col = _pick(cols007, 'CardGuide','ProductID','ID','Guid')
        if not id_col: return Decimal('0.00')
        price_expr = ("COALESCE(" + ", ".join(cols) + ", 0)") if cols else ("COALESCE(" + (cols007.get('enduserprice') or '0') + ",0)" if 'enduserprice' in cols007 else "0")
        sql = f"SELECT CAST({price_expr} AS float) AS P FROM dbo.TBL007 WITH (NOLOCK) WHERE {id_col} = ?"
        cur = cn.cursor(); cur.execute(sql, (product_guid,))
        r = cur.fetchone()
        return _q2(Decimal(str(getattr(r,'P',0) or 0))) if r else Decimal('0.00')
    finally:
        try: cn.close()
        except: pass

# ======== بحث الأصناف ========
def search_items(query: str, item_groups: List[str] | None, limit=80, billtype_guid: str | None = None) -> List[Tuple[str,str,Decimal]]:
    cn = get_conn(CONN_STR)
    if not cn: return []
    try:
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
        bc_expr   = "COALESCE(" + ",".join(bc_cols)   + f", CAST({id_col} AS nvarchar(36)))" if bc_cols   else f"CAST({id_col} AS nvarchar(36))"

        where, params = "1=1", []
        likes = (name_cols or []) + (bc_cols or [])
        if likes:
            like_expr = " OR ".join([f"{c} LIKE ?" for c in likes])
            where = f"({like_expr})"; params = [f"%{query}%"]*len(likes)

        ig = _clean_ids(item_groups)
        if ig and group_col:
            marks = ",".join("?" for _ in ig)
            where += f" AND {group_col} IN ({marks})"
            params.extend(ig)

        price_cols = _resolve_price_columns(billtype_guid) if billtype_guid else []
        select_price = f", COALESCE({', '.join(price_cols)}, 0) AS PriceResolved" if price_cols else ""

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
            nm = str(getattr(r,'N','') or ''); bc = str(getattr(r,'BC','') or '')
            disp = nm if (not bc) or (bc.strip().lower()==nm.strip().lower()) else f"{nm} [{bc}]"
            if price_cols: price = _q2(Decimal(str(getattr(r,'PriceResolved',0) or 0)))
            else:          price = get_price_for_product(str(r.ProductGuide), billtype_guid or "")
            out.append((str(r.ProductGuide), disp, price))
        return out
    finally:
        try: cn.close()
        except: pass

def find_product_by_code_or_barcode(key: str, item_groups: List[str] | None):
    cn = get_conn(CONN_STR)
    if not cn: return None
    try:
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
        ids = _clean_ids(item_groups)
        if ids and group_col:
            marks = ",".join("?" for _ in ids)
            where += f" AND {group_col} IN ({marks})"; params += ids
        sql = f"""
            SELECT TOP 1 CAST({id_col} AS nvarchar(36)) AS ProductGuide, {name_expr} AS N
            FROM dbo.TBL007 WITH (NOLOCK)
            WHERE {where}
        """
        cur = cn.cursor(); cur.execute(sql, params)
        r = cur.fetchone()
        return (str(r.ProductGuide), str(getattr(r,'N', str(r.ProductGuide)))) if r else None
    finally:
        try: cn.close()
        except: pass

# ======== ترقيم فواتير POS (لكل نمط) ========
def reserve_bill_number(cur, billtype_guid: str) -> int:
    try:
        cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
        return int(cur.fetchone()[0])
    except:
        cur.execute("SELECT ISNULL(MAX(BillNumber),0)+1 FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK) WHERE MainGuide = ?", (billtype_guid,))
        return int(cur.fetchone()[0])

# ======== حفظ POS إلى TBL022/023 ========
def save_pos_invoice(
    billtype_guid: str,
    store_guid: str,
    currency_guid: str,
    party_guid: str,
    items: List[Dict],            # [{guid,name,qty,price,total}, ...]
    notes: str | None = None,
    costcenter: str | None = None,
    project: str | None = None,
    do_commit: bool = True
) -> int | None:
    """
    يرجّع BillNumber لو تمّ الحفظ (أو None عند الفشل).
    """
    if not items: return None
    cn = get_conn(CONN_STR)
    if not cn: return None
    try:
        cur = cn.cursor()

        # أعمدة المخزن (ديناميكيًا)
        cols_022 = _table_cols(cn, 'TBL022')
        header_store_col = _pick(cols_022, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreGuide'
        cols_023 = _table_cols(cn, 'TBL023')
        detail_store_col = _pick(cols_023, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreID'

        bill_number = reserve_bill_number(cur, billtype_guid)
        bill_guid   = str(uuid.uuid4())
        now = datetime.now()

        # الرأس
        cur.execute(f"""
            INSERT INTO dbo.TBL022(
                MainGuide, CardGuide, AgentGuide, BillDate, CurrencyGuide, {header_store_col}, PayMethod,
                BillNumber, PostToAccount, Posted, Notes, CostCenter, Project
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (billtype_guid, bill_guid, party_guid, now, currency_guid, store_guid, 2,
              bill_number, None, 1, notes, costcenter, project))

        # السطور
        for it in items:
            q = float(it["qty"])
            p = _q2(Decimal(str(it["price"])))
            t = _q2(Decimal(str(it["total"])))
            cur.execute(f"""
                INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {detail_store_col}, SalesPrice)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (bill_guid, q, float(t), it["guid"], store_guid, float(p)))

        if do_commit:
            cn.commit()
        else:
            cn.rollback()
        return bill_number
    except Exception as ex:
        try: cn.rollback()
        except: pass
        logging.error("save_pos_invoice error: %s", ex)
        return None
    finally:
        try: cn.close()
        except: pass
