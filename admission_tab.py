# -*- coding: utf-8 -*-
import uuid, logging
from datetime import datetime
from decimal import Decimal
import flet as ft
import pyodbc

from db_core import get_conn
from config import CONN_STR

# ========= ثوابت (مطابقة لما كان في نسخة Tkinter) =========
MAIN_GUID_ADMISSION = "710B78C2-77FD-4EDE-9879-E32543D28690"   # MainGuide للحجز الداخلي (TBL022)
PROJECT_GUID_CARE   = "3378B434-CCC2-4C89-94C7-42D81C2197F9"   # رعاية
PROJECT_GUID_OPER   = "8CA301E4-CF7A-49A8-AF60-A83857CC96EB"   # عمليات
FLOOR_GROUP_GUID    = "8f3f716c-cdaf-485f-b3de-90288b413afe"
FLOOR_DEFAULT_GUID  = "955873ce-e5be-4b61-aa47-a7aed3915fda"
ROOMS_MAINCOSTCENTER_GUID = "2F6C85CD-9EDA-41B8-B502-672961EAB88A"
CAT01_GUID_CASH     = "1df810ce-afa2-4546-8ca7-423adf22f381"
CAT01_GUID_CONTRACT = "ba9f7d47-49c0-44b3-9713-23e77588c548"
CAT02_GUID_HOSPITAL = "1716c467-906b-42cd-ae2b-62568dc6506a"
CAT02_GUID_DOCTOR   = "81654f15-55dc-4193-9dd4-9aff0f7be2f7"
OPTYPE_MAIN_GUID    = "302468A3-F2A9-4943-8BFA-0BEAEA6E549A"
DOCTOR_MAINAGENT_GUID = "964E007B-9AFF-4FFD-B2AC-5FCC792167AA"
AGENT_MAINGROUP_GUIDS = (
    "88F98499-4D12-4458-AA5B-13ED4E8A063D",
    "73B31CE0-9CC5-4C0E-A4E6-661A159C17BE",
    "4BBBAB8C-24C4-474D-B681-8B2D3A4EE704",
)
STORE_GUID_FIXED    = "8AEF478B-A898-4DB8-A397-8034D365A33B"
CURRENCY_GUID       = "4B41A4C3-E5B3-4D7A-9D9E-7F72915144A0"

# ========= أدوات صغيرة =========
def _snack(page: ft.Page, msg: str, ok: bool=False):
    page.snack_bar = ft.SnackBar(ft.Text(msg), bgcolor=(ft.Colors.GREEN_100 if ok else ft.Colors.RED_100))
    page.snack_bar.open = True
    page.update()

def _scalar(cur, sql, params=()):
    cur.execute(sql, params)
    r = cur.fetchone()
    return (r[0] if r else None)

def _like(q: str) -> str:
    return f"%{q or ''}%"

# ========= تحميل بيانات =========
def _search_patients(cn: pyodbc.Connection, q: str, limit=50):
    name_expr = ("COALESCE(AgentName, RTRIM(LTRIM(COALESCE(FirstName + N' ', N'') + "
                 "COALESCE(FatherName + N' ', N'') + COALESCE(LastName, N''))), LatinName)")
    sql = f"""
        SELECT TOP (?)
            CAST(CardGuide AS nvarchar(36)) AS G,
            {name_expr} AS N,
            CAST(CardNumber AS nvarchar(50)) AS CardNumber,
            CAST(IDNumber   AS nvarchar(50)) AS IDNumber,
            CAST(Mobile     AS nvarchar(50)) AS Mobile
        FROM dbo.TBL016 WITH (NOLOCK)
        WHERE ({name_expr} LIKE ? OR ISNULL(CardNumber,'') LIKE ? OR ISNULL(IDNumber,'') LIKE ? OR ISNULL(Mobile,'') LIKE ?)
        ORDER BY {name_expr}
    """
    cur = cn.cursor()
    cur.execute(sql, (int(limit), _like(q), _like(q), _like(q), _like(q)))
    out = []
    for r in cur.fetchall():
        out.append((str(r.G),
                    str(getattr(r,"N","") or ""),
                    str(getattr(r,"CardNumber","") or ""),
                    str(getattr(r,"IDNumber","") or ""),
                    str(getattr(r,"Mobile","") or "")))
    return out

