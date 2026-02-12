
# -*- coding: utf-8 -*-
from .utils import _split_ids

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
