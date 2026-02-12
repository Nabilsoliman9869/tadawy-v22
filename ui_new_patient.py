# ui_new_patient.py
# -*- coding: utf-8 -*-
import logging
import re
import uuid
from datetime import datetime, date

import flet as ft
from db_core import get_conn
from config import CONN_STR

# ثوابت
MAIN_GROUP_GUID = "93043973-A435-49FD-8D66-33BBA2E3F05B"
ACCOUNT_ID      = "B35B1529-015F-4E12-AAFB-4DFB8410111F"

# TBL081: CategoryType
CATTYPE_GENDER = "EA9794BD-82A1-40EA-BE12-042F21CD943D"   # الجنس -> Category04
CATTYPE_NAT    = "429445A0-DDF4-44F1-A322-88538542BCA7"   # الجنسية -> Category03


# ====== مساعدات ======
def _snack(page: ft.Page, msg: str, ok: bool = False):
    page.snack_bar = ft.SnackBar(
        ft.Text(msg),
        bgcolor=(ft.Colors.GREEN_100 if ok else ft.Colors.RED_100),
    )
    page.snack_bar.open = True
    page.update()


def _parse_birth_loose(s: str) -> date | None:
    """YYYY-MM-DD | DD/MM/YYYY | YYYY  -> date(YYYY,1,1) عند السنة فقط."""
    s = (s or "").strip()
    if not s:
        return None
    # سنة فقط
    if re.fullmatch(r"\d{4}", s):
        y = int(s)
        if y < 1900 or y > 2100:
            raise ValueError("سنة الميلاد غير منطقية.")
        return date(y, 1, 1)
    # YYYY-MM-DD
    try:
        dt = datetime.strptime(s, "%Y-%m-%d")
        return date(dt.year, dt.month, dt.day)
    except:
        pass
    # DD/MM/YYYY
    try:
        dt = datetime.strptime(s, "%d/%m/%Y")
        return date(dt.year, dt.month, dt.day)
    except:
        pass
    raise ValueError("صيغة تاريخ الميلاد غير صحيحة. استخدم YYYY-MM-DD أو DD/MM/YYYY أو سنة فقط (مثل 2010).")


def _birth_from_egypt_id(nid: str) -> date:
    """يستخرج تاريخ الميلاد من الرقم القومي المصري (14 رقم)."""
    nid = (nid or "").strip()
    if not re.fullmatch(r"\d{14}", nid):
        raise ValueError("الرقم القومي يجب أن يكون 14 رقمًا.")
    cent = int(nid[0])  # 2 للقرن 1900، 3 للقرن 2000
    yy   = int(nid[1:3])
    mm   = int(nid[3:5])
    dd   = int(nid[5:7])

    if cent == 2:
        year = 1900 + yy
    elif cent == 3:
        year = 2000 + yy
    else:
        raise ValueError("أول رقم بالرقم القومي غير صالح (يجب أن يكون 2 أو 3).")

    return date(year, mm, dd)


def _fetch_gender_list(cn):
    cur = cn.cursor()
    cur.execute("""
        SELECT CardGuide, CardName
        FROM dbo.TBL081 WITH (NOLOCK)
        WHERE CategoryType = ?
        ORDER BY CardName
    """, (CATTYPE_GENDER,))
    out = []
    for r in cur.fetchall():
        gid = str(r[0])
        name = (r[1] or "").strip()
        if gid and name:
            out.append((gid, name))
    return out


def _fetch_nationality_list(cn):
    """يرجع [(guid,name,is_egypt)] — نحدد (مصري) لو ظهر 'مصر' أو 'egypt' بالاسم."""
    cur = cn.cursor()
    cur.execute("""
        SELECT CardGuide, CardName, LatinName
        FROM dbo.TBL081 WITH (NOLOCK)
        WHERE CategoryType = ?
        ORDER BY CardName
    """, (CATTYPE_NAT,))
    out = []
    for r in cur.fetchall():
        gid = str(r[0])
        ar  = (r[1] or "").strip()
        la  = (r[2] or "").strip()
        name = ar or la or gid
        nm_l = name.lower()
        is_egy = ("مصر" in name) or ("egypt" in nm_l)
        out.append((gid, name, is_egy))
    return out


