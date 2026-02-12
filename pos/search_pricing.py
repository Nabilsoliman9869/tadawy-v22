
# -*- coding: utf-8 -*-
from decimal import Decimal
from .sqlhelpers import _table_cols, _pick
from .utils import quantize2, _clean_ids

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
