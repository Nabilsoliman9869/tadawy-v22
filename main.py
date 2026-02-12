# -*- coding: utf-8 -*-
import os
import sys
import importlib
import importlib.util
import importlib.machinery
import hashlib
import logging
import re
import uuid
from datetime import date

import flet as ft
from export_print_service import ExportPrintService

logging.basicConfig(level=logging.INFO)


# ========= تحميل ui_residence من نفس المجلد (Reload + Path Lock) =========
def _load_residence_factory():
    """
    يعيد تحميل ui_residence.py مباشرة من نفس المجلد ويُرجع الدالة make_residence_tab.
    """
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        ui_path = os.path.join(base_dir, "ui_residence.py")

        if not os.path.isfile(ui_path):
            logging.error("ui_residence NOT FOUND at: %s", ui_path)
            return None

        # تنظيف أي نسخة قديمة من الموديول
        if "ui_residence" in sys.modules:
            try:
                del sys.modules["ui_residence"]
            except Exception:
                pass
        importlib.invalidate_caches()

        # تحميل من الملف مباشرة وبشكل صريح
        spec = importlib.util.spec_from_file_location("ui_residence", ui_path)
        if spec is None or spec.loader is None:
            logging.error("Failed to create import spec for ui_residence at %s", ui_path)
            return None

        mod = importlib.util.module_from_spec(spec)
        loader = spec.loader
        assert isinstance(loader, importlib.machinery.SourceFileLoader)
        loader.exec_module(mod)  # type: ignore[attr-defined]

        # طباعة بصمة الملف لنتأكد أي نسخة تعمل
        with open(ui_path, "rb") as f:
            data = f.read()
        sha = hashlib.sha256(data).hexdigest()[:12]
        logging.warning("ui_residence LOADED from: %s | bytes=%d | sha256=%s", ui_path, len(data), sha)

        fn = getattr(mod, "make_residence_tab", None)
        if not callable(fn):
            logging.error("ui_residence.make_residence_tab غير موجودة أو ليست قابلة للاستدعاء.")
            return None

        return fn

    except Exception as ex:
        logging.exception("ui_residence import/reload failed: %s", ex)
        return None


# ========= أدوات Fallback عامة للبحث عن DataTable في التبويب الحالي =========
def _iter_controls(root):
    # مولّد يعبر شجرة عناصر Flet كلها
    if root is None:
        return
    yield root

    for attr in ("controls", "content"):
        child = getattr(root, attr, None)
        if child is None:
            continue
        if isinstance(child, list):
            for c in child:
                for k in _iter_controls(c):
                    yield k
        else:
            for k in _iter_controls(child):
                yield k

    # DataTable -> rows -> cells -> content
    if isinstance(root, ft.DataTable):
        for r in (root.rows or []):
            for c in _iter_controls(r):
                yield c
    if isinstance(root, ft.DataRow):
        for cell in (root.cells or []):
            for k in _iter_controls(getattr(cell, "content", None)):
                yield k


def _find_first_datatable(container: ft.Control) -> ft.DataTable | None:
    for ctrl in _iter_controls(container):
        if isinstance(ctrl, ft.DataTable) and ctrl.rows and len(ctrl.rows) > 0:
            return ctrl
    return None


def _datatable_to_records(dt: ft.DataTable):
    # العناوين
    headers: list[str] = []
    for col in (dt.columns or []):
        text = ""
        if isinstance(col, ft.DataColumn):
            lab = getattr(col, "label", None)
            if isinstance(lab, ft.Text):
                text = lab.value or ""
        headers.append(text or "عمود")

    # السطور
    recs: list[dict] = []
    for row in (dt.rows or []):
        values: list[str] = []
        for cell in (row.cells or []):
            v = ""
            ctrl = getattr(cell, "content", None)
            if isinstance(ctrl, ft.Text):
                v = ctrl.value or ""
            elif isinstance(ctrl, ft.TextField):
                v = ctrl.value or ""
            elif isinstance(ctrl, ft.Dropdown):
                key = ctrl.value
                v = next((opt.text for opt in (ctrl.options or []) if opt.key == key), key) or ""
            else:
                v = getattr(ctrl, "value", "") if ctrl else ""
            values.append(v)
        recs.append(dict(zip(headers[:len(values)], values)))
    return headers, recs


# ========= تبويب صرف خدمات/الإقامة (اختياري) =========
try:
    from ui_serv import make_services_issue_tab as make_issue_serv_tab_fixed
    logging.info("SERV tab: using ui_serv.make_services_issue_tab")
