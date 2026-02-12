
# -*- coding: utf-8 -*-
from .sqlhelpers import _table_cols, _pick
from .utils import _clean_ids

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
