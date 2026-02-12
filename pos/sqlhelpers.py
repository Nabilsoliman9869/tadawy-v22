
# -*- coding: utf-8 -*-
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