def _load_floors(cn):
    sql = """
      SELECT CardGuide, CardName
      FROM dbo.TBL081 WITH (NOLOCK)
      WHERE CategoryType = ?
      ORDER BY CASE WHEN CardGuide=? THEN 0 ELSE 1 END, CardName
    """
    cur = cn.cursor()
    cur.execute(sql, (FLOOR_GROUP_GUID, FLOOR_DEFAULT_GUID))
    return [(str(r.CardGuide), str(getattr(r,"CardName","") or "")) for r in cur.fetchall()]

def _load_rooms(cn, floor_guid: str):
    sql = """
    SELECT b.CardGuide, b.CostCenter
    FROM dbo.TBL005 AS b WITH (NOLOCK)
    WHERE b.FlorNo = ? AND b.MainCostCenter = ?
      AND NOT EXISTS (
          SELECT 1 FROM dbo.TBL022 AS h WITH (NOLOCK)
          WHERE h.CostCenter = b.CardGuide AND h.LockRelations = 0 AND h.MainGuide = ?
      )
    ORDER BY b.CostCenter
    """
    cur = cn.cursor()
    cur.execute(sql, (floor_guid, ROOMS_MAINCOSTCENTER_GUID, MAIN_GUID_ADMISSION))
    return [(str(r.CardGuide), str(getattr(r,"CostCenter","") or "")) for r in cur.fetchall()]

def _load_operation_types(cn):
    sql = "SELECT CardGuide, GroupName FROM dbo.TBL006 WITH (NOLOCK) WHERE MainGuide = ? ORDER BY GroupName"
    cur = cn.cursor()
    cur.execute(sql, (OPTYPE_MAIN_GUID,))
    return [(str(r.CardGuide), str(getattr(r,"GroupName","") or "")) for r in cur.fetchall()]

def _load_doctors(cn, optype_guid: str):
    if not optype_guid:
        return []
    sql = """
        SELECT TOP 100 T16.CardGuide,
               COALESCE(T16.AgentName,
                        RTRIM(LTRIM(COALESCE(T16.FirstName + N' ', N'') +
                                   COALESCE(T16.FatherName + N' ', N'') +
                                   COALESCE(T16.LastName, N''))),
                        T16.LatinName) AS DoctorName
        FROM dbo.TBL016 AS T16 WITH (NOLOCK)
        INNER JOIN dbo.TBL006 AS T06 WITH (NOLOCK)
             ON T16.GroupItem001 = T06.CardGuide
        WHERE T16.MainGroupGuide = ?
          AND T16.GroupItem001 IS NOT NULL
          AND T06.MainGuide = ?
          AND T16.GroupItem001 = ?
        ORDER BY DoctorName
    """
    cur = cn.cursor()
    cur.execute(sql, (DOCTOR_MAINAGENT_GUID, OPTYPE_MAIN_GUID, optype_guid))
    return [(str(r.CardGuide), str(getattr(r,"DoctorName","") or "")) for r in cur.fetchall()]

