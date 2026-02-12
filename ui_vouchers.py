# -*- coding: utf-8 -*-
import uuid
import flet as ft
from datetime import datetime, date
from decimal import Decimal
from ui_helpers import card, snack
from db_vouchers import (
    fetch_user_voucher_types, fetch_user_accounts, fetch_header_accounts,
    search_user_agents, search_user_costcenters, search_user_projects,
    save_voucher
)

# ============ Utilities ============
def num(s) -> Decimal:
    """تحويل رقم مع دعم أرقام عربية/فارسية وفواصل."""
    if s is None:
        return Decimal("0")
    trans = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٬٫", "01234567890123456789,.")
    z = str(s).strip().translate(trans)
    if z in ("", ".", ","):
        return Decimal("0")
    z = z.replace("٬", ",").replace("٫", ".").replace(",", ".")
    try:
        return Decimal(z)
    except:
        return Decimal("0")

def _is_guid(x: str) -> bool:
    try:
        uuid.UUID(str(x))
        return True
    except:
        return False

def _tf_guid_value(tf: ft.TextField):
    """يرجّع GUID من data إن وُضعت عبر البحث، أو من value إن كانت GUID."""
    v = getattr(tf, "data", None)
    if v and _is_guid(v):
        return v
    raw = (tf.value or "").strip()
    return raw if _is_guid(raw) else None

def _search_and_set_item(page, usg: str, tf: ft.TextField, dropdown: ft.Dropdown = None, search_fn=None):
    """
    - يبحث نصيًا.
    - يعرض اقتراحات في Dropdown (key=GUID, text=الاسم).
    - عند الاختيار: يحط الاسم في TextField, والـ GUID في tf.data.
    """
    q = (tf.value or "").strip()

    # تفريغ أي حالة سابقة
    tf.error_text = None
    tf.data = None

    if not q:
        tf.value = ""
        if dropdown:
            dropdown.visible = False
            dropdown.options = []
            dropdown.value = None
        page.update()
        return

    print(f"🔍 بحث: {q} - نوع: {'رقمي' if q.isdigit() else 'نصي'}")
    results = search_fn(usg, q, limit=10) if search_fn else []

    if dropdown is not None:
        # بناء الخيارات: key=GUID, text=عرض
        dropdown.options = [ft.dropdown.Option(key=gid, text=name) for gid, name in results]
        dropdown.value = None
        dropdown.visible = bool(results)

        # مهم: on_change لازم ياخذ الـ key المختار ويحوّله لنص/GUID صح
        def _on_pick(e: ft.ControlEvent):
            sel_key = e.control.value  # ده الـ GUID (key)
            sel_opt = next((opt for opt in e.control.options if opt.key == sel_key), None)
            if sel_opt:
                tf.data = sel_opt.key      # GUID
                tf.value = sel_opt.text    # الاسم للعرض
            dropdown.visible = False
            page.update()

        dropdown.on_change = _on_pick

        if not results:
            tf.error_text = "لا نتائج"
            dropdown.visible = False

        page.update()
        return

    # لو مفيش Dropdown (مثلاً في اختيار تلقائي): خد أول نتيجة
    if results:
        gid, name = results[0]
        tf.value = name   # عرض الاسم
        tf.data = gid     # تخزين الـ GUID
    else:
        tf.error_text = "لا نتائج"
    page.update()

# ---------- Lookup dialog ----------
def open_lookup_dialog(page: ft.Page, title: str, search_fn, on_pick):
    """
    search_fn(q:str)-> List[(id,label)]
    on_pick(id,label) -> None
    """
    results_col = ft.Column(spacing=4, scroll=ft.ScrollMode.ADAPTIVE)
    status_txt = ft.Text("", size=12, color=ft.Colors.GREY_600)

    def do_search(q):
        try:
            rows = search_fn(q or "")
        except Exception:
            rows = []
        results_col.controls.clear()
        if not rows:
            status_txt.value = "لا نتائج"
        else:
            status_txt.value = f"{len(rows)} نتيجة"
            for gid, label in rows:
                b = ft.TextButton(
                    content=ft.Row(spacing=8, controls=[
                        ft.Icon(ft.Icons.SEARCH), ft.Text(label, no_wrap=True)
                    ]),
                    on_click=lambda e, _gid=gid, _label=label: (
                        on_pick(_gid, _label), setattr(dlg, "open", False), page.update()
                    )
                )
                results_col.controls.append(b)
        page.update()

    tf_q = ft.TextField(
        label="ابحث بالاسم/الكود/الهاتف", autofocus=True,
        on_change=lambda e: do_search(e.control.value)
    )

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(title),
        content=ft.Container(
            width=520,
            content=ft.Column(
                spacing=10,
                controls=[tf_q, status_txt, ft.Container(height=280, content=results_col)]
            )
        ),
        actions=[ft.TextButton("إغلاق", on_click=lambda e: setattr(dlg, "open", False))]
    )

    page.dialog = dlg
    dlg.open = True
    page.update()
    do_search("")