except Exception:
    logging.warning("ui_serv.py غير متاح أو به خطأ — سنحاول ui_issue_serv القديم")
    make_issue_serv_tab_fixed = None

try:
    from ui_issue_serv import make_issue_tab as make_issue_serv_tab_legacy
    from ui_return_serv import make_return_tab as make_return_serv_tab
except Exception:
    make_issue_serv_tab_legacy = None
    make_return_serv_tab = None


# ========= استيرادات أساسية =========
from db_core import auth_user, get_conn
from config import CONN_STR
from ui_pos_embedded import make_pos_tab
from ui_new_patient import make_new_patient_tab
from ui_reports import make_reports_tab


# ========= تبويب خروج مريض (استيراد آمن) =========
try:
    import ui_discharge as _ui_discharge_mod
    logging.warning("ui_discharge loaded from: %s", getattr(_ui_discharge_mod, "__file__", "?"))
    from ui_discharge import make_discharge_tab as _make_discharge_tab_raw
except Exception:
    logging.exception("FAILED to import ui_discharge")
    _ui_discharge_mod = None
    _make_discharge_tab_raw = None


def _safe_make_discharge_tab(page: ft.Page, session: dict) -> ft.Control:
    try:
        if _make_discharge_tab_raw is None:
            return ft.Container(
                padding=12,
                content=ft.Text("فشل استيراد ui_discharge.py — راجع الـ logs.", color=ft.Colors.RED_700),
            )
        ctrl = _make_discharge_tab_raw(page, session)
        if isinstance(ctrl, ft.Control):
            return ctrl
        return ft.Container(
            padding=12,
            content=ft.Text("make_discharge_tab لم يُرجِع Control.", color=ft.Colors.RED_700),
        )
    except Exception as ex:
        logging.exception("make_discharge_tab raised")
        return ft.Container(
            padding=12,
            content=ft.Column([
                ft.Text("حدث خطأ أثناء بناء تبويب خروج مريض:", color=ft.Colors.RED_700),
                ft.Text(str(ex), color=ft.Colors.RED_700),
            ]),
        )


# ========= تبويب الاستعلامات (اختياري) =========
try:
    from ui_inquiries import make_inquiries_tab
except Exception:
    logging.warning("ui_inquiries.py غير موجود أو به خطأ — سيتم إخفاء تبويب الاستعلامات.")
    make_inquiries_tab = None


# ========= أدوات عامة =========
def _extract_guid(s: str) -> str:
    if not s:
        return ""
    m = re.search(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}", str(s))
    return m.group(0) if m else ""


def get_user_roles(user_guide: str) -> list[str]:
    def _norm(x: str) -> str:
        x = (x or "").upper().strip()
        for sep in ("=", "-", "|", ":", ",", " "):
            if sep in x:
                x = x.split(sep, 1)[0].strip()
        x = re.sub(r"[^A-Z0-9]", "", x)
        if x in ("RECP", "RECEPTION"):
            return "RECP"
        if x in ("ACCPATIENT", "ACCPAT", "ACCOUNTPATIENT", "ACCOUNTS", "ACC"):
            return "ACC_PATIENT"
        if x in ("PHARM", "PHARMACY"):
            return "PHARM"
        if x in ("SUPP", "SUPPLIES"):
            return "SUPP"
        if x in ("LAB", "LABS", "LABORATORY"):
            return "LAB"
        if x in ("SERV", "SERVICE", "SERVICES"):
            return "SERV"
        return x

    ug = _extract_guid(user_guide)
    if not ug:
        return []
    roles: list[str] = []
    cn = get_conn(CONN_STR)
    if not cn:
        return roles
    try:
        cur = cn.cursor()
        cur.execute(
            """
            SELECT DISTINCT CONVERT(varchar(100), Role) AS R
            FROM dbo.TBL125 WITH(NOLOCK)
            WHERE MainGuide = TRY_CONVERT(uniqueidentifier, ?)
              AND Role IS NOT NULL AND LTRIM(RTRIM(Role)) <> ''
            """,
            (ug,),
        )
        for (r,) in cur.fetchall():
            rr = _norm(str(r or ""))
            if rr in ("PHARM", "SUPP", "LAB", "SERV", "RECP", "ACC_PATIENT") and rr not in roles:
                roles.append(rr)
    except Exception as ex:
        logging.error("get_user_roles error: %s", ex)
    finally:
        try:
            cn.close()
        except Exception:
            pass

    logging.warning("ROLES = %s", roles)
    return roles