def _load_contract_agents(cn, q: str=None, limit=100):
    name_expr = ("COALESCE(AgentName, RTRIM(LTRIM(COALESCE(FirstName + N' ', N'') + "
                 "COALESCE(FatherName + N' ', N'') + COALESCE(LastName, N''))), LatinName)")
    cur = cn.cursor()
    if q:
        sql = f"""
          SELECT TOP (?) CardGuide, {name_expr} AS N
          FROM dbo.TBL016 WITH (NOLOCK)
          WHERE MainGroupGuide IN (?,?,?) AND {name_expr} LIKE ?
          ORDER BY {name_expr}
        """
        cur.execute(sql, (int(limit), *AGENT_MAINGROUP_GUIDS, _like(q)))
    else:
        sql = f"""
          SELECT TOP (?) CardGuide, {name_expr} AS N
          FROM dbo.TBL016 WITH (NOLOCK)
          WHERE MainGroupGuide IN (?,?,?)
          ORDER BY {name_expr}
        """
        cur.execute(sql, (int(limit), *AGENT_MAINGROUP_GUIDS))
    return [(str(r.CardGuide), str(getattr(r,"N","") or "")) for r in cur.fetchall()]

def _patient_mainagent(cn, pat_guid: str):
    cur = cn.cursor()
    cur.execute("SELECT MainAgent FROM dbo.TBL016 WITH (NOLOCK) WHERE CardGuide=?", (pat_guid,))
    r = cur.fetchone()
    return str(r[0]) if r and r[0] else None

def _next_bill_number(cn, main_guide: str) -> int:
    cur = cn.cursor()
    cur.execute("SELECT ISNULL(MAX(TRY_CONVERT(INT,BillNumber)),0)+1 FROM dbo.TBL022 WITH (UPDLOCK,HOLDLOCK) WHERE MainGuide=?", (main_guide,))
    r = cur.fetchone()
    return int(r[0] if r and r[0] else 1)

# ========= “نمط الحجز” بنفس آلية POS =========
def get_admission_kind_for_user(cn, user_guide: str) -> str:
    """
    1) نحترم الـ MainGuide الثابت للحجز الداخلي
    2) ولو حبيت تقلّد أسلوب POS: يمكن لاحقًا قراءة عمود مخصص من TBL125 (إن وُجد) أو fallback بالبحث في TBL020
    """
    return MAIN_GUID_ADMISSION