# ============ Main UI ============
def make_voucher_tab(page: ft.Page, current_user: dict):
    usg = current_user.get("UsGuide") or ""
    print(f"🔍 تحميل أنواع السندات للمستخدم: {usg}")

    types = fetch_user_voucher_types(usg)
    accounts = fetch_user_accounts(usg)
    header_accounts = fetch_header_accounts(usg)

    print(f"🔍 أنواع السندات: {len(types)} | حسابات السطور: {len(accounts)} | حسابات الرأس: {len(header_accounts)}")

    voucher_mode = ft.RadioGroup(
        value="multi",
        content=ft.Column([
            ft.Radio(value="single",  label="🔹 قيد طرف واحد (توازن تلقائي)"),
            ft.Radio(value="multi",   label="🔸 قيد متعدد الأطراف (توازن يدوي)"),
            ft.Radio(value="per-line",label="🟢 قيد مقابل لكل سطر"),
        ])
    )

    cmb_type = ft.Dropdown(
        label="نوع السند", width=280,
        options=[ft.dropdown.Option(key=i, text=n) for i, n in types],
        value=(types[0][0] if types else None)
    )

    txt_doc_date = ft.TextField(label="تاريخ السند", read_only=True, width=220, value=date.today().isoformat())
    dp_date = ft.DatePicker(
        first_date=date(2000, 1, 1), last_date=date(2100, 12, 31),
        on_change=lambda e: (setattr(txt_doc_date, "value",
                                     e.control.value.strftime("%Y-%m-%d") if e.control.value else ""),
                             page.update())
    )
    page.overlay.append(dp_date)
    txt_doc_date.suffix = ft.IconButton(icon=ft.Icons.EVENT, tooltip="اختر التاريخ",
                                        on_click=lambda e: dp_date.pick_date())

    txt_docno = ft.TextField(label="رقم داخلي (اختياري/معلوم)", width=240)

    cmb_header_account = ft.Dropdown(
        label="الحساب المتمم (اختياري)", width=400,
        options=[ft.dropdown.Option(key=i, text=n) for i, n in header_accounts],
        visible=False
    )

    # ===== رأس: متعامل / مركز كلفة / مشروع =====
    dd_agent_hdr = ft.Dropdown(width=260, visible=False, options=[], hint_text="اختر من القائمة")
    tf_agent_hdr = ft.TextField(
        label="بحث متعامل الرأس (رقم/اسم/هاتف/ملف)",
        width=260,
        hint_text="اكتب للبحث...",
        on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_agent_hdr, search_user_agents),
        on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_agent_hdr, search_user_agents)
    )
    btn_agent_hdr = ft.IconButton(
        icon=ft.Icons.SEARCH, tooltip="بحث متقدم",
        on_click=lambda e: open_lookup_dialog(
            page, "بحث المتعامل",
            lambda q: search_user_agents(usg, q, 30),
            lambda gid, label: (setattr(tf_agent_hdr, "value", label), setattr(tf_agent_hdr, "data", gid),
                                setattr(dd_agent_hdr, "visible", False), page.update())
        )
    )

    dd_cc_hdr = ft.Dropdown(width=260, visible=False, options=[], hint_text="اختر من القائمة")
    tf_cc_hdr = ft.TextField(
        label="بحث مركز كلفة (رقم/اسم)",
        width=260,
        hint_text="اكتب للبحث...",
        on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_cc_hdr, search_user_costcenters),
        on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_cc_hdr, search_user_costcenters)
    )
    btn_cc_hdr = ft.IconButton(
        icon=ft.Icons.SEARCH, tooltip="بحث مركز كلفة",
        on_click=lambda e: open_lookup_dialog(
            page, "بحث مركز كلفة",
            lambda q: search_user_costcenters(usg, q, 30),
            lambda gid, label: (setattr(tf_cc_hdr, "value", label), setattr(tf_cc_hdr, "data", gid),
                                setattr(dd_cc_hdr, "visible", False), page.update())
        )
    )

    dd_proj_hdr = ft.Dropdown(width=260, visible=False, options=[], hint_text="اختر من القائمة")
    tf_proj_hdr = ft.TextField(
        label="بحث مشروع (رقم/اسم)",
        width=260,
        hint_text="اكتب للبحث...",
        on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_proj_hdr, search_user_projects),
        on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_proj_hdr, search_user_projects)
    )
    btn_proj_hdr = ft.IconButton(
        icon=ft.Icons.SEARCH, tooltip="بحث مشروع",
        on_click=lambda e: open_lookup_dialog(
            page, "بحث مشروع",
            lambda q: search_user_projects(usg, q, 30),
            lambda gid, label: (setattr(tf_proj_hdr, "value", label), setattr(tf_proj_hdr, "data", gid),
                                setattr(dd_proj_hdr, "visible", False), page.update())
        )
    )

    txt_curr = ft.TextField(label="العملة", value="EGP", width=120)
    txt_rate = ft.TextField(label="سعر الصرف", value="1", width=120, text_align=ft.TextAlign.RIGHT)

    txt_notes = ft.TextField(label="ملاحظات", multiline=True, min_lines=2, expand=True)

    lines_holder = ft.Column(spacing=8, expand=True)
    total_debit_txt = ft.Text("المجموع مدين: 0.00", weight=ft.FontWeight.BOLD)
    total_credit_txt = ft.Text("المجموع دائن: 0.00", weight=ft.FontWeight.BOLD)

    def _get_doc_date() -> datetime:
        try:
            return datetime.strptime((txt_doc_date.value or "").strip(), "%Y-%m-%d")
        except:
            return datetime.now()

    def on_mode_change(e):
        need_header = voucher_mode.value in ("single", "per-line")
        cmb_header_account.visible = need_header
        if need_header:
            if not cmb_header_account.value and header_accounts:
                cmb_header_account.value = header_accounts[0][0]
            cmb_header_account.label = "الحساب المتمم (إجباري) ✅"
            cmb_header_account.bgcolor = ft.Colors.YELLOW_50
            cmb_header_account.border_color = ft.Colors.GREEN_600
        else:
            cmb_header_account.label = "الحساب المتمم (اختياري)"
            cmb_header_account.bgcolor = None
            cmb_header_account.border_color = None
        page.update()

    voucher_mode.on_change = on_mode_change
    on_mode_change(None)

    def _recalc_totals():
        total_deb = sum([num(row.controls[1].value) for row in lines_holder.controls if len(row.controls) > 2])
        total_crd = sum([num(row.controls[2].value) for row in lines_holder.controls if len(row.controls) > 2])
        total_debit_txt.value = f"المجموع مدين: {total_deb:,.2f}"
        total_credit_txt.value = f"المجموع دائن: {total_crd:,.2f}"
        total_credit_txt.color = ft.Colors.RED_700 if (total_deb != total_crd and voucher_mode.value == "multi") else None
        page.update()

    def _add_line():
        cmb_acc = ft.Dropdown(
            label="الحساب", width=300,
            options=[ft.dropdown.Option(key=i, text=n) for i, n in accounts],
            on_change=lambda e: _recalc_totals()
        )
        tf_deb = ft.TextField(label="مدين", width=120, text_align=ft.TextAlign.RIGHT,
                              on_change=lambda e: _recalc_totals())
        tf_crd = ft.TextField(label="دائن", width=120, text_align=ft.TextAlign.RIGHT,
                              on_change=lambda e: _recalc_totals())
        tf_notes = ft.TextField(label="ملاحظات السطر", width=240)

        dd_agent = ft.Dropdown(width=200, visible=False, options=[], hint_text="اختر من القائمة")
        tf_agent = ft.TextField(
            label="بحث متعامل (رقم/اسم/هاتف/ملف)",
            width=200, hint_text="اكتب للبحث...",
            on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_agent, search_user_agents),
            on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_agent, search_user_agents)
        )
        btn_agent = ft.IconButton(
            icon=ft.Icons.SEARCH, tooltip="بحث متعامل",
            on_click=lambda e: open_lookup_dialog(
                page, "بحث المتعامل",
                lambda q: search_user_agents(usg, q, 30),
                lambda gid, label: (setattr(tf_agent, "value", label), setattr(tf_agent, "data", gid),
                                    setattr(dd_agent, "visible", False), page.update())
            )
        )

        dd_cc = ft.Dropdown(width=180, visible=False, options=[], hint_text="اختر من القائمة")
        tf_cc = ft.TextField(
            label="بحث مركز كلفة (رقم/اسم)",
            width=180, hint_text="اكتب للبحث...",
            on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_cc, search_user_costcenters),
            on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_cc, search_user_costcenters)
        )
        btn_cc = ft.IconButton(
            icon=ft.Icons.SEARCH, tooltip="بحث مركز كلفة",
            on_click=lambda e: open_lookup_dialog(
                page, "بحث مركز كلفة",
                lambda q: search_user_costcenters(usg, q, 30),
                lambda gid, label: (setattr(tf_cc, "value", label), setattr(tf_cc, "data", gid),
                                    setattr(dd_cc, "visible", False), page.update())
            )
        )

        dd_proj = ft.Dropdown(width=180, visible=False, options=[], hint_text="اختر من القائمة")
        tf_proj = ft.TextField(
            label="بحث مشروع (رقم/اسم)",
            width=180, hint_text="اكتب للبحث...",
            on_change=lambda e: _search_and_set_item(page, usg, e.control, dd_proj, search_user_projects),
            on_submit=lambda e: _search_and_set_item(page, usg, e.control, dd_proj, search_user_projects)
        )
        btn_proj = ft.IconButton(
            icon=ft.Icons.SEARCH, tooltip="بحث مشروع",
            on_click=lambda e: open_lookup_dialog(
                page, "بحث مشروع",
                lambda q: search_user_projects(usg, q, 30),
                lambda gid, label: (setattr(tf_proj, "value", label), setattr(tf_proj, "data", gid),
                                    setattr(dd_proj, "visible", False), page.update())
            )
        )

        rm_btn = ft.IconButton(icon=ft.Icons.DELETE, icon_color=ft.Colors.RED)

        row = ft.Row(
            spacing=8,
            controls=[
                cmb_acc, tf_deb, tf_crd, tf_notes,
                ft.Column([tf_agent, dd_agent]), btn_agent,
                ft.Column([tf_cc, dd_cc]), btn_cc,
                ft.Column([tf_proj, dd_proj]), btn_proj, rm_btn
            ],
            wrap=True
        )
        rm_btn.on_click = lambda e, _row=row: _remove_row(_row)
        lines_holder.controls.append(row)
        page.update()

    def _remove_row(row_to_remove):
        try:
            if row_to_remove in lines_holder.controls:
                lines_holder.controls.remove(row_to_remove)
                _recalc_totals()
                page.update()
        except Exception as e:
            print(f"❌ خطأ في حذف السطر: {e}")

    def _collect_and_save(e):
        print("🔍 بدء عملية حفظ السند...")
        mode = voucher_mode.value
        if not cmb_type.value:
            snack(page, "اختر نوع السند"); return

        exr = num(txt_rate.value)
        if exr <= 0:
            snack(page, "سعر الصرف غير صحيح"); return

        header_account = None
        if mode in ("single", "per-line"):
            if not cmb_header_account.value:
                snack(page, "اختر الحساب المتمم في الرأس"); return
            header_account = cmb_header_account.value

        lines = []
        for i, row in enumerate(lines_holder.controls, start=1):
            ctrls = row.controls
            if len(ctrls) < 11:
                continue
            cmb_acc, tf_deb, tf_crd, tf_notes = ctrls[0], ctrls[1], ctrls[2], ctrls[3]
            tf_agent = ctrls[4].controls[0]
            tf_cc    = ctrls[6].controls[0]
            tf_proj  = ctrls[8].controls[0]

            deb = num(tf_deb.value)
            crd = num(tf_crd.value)
            if deb == 0 and crd == 0:
                continue
            if not cmb_acc.value:
                snack(page, f"السطر {i}: بلا حساب"); return
            if deb > 0 and crd > 0:
                snack(page, f"السطر {i}: لا يجوز إدخال مدين ودائن معًا"); return

            lines.append({
                "AccountGuide": cmb_acc.value,
                "Debit": float(deb),
                "Credit": float(crd),
                "LineNotes": (tf_notes.value or "").strip(),
                "AgentGuide": _tf_guid_value(tf_agent),
                "CostCenterGuide": _tf_guid_value(tf_cc),
                "ProjectGuide": _tf_guid_value(tf_proj),
            })

        if not lines:
            snack(page, "لا توجد سطور للحفظ"); return

        header = {
            "TypeGuide": cmb_type.value,
            "DocDate": _get_doc_date(),
            "DocNo": (txt_docno.value or "").strip() or None,
            "HeaderAccountGuide": header_account,
            "AgentGuide": _tf_guid_value(tf_agent_hdr),
            "ProjectGuide": _tf_guid_value(tf_proj_hdr),
            "CostCenterGuide": _tf_guid_value(tf_cc_hdr),
            "Currency": (txt_curr.value or "EGP").strip(),
            "ExchRate": float(exr),
            "Notes": (txt_notes.value or "").strip(),
            "CreatedBy": (current_user.get("UserName") or "").strip(),
            "UserGuide": usg,
        }

        ok, msg = save_voucher(header, lines, mode)
        snack(page, msg, ok=ok)
        print(f"🔍 نتيجة الحفظ: {ok} - {msg}")

        if ok:
            lines_holder.controls.clear()
            _add_line(); _add_line()
            _recalc_totals()
            txt_notes.value = ""; txt_docno.value = ""
            cmb_type.value = (types[0][0] if types else "")
            cmb_header_account.value = ""
            for tf in (tf_agent_hdr, tf_cc_hdr, tf_proj_hdr):
                tf.value = ""; tf.data = None
            txt_curr.value = "EGP"; txt_rate.value = "1"
            voucher_mode.value = "multi"; on_mode_change(None)
            page.update()

    add_btn = ft.FilledButton("سطر جديد", icon=ft.Icons.ADD, on_click=lambda e: _add_line())
    save_btn = ft.FilledButton("حفظ السند", icon=ft.Icons.SAVE,
                               bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE,
                               on_click=_collect_and_save)

    _add_line(); _add_line()

    return ft.Container(
        padding=12,
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                    ft.Text("سندات مالية", size=18, weight=ft.FontWeight.BOLD),
                    ft.Container(bgcolor=ft.Colors.INDIGO_600, border_radius=16,
                                 padding=ft.padding.symmetric(horizontal=10, vertical=6),
                                 content=ft.Row(spacing=6, controls=[
                                     ft.Icon(ft.Icons.RECEIPT_LONG, color=ft.Colors.WHITE, size=16),
                                     ft.Text("TBL010 + TBL038", color=ft.Colors.WHITE, size=12),
                                 ]))
                ]),
                card("رأس السند",
                     ft.Column([
                         ft.Row(spacing=10, controls=[cmb_type, txt_doc_date, txt_docno]),
                         ft.Row(spacing=10, controls=[voucher_mode]),
                         ft.Row(spacing=10, controls=[cmb_header_account, txt_curr, txt_rate]),
                         ft.Row(spacing=10, controls=[
                             ft.Column([tf_agent_hdr, dd_agent_hdr]), btn_agent_hdr,
                             ft.Column([tf_cc_hdr, dd_cc_hdr]),       btn_cc_hdr,
                             ft.Column([tf_proj_hdr, dd_proj_hdr]),   btn_proj_hdr
                         ]),
                         txt_notes
                     ])),
                card("سطور السند",
                     ft.Row(spacing=10, controls=[add_btn, save_btn]),
                     ft.Container(
                         content=ft.ListView(controls=[lines_holder], expand=True, auto_scroll=False),
                         height=360, border=ft.border.all(1, ft.Colors.GREY_300),
                         border_radius=6, padding=6, bgcolor=ft.Colors.GREY_50
                     ),
                     ft.Row(spacing=20, controls=[total_debit_txt, total_credit_txt])),
            ]
        )
    )