def _next_card_number_tx(cur) -> str:
    """يحجز رقم ملف جديد داخل نفس الترانزاكشن لتفادي السباق."""
    cur.execute("""
        SELECT ISNULL(MAX(TRY_CONVERT(int, CardNumber)), 0) + 1
        FROM dbo.TBL016 WITH (UPDLOCK, HOLDLOCK)
        WHERE MainGroupGuide = ?
    """, (MAIN_GROUP_GUID,))
    n = int(cur.fetchone()[0] or 1)
    return str(n)


def _idnumber_exists(cur, id_number: str) -> bool:
    cur.execute("""
        SELECT 1 FROM dbo.TBL016 WITH (UPDLOCK, HOLDLOCK)
        WHERE ISNULL(IDNumber, '') <> '' AND IDNumber = ?
    """, (id_number,))
    return cur.fetchone() is not None


# ====== الواجهة ======
def make_new_patient_tab(page: ft.Page, current_user: dict) -> ft.Control:
    cn = get_conn(CONN_STR)
    if not cn:
        return ft.Text("لا يوجد اتصال بقاعدة البيانات.", color=ft.Colors.RED)

    # Lookups
    genders = _fetch_gender_list(cn)          # [(gid, name)]
    nats    = _fetch_nationality_list(cn)     # [(gid, name, is_egypt)]

    # خرائط بالـ GUID (لتفادي اعتماد العرض النصي)
    nat_is_egy_by_guid = {gid: is_egy for gid, _, is_egy in nats}

    # عرض رقم ملف مقترح (معلومة إرشادية فقط — الحقيقي يتولد وقت الحفظ)
    try:
        cur0 = cn.cursor()
        proposed_card = _next_card_number_tx(cur0)
    except Exception:
        proposed_card = "— سيُحدد عند الحفظ —"

    # ===== Controls =====
    lbl_card_next = ft.Text(f"رقم الملف التالي (مقترح): {proposed_card}", color=ft.Colors.GREY_700, size=12)

    tf_name = ft.TextField(label="الاسم الرباعي (إلزامي)", width=520)
    tf_name.helper_text = "أدخل 4 أسماء على الأقل"
    tf_name.error_text = None

    tf_mobile = ft.TextField(label="الموبايل (11 رقم)", width=260)
    tf_phone1 = ft.TextField(label="هاتف إضافي 1 (اختياري)", width=260)
    tf_phone2 = ft.TextField(label="هاتف إضافي 2 (اختياري)", width=260)

    dd_gender = ft.Dropdown(
        label="الجنس",
        width=220,
        options=[ft.dropdown.Option(text=name, key=gid) for gid, name in genders],
    )
    if genders:
        dd_gender.value = genders[0][0]

    dd_nat = ft.Dropdown(
        label="الجنسية",
        width=280,
        options=[ft.dropdown.Option(text=name, key=gid) for gid, name, _ in nats],
    )
    if nats:
        dd_nat.value = nats[0][0]

    rg_has_nid = ft.RadioGroup(
        value=None,
        content=ft.Row([
            ft.Text("هل لديه بطاقة رقم قومي؟"),
            ft.Radio(value="YES", label="نعم"),
            ft.Radio(value="NO",  label="لا"),
        ])
    )
    rg_has_nid.visible = False

    tf_nid = ft.TextField(label="الرقم القومي (14 رقم)", width=240, visible=False)
    tf_nid.error_text = None

    tf_birth = ft.TextField(label="تاريخ الميلاد (YYYY-MM-DD أو DD/MM/YYYY أو سنة فقط)", width=300, visible=True)
    tf_birth.error_text = None

    tf_passport = ft.TextField(label="رقم الجواز (اختياري لغير المصري)", width=240, visible=False)
    tf_idnum    = ft.TextField(label="IDNumber (اختياري)", width=240, visible=False)

    tf_address = ft.TextField(label="العنوان الكامل (اختياري)", width=600, multiline=True, min_lines=2)

    status_txt = ft.Text("", color=ft.Colors.BLUE_700)

    # ===== سلوكيات =====
    def validate_name():
        nm = (tf_name.value or "").strip()
        words = [w for w in nm.split() if w]
        if len(words) < 4:
            tf_name.error_text = "ادخل الاسم الرابع"
            return False
        tf_name.error_text = None
        return True

    tf_name.on_change = lambda e: (validate_name(), tf_name.update())

    def _apply_nat_visibility():
        """يقرر إظهار الحقول حسب الجنسية والاختيار."""
        nat_guid = dd_nat.value
        is_egy = bool(nat_is_egy_by_guid.get(nat_guid, False))

        if is_egy:
            rg_has_nid.visible = True
            # لو لسه ما اختارش، نعيّن NO افتراضي علشان تظهر الحقول للميلاد/IDNumber
            if rg_has_nid.value not in ("YES", "NO"):
                rg_has_nid.value = "NO"

            if rg_has_nid.value == "YES":
                tf_nid.visible = True
                tf_birth.visible = False
                tf_idnum.visible = False
                tf_passport.visible = False
            else:
                # NO
                tf_nid.visible = False
                tf_birth.visible = True
                tf_idnum.visible = True
                tf_passport.visible = False
        else:
            # غير مصري
            rg_has_nid.visible = False
            tf_nid.visible = False
            tf_birth.visible = True
            tf_idnum.visible = True
            tf_passport.visible = True

        for c in (dd_nat, rg_has_nid, tf_nid, tf_birth, tf_idnum, tf_passport):
            c.update()

    dd_nat.on_change = lambda e: _apply_nat_visibility()
    rg_has_nid.on_change = lambda e: _apply_nat_visibility()

    def on_nid_change(e=None):
        """تحقق مبدئي وعرض تاريخ الميلاد تلقائيًا حال الإدخال الصحيح."""
        nid = (tf_nid.value or "").strip()
        tf_nid.error_text = None
        if not nid:
            tf_nid.update(); return
        if not re.fullmatch(r"\d{14}", nid):
            tf_nid.error_text = "الرقم القومي يجب أن يكون 14 رقمًا"
            tf_nid.update(); return
        try:
            bdt = _birth_from_egypt_id(nid)
            status_txt.value = f"تاريخ الميلاد من الرقم القومي: {bdt.isoformat()}"
        except Exception as ex:
            tf_nid.error_text = str(ex)
        tf_nid.update(); status_txt.update()

    tf_nid.on_change = on_nid_change

    # ===== حفظ =====
    def do_save(e=None):
        cn2 = None
        try:
            # فحوصات أساسية
            if not validate_name():
                _snack(page, "الاسم غير مكتمل (أدخل 4 أسماء)."); return

            mobile = (tf_mobile.value or "").strip()
            if not (re.fullmatch(r"\d{11}", mobile or "")):
                _snack(page, "رقم الموبايل يجب أن يكون 11 رقمًا."); return

            gender_guid = dd_gender.value  # GUID
            nat_guid    = dd_nat.value     # GUID
            is_egy      = bool(nat_is_egy_by_guid.get(nat_guid, False))

            agent_name = (tf_name.value or "").strip()
            phone1 = (tf_phone1.value or "").strip() or None
            phone2 = (tf_phone2.value or "").strip() or None
            address = (tf_address.value or "").strip() or None

            idnumber_to_store = None
            passport_to_store = None
            birth_to_store    = None

            if is_egy:
                if rg_has_nid.value not in ("YES", "NO"):
                    _snack(page, "اختر: هل لديه بطاقة رقم قومي؟"); return

                if rg_has_nid.value == "YES":
                    nid = (tf_nid.value or "").strip()
                    if not re.fullmatch(r"\d{14}", nid):
                        _snack(page, "الرقم القومي يجب أن يكون 14 رقمًا."); return
                    birth_to_store = _birth_from_egypt_id(nid)
                    idnumber_to_store = nid  # إلزامي هنا
                else:
                    braw = (tf_birth.value or "").strip()
                    if not braw:
                        _snack(page, "أدخل تاريخ الميلاد أو السنة على الأقل."); return
                    birth_to_store = _parse_birth_loose(braw)
                    idnumber_to_store = (tf_idnum.value or "").strip() or None
            else:
                braw = (tf_birth.value or "").strip()
                if not braw:
                    _snack(page, "أدخل تاريخ الميلاد."); return
                birth_to_store = _parse_birth_loose(braw)
                passport_to_store = (tf_passport.value or "").strip() or None
                idnumber_to_store = (tf_idnum.value or "").strip() or None

            # اتصال + ترانزاكشن
            cn2 = get_conn(CONN_STR)
            if not cn2:
                _snack(page, "فشل الاتصال بقاعدة البيانات."); return
            cn2.autocommit = False
            cur = cn2.cursor()

            # تحقق عدم تكرار IDNumber
            if idnumber_to_store:
                if _idnumber_exists(cur, idnumber_to_store):
                    cn2.rollback()
                    _snack(page, "هذا الـ IDNumber مستخدم من قبل."); return

            # حجز رقم الملف داخل الترانزاكشن
            card_number = _next_card_number_tx(cur)  # نص
            new_guid = str(uuid.uuid4()).upper()

            # الإدراج
            cur.execute("""
                INSERT INTO dbo.TBL016
                (CardGuide, MainGroupGuide, AccountID,
                 AgentName, CardNumber, Mobile, Phone, Phone2,
                 IDNumber, Category03, Category04, Birthdate, FullAdress, Passport)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                new_guid, MAIN_GROUP_GUID, ACCOUNT_ID,
                agent_name, card_number, mobile, phone1, phone2,
                idnumber_to_store, nat_guid, gender_guid, birth_to_store, address, passport_to_store
            ))

            cn2.commit()
            _snack(page, f"تمت إضافة المريض بنجاح. رقم الملف: {card_number}", ok=True)

            # تفريغ الحقول + تحديث المقترح
            tf_name.value = ""
            tf_mobile.value = ""
            tf_phone1.value = ""
            tf_phone2.value = ""
            tf_address.value = ""
            tf_passport.value = ""
            tf_idnum.value = ""
            tf_birth.value = ""
            tf_nid.value = ""
            status_txt.value = ""

            try:
                # توليد مقترح جديد بالاعتماد على نفس الاتصال
                lbl_card_next.value = f"رقم الملف التالي (مقترح): {_next_card_number_tx(cur)}"
            except:
                pass

            page.update()

        except Exception as ex:
            logging.exception("save new patient failed")
            try:
                if cn2:
                    cn2.rollback()
            except:
                pass
            _snack(page, f"فشل الحفظ: {ex}")
        finally:
            try:
                if cn2:
                    cn2.close()
            except:
                pass

    # إظهار أولي منطقي للحقول (يعتمد على الجنسية الافتراضية)
    _apply_nat_visibility()

    save_btn = ft.FilledButton(
        "حفظ",
        icon=ft.Icons.SAVE,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
        on_click=do_save
    )

    # ===== Layout =====
    return ft.Container(
        padding=14,
        content=ft.Column(spacing=12, controls=[
            ft.Text("تعريف مريض", size=18, weight=ft.FontWeight.BOLD),
            lbl_card_next,
            ft.Row([tf_name], alignment=ft.MainAxisAlignment.START),
            ft.Row([dd_nat, dd_gender], alignment=ft.MainAxisAlignment.START, wrap=True),
            ft.Row([tf_mobile, tf_phone1, tf_phone2], alignment=ft.MainAxisAlignment.START, wrap=True),
            rg_has_nid,
            ft.Row([tf_nid], alignment=ft.MainAxisAlignment.START),
            ft.Row([tf_birth, tf_idnum, tf_passport], alignment=ft.MainAxisAlignment.START, wrap=True),
            ft.Row([tf_address], alignment=ft.MainAxisAlignment.START),
            ft.Row([save_btn], alignment=ft.MainAxisAlignment.START),
            status_txt,
        ])
    )