# ========= واجهة Flet =========
def make_admission_tab(page: ft.Page, current_user: dict) -> ft.Control:
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Text("لا يوجد اتصال بقاعدة البيانات.", color=ft.Colors.RED)

    # ============ حالة الشاشة ============
    header = {
        "patient_guid": None,
        "patient_name": "",
        "bill_kind":    get_admission_kind_for_user(cn, current_user.get("UsGuide")),
        "project":      None,  # يتحدد من (رعاية/عمليات)
        "optype":       None,
        "doctor":       None,
        "cat01":        None,  # نقدي/جهات
        "cat02":        None,  # مستشفى/طبيب
        "floor":        None,
        "room":         None,
        "agent1":       None,  # الجهة في حالة "جهات"
        "notes":        "",
    }

    # ============ عناصر واجهة ============
    bill_kind_txt = ft.Text(header["bill_kind"] or "—", size=12, color=ft.Colors.GREY_700)

    # بحث المريض
    tf_patient = ft.TextField(label="المريض (اسم/ملف/هوية/جوال)", width=480, on_change=lambda e: do_search_patients())
    lv_patients = ft.ListView(visible=False, height=180, spacing=4, padding=6)
    txt_patient_info = ft.Text("—")

    # تصنيف الدخول
    chk_care = ft.Checkbox(label="رعاية", value=False)
    chk_oper = ft.Checkbox(label="عمليات", value=False)

    # عمليات: نهارية/مبيت + نوع العملية + الطبيب
    rg_day = ft.RadioGroup(
        content=ft.Row([ft.Radio(value="day", label="نهارية"), ft.Radio(value="stay", label="مبيت")]),
        value="day"
    )
    dd_optype = ft.Dropdown(label="نوع العملية", width=300)
    dd_doctor = ft.Dropdown(label="الطبيب", width=300)

    # التصنيف المالي
    chk_cash     = ft.Checkbox(label="نقدي", value=False)
    chk_contract = ft.Checkbox(label="جهات", value=False)
    dd_agent1    = ft.Dropdown(label="الجهة (إن وُجدت)", width=360, visible=False)

    # المكان (يظهر عند رعاية أو مبيت)
    dd_floor = ft.Dropdown(label="الطابق", width=280)
    dd_room  = ft.Dropdown(label="الغرفة/السرير", width=280)
    btn_load_rooms = ft.FilledButton("تحميل الغرف المتاحة")

    # تصنيف العلاقة
    chk_hosp = ft.Checkbox(label="حالة مستشفى", value=False)
    chk_doc  = ft.Checkbox(label="حالة طبيب", value=False)

    # ملاحظات + أزرار
    tf_notes = ft.TextField(label="ملاحظات", multiline=True, min_lines=3, expand=True)
    txt_status = ft.Text("جاهز.", color=ft.Colors.BLUE_700)
    btn_save  = ft.FilledButton("إنشاء تذكرة الحجز", icon=ft.Icons.SAVE, bgcolor=ft.Colors.GREEN_700, color=ft.Colors.WHITE)

    # ============ تحميل أولي ============
    def load_initial():
        # الطوابق
        floors = _load_floors(cn)
        dd_floor.options = [ft.dropdown.Option(key=g, text=n) for g,n in floors]
        # أنواع العمليات
        opts = _load_operation_types(cn)
        dd_optype.options = [ft.dropdown.Option(key=g, text=n) for g,n in opts]
        # جهات التعاقد
        agents = _load_contract_agents(cn, None, 80)
        dd_agent1.options = [ft.dropdown.Option(key=g, text=n) for g,n in agents]
        page.update()

    # ============ منطق الاختيارات ============
    def _update_project():
        if chk_care.value and not chk_oper.value:
            header["project"] = PROJECT_GUID_CARE
        elif chk_oper.value and not chk_care.value:
            header["project"] = PROJECT_GUID_OPER
        else:
            header["project"] = None

    def _update_cat01():
        if chk_cash.value and not chk_contract.value:
            header["cat01"] = CAT01_GUID_CASH
            dd_agent1.visible = False
        elif chk_contract.value and not chk_cash.value:
            header["cat01"] = CAT01_GUID_CONTRACT
            dd_agent1.visible = True
        else:
            header["cat01"] = None
        page.update()

    def _update_cat02():
        if chk_hosp.value and not chk_doc.value:
            header["cat02"] = CAT02_GUID_HOSPITAL
        elif chk_doc.value and not chk_hosp.value:
            header["cat02"] = CAT02_GUID_DOCTOR
        else:
            header["cat02"] = None

    def _place_visible():
        # يظهر المكان إذا كانت رعاية، أو عمليات + مبيت
        need_place = chk_care.value or (chk_oper.value and rg_day.value == "stay")
        dd_floor.visible = dd_room.visible = btn_load_rooms.visible = need_place
        page.update()

    chk_care.on_change = lambda e: (setattr(chk_oper, "value", False), _update_project(), _place_visible(), page.update())
    chk_oper.on_change = lambda e: (setattr(chk_care, "value", False), _update_project(), _place_visible(), page.update())
    rg_day.on_change   = lambda e: (_place_visible())

    chk_cash.on_change     = lambda e: (setattr(chk_contract, "value", False), _update_cat01())
    chk_contract.on_change = lambda e: (setattr(chk_cash, "value", False), _update_cat01())
    chk_hosp.on_change     = lambda e: (setattr(chk_doc, "value", False), _update_cat02(), page.update())
    chk_doc.on_change      = lambda e: (setattr(chk_hosp, "value", False), _update_cat02(), page.update())

    dd_optype.on_change = lambda e: load_doctors_for(dd_optype.value)
    btn_load_rooms.on_click = lambda e: load_rooms_for(dd_floor.value)

    def load_doctors_for(optype_guid: str):
        dd_doctor.options = []
        rows = _load_doctors(cn, optype_guid)
        dd_doctor.options = [ft.dropdown.Option(key=g, text=n) for g,n in rows] or []
        page.update()

    def load_rooms_for(floor_guid: str):
        if not floor_guid:
            _snack(page, "اختر الطابق أولًا"); return
        rows = _load_rooms(cn, floor_guid)
        dd_room.options = [ft.dropdown.Option(key=g, text=n) for g,n in rows] or []
        page.update()

    # ============ بحث المريض ============
    def do_search_patients():
        q = (tf_patient.value or "").strip()
        lv_patients.controls.clear()
        lv_patients.visible = False
        if len(q) < 2:
            page.update(); return
        rows = _search_patients(cn, q, 40)
        for g, n, card, nid, mob in rows[:20]:
            disp = f"{n} | ملف:{card or '—'} | هوية:{nid or '—'} | جوال:{mob or '—'}"
            lv_patients.controls.append(
                ft.ListTile(title=ft.Text(disp), on_click=lambda e, _g=g, _n=n, _d=disp: pick_patient(_g, _n, _d))
            )
        lv_patients.visible = bool(lv_patients.controls)
        page.update()

    def pick_patient(guid: str, name: str, display: str):
        header["patient_guid"] = guid
        header["patient_name"] = name
        tf_patient.value = name
        txt_patient_info.value = display
        lv_patients.visible = False

        # لو المريض مربوط MainAgent نعبّي الجهة تلقائيًا
        try:
            mainagent = _patient_mainagent(cn, guid)
            if mainagent:
                dd_agent1.value = mainagent
        except:
            pass

        page.update()

    # ============ حفظ ============
    def validate() -> bool:
        if not header["patient_guid"]:
            _snack(page, "اختر المريض."); return False
        _update_project(); _update_cat01(); _update_cat02()
        if not header["project"]:
            _snack(page, "حدد نوع الحجز: رعاية أو عمليات"); return False
        if not header["cat01"]:
            _snack(page, "حدد التصنيف المالي (نقدي/جهات)"); return False
        if not header["cat02"]:
            _snack(page, "حدد (حالة مستشفى) أو (حالة طبيب)"); return False

        need_place = chk_care.value or (chk_oper.value and rg_day.value == "stay")
        if need_place:
            if not dd_floor.value:
                _snack(page, "اختر الطابق"); return False
            if not dd_room.value:
                _snack(page, "اختر الغرفة/السرير"); return False

        if chk_oper.value:
            if not dd_optype.value:
                _snack(page, "اختر تصنيف العملية"); return False
            if not dd_doctor.value:
                _snack(page, "اختر الطبيب"); return False

        if chk_contract.value and not dd_agent1.value:
            _snack(page, "اختر الجهة"); return False

        return True

    def do_save(e):
        if not validate():
            return
        try:
            cn.autocommit = False
            cur = cn.cursor()

            bill_guid = str(uuid.uuid4()).upper()
            bill_date = datetime.now()
            bill_no   = _next_bill_number(cn, header["bill_kind"])

            notes = (tf_notes.value or "").strip()
            proj  = header["project"]
            cat01 = header["cat01"]
            cat02 = header["cat02"]
            floor = dd_floor.value if (chk_care.value or (chk_oper.value and rg_day.value=="stay")) else None
            room  = dd_room.value  if (chk_care.value or (chk_oper.value and rg_day.value=="stay")) else None
            optype= dd_optype.value if chk_oper.value else None
            doctor= dd_doctor.value if chk_oper.value else None
            agent1= dd_agent1.value if chk_contract.value else None

            sql = f"""
                INSERT INTO dbo.TBL022 (
                    CardGuide, MainGuide, BillNumber, BillDate,
                    Project, Category01, Category02, Category05, CostCenter,
                    AgentGuide, ByUser, StoreGuide,
                    Operation_Type, DoctorGuide, AgentGuide001,
                    CurrencyGuide, LockRelations, Notes
                ) VALUES (?,?,?,?, ?,?,?,?, ?,?,?, ?,?,?, ?,?, 0, ?)
            """
            params = (
                bill_guid, header["bill_kind"], str(bill_no), bill_date,
                proj, cat01, cat02, floor, room,
                header["patient_guid"], current_user.get("UsGuide"), STORE_GUID_FIXED,
                optype, doctor, agent1,
                CURRENCY_GUID, notes
            )
            cur.execute(sql, params)
            # نفس الإجراءات اللاحقة من نسخة Tkinter
            cur.execute("EXEC dbo.SP_AddProductGuide ?", (bill_guid,))
            cn.commit()

            txt_status.value = f"تم إنشاء التذكرة رقم {bill_no}"
            _snack(page, f"تم إنشاء تذكرة الحجز رقم: {bill_no}", ok=True)
            page.update()
        except Exception as ex:
            try: cn.rollback()
            except: pass
            logging.exception("Admission save failed")
            _snack(page, f"فشل الحفظ: {ex}")

    btn_save.on_click = do_save

    # ============ بناء التخطيط ============
    load_initial()

    # صف “الهيدر”
    header_row = ft.Row([
        ft.Text("الحجز الداخلي", size=18, weight=ft.FontWeight.BOLD),
        ft.Container(expand=True),
        ft.Text("نمط الحجز (MainGuide):"), bill_kind_txt
    ])

    # صف “المريض”
    patient_block = ft.Column([
        ft.Text("🔍 البحث عن المريض", weight=ft.FontWeight.BOLD),
        ft.Row([tf_patient]),
        ft.Container(
            content=lv_patients, border=ft.border.all(1, ft.Colors.GREY_300),
            border_radius=8, bgcolor=ft.Colors.GREY_50, padding=6
        ),
        txt_patient_info
    ], spacing=8)

    # صف “تصنيف الدخول + التصنيف المالي + العلاقة”
    admission_block = ft.Column([
        ft.Text("1) تصنيف الدخول", weight=ft.FontWeight.BOLD),
        ft.Row([chk_care, chk_oper], spacing=10),
        ft.Container(
            content=ft.Column([
                ft.Text("تفاصيل العمليات", weight=ft.FontWeight.BOLD),
                ft.Row([ft.Text("نوع الإقامة:"), rg_day]),
                ft.Row([dd_optype, dd_doctor])
            ]),
            visible=True, # يُخفى/يظهر منطقيًا حسب الاختيار (يكفينا إظهار دائمًا مع تجاهل القيم لو مش عمليات)
        ),
        ft.Divider(),
        ft.Text("2) التصنيف المالي", weight=ft.FontWeight.BOLD),
        ft.Row([chk_cash, chk_contract]),
        dd_agent1,
        ft.Divider(),
        ft.Text("3) المكان", weight=ft.FontWeight.BOLD),
        ft.Row([dd_floor, dd_room, btn_load_rooms]),
        ft.Divider(),
        ft.Text("4) تصنيف العلاقة", weight=ft.FontWeight.BOLD),
        ft.Row([chk_hosp, chk_doc]),
    ], spacing=6)

    # الملخص/الملاحظات/الحفظ
    summary_block = ft.Column([
        ft.Text("ملخص الحجز / ملاحظات", weight=ft.FontWeight.BOLD),
        tf_notes,
        ft.Row([btn_save, ft.Container(expand=True), txt_status])
    ], spacing=6)

    root = ft.Container(
        padding=12,
        content=ft.Column(spacing=12, controls=[
            header_row,
            patient_block,
            ft.Divider(),
            admission_block,
            ft.Divider(),
            summary_block
        ])
    )
    # إظهار/إخفاء المكان فورًا
    _place_visible()
    return root