# ========= تبويب: تعريف صنف/دواء (داخلي مبسّط) =========
def make_define_item_tab(page: ft.Page, session: dict) -> ft.Control:
    card_code_field = ft.TextField(label="رقم الصنف", read_only=True, width=220, value=str(uuid.uuid4())[:8].upper())
    group_guid_field = ft.Dropdown(label="المجموعة", width=260, options=[], hint_text="اختر المجموعة")
    product_name_field = ft.TextField(label="اسم الدواء", width=360, hint_text="أدخل اسم الدواء")
    latin_name_field = ft.TextField(label="الاسم بالانجليزية", width=360, hint_text="أدخل الاسم بالانجليزية")
    unit_field = ft.TextField(label="الوحدة", width=220, hint_text="أدخل الوحدة")
    barcode_field = ft.TextField(label="رمز الباركود", width=220, hint_text="أدخل رمز الباركود")
    end_user_price_field = ft.TextField(label="سعر المستهلك", width=220, hint_text="0.0",
                                        keyboard_type=ft.KeyboardType.NUMBER)
    stander_cost_field = ft.TextField(label="التكلفة الافتراضية", width=220, hint_text="0.0",
                                      keyboard_type=ft.KeyboardType.NUMBER)
    not_active_field = ft.Checkbox(label="توقف", value=False)
    msg = ft.Text("", color=ft.Colors.GREEN_700)

    def load_groups():
        try:
            cn = get_conn(CONN_STR)
            if not cn:
                return
            cur = cn.cursor()
            cur.execute("""
                SELECT TOP 300 CAST(CardGuide AS nvarchar(36)) AS Id,
                       COALESCE(GroupName, LatinName, CAST(CardGuide AS nvarchar(36))) AS N
                FROM dbo.TBL006 WITH (NOLOCK)
                ORDER BY N
            """)
            group_guid_field.options = [
                ft.dropdown.Option(key=str(r[0]), text=str(r[1])) for r in cur.fetchall()
            ]
            try:
                cn.close()
            except Exception:
                pass
            page.update()
        except Exception as ex:
            logging.warning("فشل تحميل المجموعات: %s", ex)

    load_groups()

    def _validate() -> bool:
        ok = True
        if not (product_name_field.value or "").strip():
            product_name_field.error_text = "اسم الدواء مطلوب"
            ok = False
        else:
            product_name_field.error_text = None
        if not (unit_field.value or "").strip():
            unit_field.error_text = "الوحدة مطلوبة"
            ok = False
        else:
            unit_field.error_text = None
        if not (end_user_price_field.value or "").strip():
            end_user_price_field.error_text = "سعر المستهلك مطلوب"
            ok = False
        else:
            end_user_price_field.error_text = None
        if not (stander_cost_field.value or "").strip():
            stander_cost_field.error_text = "التكلفة الافتراضية مطلوبة"
            ok = False
        else:
            stander_cost_field.error_text = None
        if not (group_guid_field.value or "").strip():
            group_guid_field.error_text = "اختر المجموعة"
            ok = False
        else:
            group_guid_field.error_text = None
        page.update()
        return ok

    def _insert_item():
        cn = get_conn(CONN_STR)
        if not cn:
            raise RuntimeError("تعذر الاتصال بقاعدة البيانات")
        cur = cn.cursor()
        card_guide = str(uuid.uuid4())
        card_code = (card_code_field.value or "").strip()
        product_name = (product_name_field.value or "").strip()
        latin_name = (latin_name_field.value or "").strip() or product_name
        unit = (unit_field.value or "").strip()
        barcode = (barcode_field.value or "").strip()
        eprice = float((end_user_price_field.value or "0") or 0)
        scost = float((stander_cost_field.value or "0") or 0)
        not_active = 1 if not_active_field.value else 0
        by_user = session.get("UsGuide")
        group_guid = group_guid_field.value

        cur.execute("""
            INSERT INTO [dbo].[TBL007](
                [CardGuide], [CardCode], [ProductName], [LatinName], [StatementName],
                [Unit], [Barcode], [EndUserPrice], [StanderCost], [NotActive],
                [ByUser], [StockProduct], [ListAlternatives], [GroupGuid]
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
        """, (
            card_guide, card_code, product_name, latin_name, product_name,
            unit, barcode, eprice, scost, not_active, by_user, group_guid
        ))
        cn.commit()
        try:
            cn.close()
        except Exception:
            pass

    def _clear():
        card_code_field.value = str(uuid.uuid4())[:8].upper()
        for f in (product_name_field, latin_name_field, unit_field, barcode_field,
                  end_user_price_field, stander_cost_field):
            f.value = ""
            f.error_text = None
        not_active_field.value = False
        group_guid_field.value = None
        group_guid_field.error_text = None
        page.update()

    def do_save(e):
        msg.value = ""
        msg.color = ft.Colors.GREEN_700
        if not _validate():
            return
        try:
            _insert_item()
            msg.value = "تم إدخال الصنف بنجاح"
            msg.color = ft.Colors.GREEN_700
            _clear()
        except Exception as ex:
            logging.error("insert item error: %s", ex)
            msg.value = f"خطأ في الإدخال: {ex}"
            msg.color = ft.Colors.RED_700
        page.update()

    return ft.Container(
        padding=20,
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Text("تعريف صنف / دواء", size=18, weight=ft.FontWeight.BOLD),
                ft.Row([group_guid_field, card_code_field], wrap=True, spacing=16),
                ft.Row([product_name_field, latin_name_field], wrap=True, spacing=16),
                ft.Row([unit_field, barcode_field], wrap=True, spacing=16),
                ft.Text("الأسعار", weight=ft.FontWeight.BOLD),
                ft.Row([end_user_price_field, stander_cost_field], wrap=True, spacing=16),
                not_active_field,
                ft.FilledButton("حفظ الصنف", icon=ft.Icons.SAVE, on_click=do_save),
                msg,
            ],
        ),
    )


