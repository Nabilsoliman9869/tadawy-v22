# -*- coding: utf-8 -*-
"""
config.py — النسخة النهائية
- لا نُعرِّف مجموعات المواد ولا المخازن هنا. تُقرأ ديناميكيًا من TBL125 حسب المستخدم والـ Role.
- لو لم يُضبط STORE_GROUP للمستخدم/الدور في TBL125، سيمنع الحفظ برسالة واضحة.
"""

# ========= اتصال قاعدة البيانات =========
DRIVER = "{ODBC Driver 17 for SQL Server}"
SERVER = ".,1477"
DB     = "ElTadawy2025"
USER   = "sa"           # (عادةً: sa) — اسم المستخدم في SQL
PASS   = "123"    # كلمة المرور

CONN_STR = (
    f"DRIVER={DRIVER};SERVER={SERVER};DATABASE={DB};"
    f"UID={USER};PWD={PASS};TrustServerCertificate=yes;Connection Timeout=10;"
)

# بديل مختصر (لو تحب تحط السلسلة يدويًا مباشرة):
# CONN_STR = "DRIVER={ODBC Driver 17 for SQL Server};SERVER=26.247.132.18,1477;DATABASE=ElTadawy2025;UID=Sa;PWD=Admin@123;TrustServerCertificate=yes;Connection Timeout=10;"

# ========= ثوابت عامة =========
# ضع الـ GUID الحقيقي الخاص بـ TBL022.MainGuide الذي تعتمد عليه فواتير/تذاكر الدخول:
MAIN_GUID_ADMISSION = "710B78C2-77FD-4EDE-9879-E32543D28690"

# ========= الأدوار =========
ROLE_PHARM = "PHARM"  # صيدلية
ROLE_SUPP  = "SUPP"   # مستلزمات
ROLE_LAB   = "LAB"    # تحاليل
ROLE_SERV  = "SERV"   # خدمات
ROLE_POS = "POS"  # نقاط البيع
ROLE_RECP  = "RECP"   # <<<<<< تمت الإضافة (الاستقبال)
# ========= TypeGUIDs =========
# صيدلية
TYPEGUID_PHARM_ISSUE  = "FDA98776-52A9-4859-BA5F-EDBE6CED8280"  # صرف صيدلية
TYPEGUID_PHARM_RETURN = "0B612886-F4FA-4ED3-8CA0-5F74BECFB169"  # مرتجع صيدلية

# تحاليل
TYPEGUID_LAB_ISSUE    = "15A97CE8-BD53-4B1E-A9D3-89C1935C0E35"  # صرف تحاليل
TYPEGUID_LAB_RETURN   = "BB182475-FD08-4BB6-A26E-0E1E42F078BD"  # مرتجع تحاليل

# خدمات
TYPEGUID_SERV_ISSUE   = "0F52B174-63D2-41F6-B57E-EB1473EF1625"  # صرف خدمات
TYPEGUID_SERV_RETURN  = "700527B6-A6B2-404C-871C-AAF7CF9479B5"  # مرتجع خدمات

# مستلزمات
TYPEGUID_SUPP_ISSUE   = "92B1A81C-8A6F-4F05-AADC-863918B2AFDA"  # صرف مستلزمات
TYPEGUID_SUPP_RETURN  = "FE750464-C71D-4A99-9F55-88AA7F4194F6"  # مرتجع مستلزمات

# ملاحظة:
# - لا نضبط Stores هنا. الـ Store يُجلب من TBL125.STORE_GROUP للمستخدم/الدور.
# - مجموعات المواد (Item_Group) أيضًا تُجلب من TBL125 لنفس المستخدم/الدور.
