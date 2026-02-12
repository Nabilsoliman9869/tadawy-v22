# reports_acl.py
# -*- coding: utf-8 -*-
import re

def _parse_tokens(s: str):
    if not s:
        return []
    txt = s.replace("\n", ",").replace(";", ",").replace("|", ",")
    return [t.strip() for t in txt.split(",") if t.strip()]

def get_user_reports(cn, user_guide: str, roles: list[str]) -> list[dict]:
    """
    منطق مبسّط ومستقر:
      - لو ReportsOverride للمستخدم غير فارغ: نستخدمه كقائمة نهائية لأكواد التقارير.
      - لو فارغ: نرجع افتراضات الأدوار من TBLRPT_ROLE_DEFAULTS.
    نرجع [{"code": "...", "name": "..."}, ...]
    """
    if not cn or not user_guide:
        return []

    cur = cn.cursor()

    # جرّب Overrides أولاً
    cur.execute("""
        SELECT ReportsOverride
        FROM dbo.TBL125 WITH (NOLOCK)
        WHERE CONVERT(varchar(36), MainGuide) = ?
    """, (user_guide,))
    rows = cur.fetchall()
    overrides_tokens = []
    for r in rows:
        if r and r[0]:
            overrides_tokens += _parse_tokens(str(r[0]))

    # جدول الأسماء
    name_map = {}

    if overrides_tokens:
        # استخدم الأكواد كما هي (Whitelist)
        codes = {tok.upper() for tok in overrides_tokens if tok.strip()}
        if codes:
            marks = ",".join("?" for _ in codes)
            cur.execute(f"""
                SELECT UPPER(ReportCode) AS C, ISNULL(ReportName, ReportCode) AS N
                FROM dbo.TBLRPT_ROLE_DEFAULTS WITH (NOLOCK)
                WHERE UPPER(ReportCode) IN ({marks})
            """, list(codes))
            for c, n in cur.fetchall():
                name_map[str(c).upper()] = str(n)

            # شيّد النتيجة باسم أو الكود نفسه
            out = [{"code": c, "name": name_map.get(c, c)} for c in sorted(codes)]
            # ترتيب أبجدي بالاسم
            out.sort(key=lambda x: x["name"])
            return out

    # لو ما فيش Overrides => افتراضات الدور
    if not roles:
        return []

    marks = ",".join("?" for _ in roles)
    cur.execute(f"""
        SELECT DISTINCT UPPER(ReportCode) AS C, ISNULL(ReportName, ReportCode) AS N
        FROM dbo.TBLRPT_ROLE_DEFAULTS WITH (NOLOCK)
        WHERE UPPER(Role) IN ({marks})
    """, [r.upper() for r in roles])
    base = []
    for c, n in cur.fetchall():
        base.append({"code": str(c).upper(), "name": str(n)})
    base.sort(key=lambda x: x["name"])
    return base