# ========= التطبيق =========
def main(page: ft.Page):
    page.title = "Tadawy — System"
    page.rtl = True
    page.scroll = ft.ScrollMode.ADAPTIVE
    page.theme = ft.Theme(font_family="Tajawal")
    page.bgcolor = ft.Colors.GREY_100

    # خدمة موحّدة للتصدير/الطباعة
    export_service = ExportPrintService(page)

    current_user: dict = {
        "UsGuide": None,
        "UserName": "",
        "Roles": [],
        "export_service": export_service,
        "export_hooks": {},  # تُملأ من التبويب الحالي
    }

    # شاشة الدخول
    txt_user = ft.TextField(label="اسم المستخدم", width=320, prefix_icon=ft.Icons.PERSON, text_align=ft.TextAlign.RIGHT)
    txt_pass = ft.TextField(label="كلمة المرور", width=320, prefix_icon=ft.Icons.LOCK, password=True,
                            can_reveal_password=True, text_align=ft.TextAlign.RIGHT)
    login_status = ft.Text("", color=ft.Colors.RED_600)

    def open_posv23(e=None):
        try:
            import posv23
        except Exception as ex:
            page.snack_bar = ft.SnackBar(ft.Text(f"فشل تحميل نمط الفواتير: {ex}"))
            page.snack_bar.open = True
            page.update()
            return

        page.clean()
        page.appbar = ft.AppBar(
            title=ft.Text("أنماط الفواتير — POS v2.3"),
            bgcolor=ft.Colors.BLUE_100,
            leading=ft.IconButton(icon=ft.Icons.ARROW_BACK, on_click=lambda ev: show_main()),
        )

        session = {"UsGuide": current_user["UsGuide"], "UserName": current_user["UserName"]}

        try:
            if hasattr(posv23, "make_posv23_view"):
                ctrl = posv23.make_posv23_view(page, session)
                if isinstance(ctrl, ft.Control):
                    page.add(ctrl)
            elif hasattr(posv23, "create_posv23_control"):
                host = posv23.create_posv23_control(page, session, on_close=lambda: show_main())
                page.add(host)
            else:
                page.add(ft.Text("posv23.py لا يحتوي make_posv23_view ولا create_posv23_control"))
        except Exception as ex:
            page.add(ft.Text(f"خطأ أثناء إنشاء واجهة أنماط الفواتير: {ex}"))

        page.update()

    def do_login(e):
        u = (txt_user.value or "").strip()
        p = (txt_pass.value or "").strip()
        if not u or not p:
            login_status.value = "أدخل اسم المستخدم وكلمة المرور"
            page.update()
            return

        info = auth_user(u, p)
        ug = None
        un = u
        if isinstance(info, dict):
            ug = info.get("UsGuide")
            un = info.get("UserName", u)
        elif isinstance(info, (list, tuple)):
            if len(info) >= 1:
                ug = info[0]
            if len(info) >= 2 and info[1]:
                un = info[1]
        elif info is not None:
            ug = getattr(info, "UsGuide", None)
            un = getattr(info, "UserName", u)

        if not ug:
            login_status.value = "بيانات الدخول غير صحيحة"
            page.update()
            return

        current_user["UsGuide"] = str(ug)
        current_user["UserName"] = str(un)
        try:
            page.client_storage.set("usguide", current_user["UsGuide"])
            page.client_storage.set("username", current_user["UserName"])
        except Exception:
            pass

        show_main()

    def logout(e):
        current_user["UsGuide"] = None
        current_user["UserName"] = ""
        current_user["Roles"] = []
        try:
            page.client_storage.set("usguide", "")
            page.client_storage.set("username", "")
        except Exception:
            pass

        page.appbar = None
        page.clean()
        page.add(login_view)
        page.update()

    def _print_page(e=None):
        try:
            page.launch_url("javascript:window.print()")
        except Exception:
            page.snack_bar = ft.SnackBar(ft.Text("الطباعة تعمل من المتصفح (Ctrl+P)."))
            page.snack_bar.open = True
        page.update()

    def show_main():
        if not current_user.get("UsGuide"):
            logout(None)
            return

        page.clean()

        roles = set(get_user_roles(current_user["UsGuide"]))
        current_user["Roles"] = list(roles)
        current_user["export_service"] = export_service
        current_user["export_hooks"] = {}

        # دالة عامة يسجلها كل تبويب لتهيئة التصدير/الطباعة
        def register_export_hooks(hooks: dict | None = None):
            current_user["export_hooks"] = hooks or {}
            logging.info("Hooks registered: %s", list((hooks or {}).keys()))

        current_user["register_export_hooks"] = register_export_hooks

        has_serv = "SERV" in roles
        debug_force_residence = os.getenv("APP_DEBUG_RESIDENCE", "0") == "1"
        logging.warning("SERV present in roles? %s | UsGuide=%s | roles=%s",
                        has_serv, current_user["UsGuide"], current_user["Roles"])

        # ===== أزرار الشريط العلوي (موحّدة) =====
        def _refresh(e=None):
            show_main()

        def _on_export_click(e=None):
            svc: ExportPrintService = current_user.get("export_service")  # type: ignore
            hooks = current_user.get("export_hooks") or {}
            filename_hint = hooks.get("export_filename_hint") or "export"

            try:
                # 1) Hooks (الأولوية)
                get_records = hooks.get("get_export_records")
                if svc and callable(get_records):
                    recs = get_records() or []
                    logging.info("[EXPORT] hooks get_export_records -> %d row(s)", len(recs))
                    if recs:
                        svc.export_csv(recs, filename_hint)
                        return

                # 2) Fallback: التقاط DataTable من التبويب الحالي
                cur_view = getattr(svc, "current_view", None) if svc else None
                dt = _find_first_datatable(cur_view) if cur_view else None
                if svc and dt:
                    headers, recs = _datatable_to_records(dt)
                    logging.info("[EXPORT] fallback DataTable -> %d row(s), %d col(s)", len(recs), len(headers))
                    if recs:
                        svc.export_csv(recs, filename_hint)
                        return

                # 3) لا شيء
                if svc:
                    svc.notify_err("لا توجد بيانات قابلة للتصدير في هذه الشاشة.")
                else:
                    page.snack_bar = ft.SnackBar(ft.Text("لا توجد خدمة تصدير مفعّلة."))
                    page.snack_bar.open = True
                    page.update()
            except Exception as ex:
                if svc:
                    svc.notify_err(f"فشل التصدير: {ex}")
                else:
                    page.snack_bar = ft.SnackBar(ft.Text(f"فشل التصدير: {ex}"))
                    page.snack_bar.open = True
                    page.update()

        def _on_print_click(e=None):
            svc: ExportPrintService = current_user.get("export_service")  # type: ignore
            hooks = current_user.get("export_hooks") or {}
            title = hooks.get("print_title") or "معاينة الطباعة"

            try:
                # 1) معاينة مخصّصة من التبويب
                get_controls = hooks.get("get_print_controls")
                if svc and callable(get_controls):
                    controls = get_controls() or []
                    logging.info("[PRINT] hooks get_print_controls -> %d control(s)", len(controls))
                    if controls:
                        svc.print_preview(title, controls)
                        return

                # 2) سجلات -> جدول HTML للطباعة
                get_records = hooks.get("get_export_records")
                if svc and callable(get_records):
                    recs = get_records() or []
                    logging.info("[PRINT] hooks get_export_records -> %d row(s)", len(recs))
                    if recs:
                        headers = list(recs[0].keys())
                        svc.print_html_table(title, headers, recs)
                        return

                # 3) Fallback: التقاط DataTable من التبويب الحالي
                cur_view = getattr(svc, "current_view", None) if svc else None
                dt = _find_first_datatable(cur_view) if cur_view else None
                if svc and dt:
                    headers, recs = _datatable_to_records(dt)
                    logging.info("[PRINT] fallback DataTable -> %d row(s), %d col(s)", len(recs), len(headers))
                    if recs:
                        svc.print_html_table(title, headers, recs)
                        return

                # 4) لا شيء — طباعة المتصفح
                _print_page()

            except Exception as ex:
                if svc:
                    svc.notify_err(f"فشل فتح المعاينة: {ex}")
                else:
                    page.snack_bar = ft.SnackBar(ft.Text(f"فشل فتح المعاينة: {ex}"))
                    page.snack_bar.open = True
                    page.update()

        appbar_actions = []
        if "RECP" in roles:
            appbar_actions.append(ft.TextButton("أنماط الفواتير", on_click=open_posv23))
        appbar_actions.append(ft.IconButton(icon=ft.Icons.REFRESH, tooltip="تحديث", on_click=_refresh))
        appbar_actions.append(ft.IconButton(icon=ft.Icons.DOWNLOAD, tooltip="تصدير", on_click=_on_export_click))
        appbar_actions.append(ft.IconButton(icon=ft.Icons.PRINT, tooltip="طباعة", on_click=_on_print_click))
        appbar_actions.append(ft.IconButton(icon=ft.Icons.LOGOUT, on_click=logout))
        page.appbar = ft.AppBar(title=ft.Text("Tadawy — Operations"),
                                bgcolor=ft.Colors.BLUE_100, actions=appbar_actions)

        # ===== بناء التبويبات (تحميل كسول: المحتوى يُبنى عند أول فتح للتبويب) =====
        # tab_specs = [(نص_التبويب, دالة_بدون_معاملات_تُرجع المحتوى)]
        tab_specs: list[tuple[str, callable]] = []

        # صيدلية
        try:
            from ui_pharmacy import (make_issue_tab as make_issue_pharm_tab,
                                     make_return_tab as make_return_pharm_tab)
        except Exception:
            make_issue_pharm_tab = make_return_pharm_tab = None

        # مستلزمات
        try:
            from ui_issue_supp import make_issue_tab as make_issue_supp_tab
            from ui_return_supp import make_return_tab as make_return_supp_tab
        except Exception:
            make_issue_supp_tab = make_return_supp_tab = None

        # مختبر
        try:
            from ui_issue_lab import make_issue_tab as make_issue_lab_tab
            from ui_return_lab import make_return_tab as make_return_lab_tab
        except Exception:
            make_issue_lab_tab = make_return_lab_tab = None

        # الحجز الداخلي
        try:
            from admission_tab import make_admission_tab
        except Exception:
            make_admission_tab = None

        # جلسة مشتركة لكل التبويبات
        session_base = {
            "UsGuide": current_user["UsGuide"],
            "UserName": current_user["UserName"],
            "register_export_hooks": current_user["register_export_hooks"],  # مهم
            "export_service": export_service,  # لو التبويب يريد ينادي الخدمة مباشرة
        }

        def _add_tab(text: str, factory: callable):
            tab_specs.append((text, factory))

        if "RECP" in roles or "ACC_PATIENT" in roles:
            _add_tab("خروج مريض", lambda: _safe_make_discharge_tab(page, session_base))
        if "RECP" in roles or "ACC_PATIENT" in roles:
            _add_tab("التقارير", lambda: make_reports_tab(page, session_base))
        if make_inquiries_tab and ("RECP" in roles or "ACC_PATIENT" in roles):
            def _inquiries():
                try:
                    return make_inquiries_tab(page, session_base)
                except Exception as ex:
                    logging.warning("تعذر إنشاء تبويب الاستعلامات: %s", ex)
                    return ft.Container(padding=14, content=ft.Text(str(ex), color=ft.Colors.RED_700))
            _add_tab("استعلامات", _inquiries)
        if "RECP" in roles:
            _add_tab("نقطة البيع", lambda: make_pos_tab(page, session_base))
            if make_admission_tab:
                def _admission():
                    try:
                        return make_admission_tab(page, session_base)
                    except Exception as ex:
                        logging.warning("تعذر إنشاء تبويب الحجز الداخلي: %s", ex)
                        return ft.Container(padding=14, content=ft.Text(str(ex), color=ft.Colors.RED_700))
                _add_tab("الحجز الداخلي", _admission)
            _add_tab("تعريف مريض", lambda: make_new_patient_tab(page, session_base))
            _add_tab("تعريف صنف", lambda: make_define_item_tab(page, session_base))
        if ("PHARM" in roles and make_issue_pharm_tab and make_return_pharm_tab):
            _add_tab("الصيدلية - صرف", lambda: make_issue_pharm_tab(page, session_base))
            _add_tab("الصيدلية - مرتجع", lambda: make_return_pharm_tab(page, session_base))
            _add_tab("تعريف صنف", lambda: make_define_item_tab(page, session_base))
        if ("SUPP" in roles and make_issue_supp_tab and make_return_supp_tab):
            _add_tab("صرف مستلزمات", lambda: make_issue_supp_tab(page, session_base))
            _add_tab("مرتجع مستلزمات", lambda: make_return_supp_tab(page, session_base))
        if ("LAB" in roles and make_issue_lab_tab and make_return_lab_tab):
            _add_tab("صرف تحاليل", lambda: make_issue_lab_tab(page, session_base))
            _add_tab("مرتجع تحاليل", lambda: make_return_lab_tab(page, session_base))

        # SERV (الإقامة اليومية + صرف/مرتجع خدمات)
        if has_serv or debug_force_residence:
            _make_residence = _load_residence_factory()
            if _make_residence:
                def _residence():
                    try:
                        return _make_residence(page, session_base)
                    except Exception as ex:
                        logging.exception("فشل إنشاء تبويب الإقامة اليومية: %s", ex)
                        return ft.Container(padding=14, content=ft.Text(f"تعذر فتح 'الإقامة اليومية': {ex}", color=ft.Colors.RED_700))
                _add_tab("الإقامة اليومية", _residence)
                logging.info("Residence tab added (lazy). (forced=%s)", debug_force_residence)
            else:
                _add_tab("الإقامة اليومية", lambda: ft.Container(
                    padding=14,
                    content=ft.Text("ui_residence.py غير متاح — لن يظهر نموذج الإقامة.", color=ft.Colors.AMBER_800)
                ))
            if make_issue_serv_tab_fixed:
                def _issue_serv():
                    try:
                        return make_issue_serv_tab_fixed(page, session_base)
                    except Exception as ex:
                        logging.exception("فشل إنشاء تبويب صرف خدمات (ui_serv): %s", ex)
                        return ft.Container(padding=14, content=ft.Text(f"فشل فتح 'صرف خدمات': {ex}", color=ft.Colors.RED_700))
                _add_tab("صرف خدمات", _issue_serv)
            elif make_issue_serv_tab_legacy:
                def _issue_serv_legacy():
                    try:
                        return make_issue_serv_tab_legacy(page, session_base)
                    except Exception as ex:
                        return ft.Container(padding=14, content=ft.Text(f"فشل فتح 'صرف خدمات': {ex}", color=ft.Colors.RED_700))
                _add_tab("صرف خدمات", _issue_serv_legacy)
            if make_return_serv_tab:
                def _return_serv():
                    try:
                        return make_return_serv_tab(page, session_base)
                    except Exception as ex:
                        logging.warning("تعذر إنشاء تبويب مرتجع خدمات: %s", ex)
                        return ft.Container(padding=14, content=ft.Text(f"تعذر فتح 'مرتجع خدمات': {ex}", color=ft.Colors.AMBER_800))
                _add_tab("مرتجع خدمات", _return_serv)
        else:
            _add_tab("الإقامة اليومية", lambda: ft.Container(
                padding=14,
                content=ft.Column([
                    ft.Text("لن يتم عرض 'الإقامة اليومية' لأن صلاحية SERV غير موجودة.", color=ft.Colors.AMBER_800),
                    ft.Text(f"UsGuide: {current_user['UsGuide']}"),
                    ft.Text(f"roles: {current_user['Roles']}"),
                    ft.Text("لتجاوز مؤقت: APP_DEBUG_RESIDENCE=1", color=ft.Colors.BLUE_700),
                ])
            ))
        try:
            from ui_vouchers import make_voucher_tab
            _add_tab("السندات", lambda: make_voucher_tab(page, session_base))
        except Exception:
            pass

        if not tab_specs:
            tab_specs = [("لا توجد وحدات متاحة", lambda: ft.Text("لا توجد صلاحيات لعرض وحدات.", color=ft.Colors.RED))]

        tabs_list: list[ft.Tab] = []
        tab_factories: list[callable] = []
        for text, factory in tab_specs:
            placeholder = ft.Container(
                content=ft.Column(
                    [ft.ProgressRing(width=32, height=32), ft.Text("جاري التحميل...", size=12)],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=8,
                ),
                expand=True,
                alignment=ft.alignment.center,
            )
            tabs_list.append(ft.Tab(text=text, content=placeholder))
            tab_factories.append(factory)
        loaded_tab_indices: set[int] = set()

        def _on_tab_change(e: ft.ControlEvent):
            idx = e.control.selected_index
            # تحميل كسول: عند أول فتح للتبويب نُولّد المحتوى ونستبدل المكان المؤقت
            if idx not in loaded_tab_indices and idx < len(tab_factories):
                try:
                    content = tab_factories[idx]()
                    e.control.tabs[idx].content = content
                    loaded_tab_indices.add(idx)
                    page.update()
                except Exception as ex:
                    logging.exception("فشل تحميل تبويب index=%s: %s", idx, ex)
                    export_service.notify_err(f"تعذر تحميل التبويب: {ex}")
            try:
                cur = e.control.tabs[idx].content
                export_service.set_current_view(cur)
            except Exception as ex:
                export_service.notify_err(f"تعذر تحديد محتوى التبويب: {ex}")

        tabs = ft.Tabs(
            tabs=tabs_list,
            selected_index=0,
            animation_duration=0,
            expand=1,
            on_change=_on_tab_change,
        )
        page.add(tabs)

        # تحميل أول تبويب فوراً حتى يظهر المحتوى دون انتظار
        if tab_factories and 0 not in loaded_tab_indices:
            try:
                tabs.tabs[0].content = tab_factories[0]()
                loaded_tab_indices.add(0)
            except Exception as ex:
                logging.exception("فشل تحميل التبويب الأول: %s", ex)
        try:
            export_service.set_current_view(tabs.tabs[tabs.selected_index].content)
        except Exception:
            pass
        page.update()

    # شاشة الدخول
    login_card = ft.Card(
        elevation=3,
        content=ft.Container(
            width=520, padding=20, border_radius=16, bgcolor=ft.Colors.WHITE,
            content=ft.Column(
                spacing=14, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(alignment=ft.MainAxisAlignment.CENTER,
                           controls=[ft.Icon(ft.Icons.MEDICAL_SERVICES, size=40, color=ft.Colors.BLUE_700)]),
                    ft.Text("تسجيل الدخول", size=20, weight=ft.FontWeight.BOLD),
                    txt_user, txt_pass,
                    ft.FilledButton("دخول", icon=ft.Icons.LOGIN, on_click=do_login,
                                    bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
                    login_status,
                ],
            ),
        ),
    )
    login_view = ft.Container(content=login_card, alignment=ft.alignment.center, expand=True)

    # دخول تلقائي
    try:
        saved_ug = (page.client_storage.get("usguide") or "").strip()
        saved_un = (page.client_storage.get("username") or "").strip()
    except Exception:
        saved_ug = ""
        saved_un = ""

    env_auto_ug = (os.getenv("APP_AUTO_LOGIN_GUID", "") or "").strip()
    env_auto_un = (os.getenv("APP_AUTO_LOGIN_NAME", "") or "").strip() or "AutoUser"

    if saved_ug:
        current_user["UsGuide"] = saved_ug
        current_user["UserName"] = saved_un or saved_ug
        show_main()
    elif env_auto_ug:
        current_user["UsGuide"] = env_auto_ug
        current_user["UserName"] = env_auto_un
        show_main()
    else:
        page.add(login_view)


if __name__ == "__main__":
    HOST = os.getenv("APP_HOST", "0.0.0.0")
    PORT = int(os.getenv("APP_PORT", "666"))
    ft.app(target=main, view=ft.AppView.WEB_BROWSER, host=HOST, port=PORT)
