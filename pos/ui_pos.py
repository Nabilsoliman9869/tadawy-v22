
# -*- coding: utf-8 -*-
import uuid
from datetime import datetime
from decimal import Decimal
import flet as ft

from .constants import COLORS, ACCENT_PALETTE, ICON
from .db import get_conn
from .auth_acl import fetch_acl
from .lookups import (fetch_stores, fetch_currencies, fetch_parties_by_group,
                      fetch_projects_names, fetch_costcenters_names, fetch_user_billtypes)
from .search_pricing import (search_items, find_product_by_code_or_barcode, get_price_for_product)
from .sqlhelpers import _table_cols, _pick
from .utils import quantize2, fmt_money, _clean_ids

class POSApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.page.title = "Extra POS — SQL Server (v2.4)"
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.padding = 10
        self.page.scroll = ft.ScrollMode.AUTO
        self.page.rtl = True

        self.cn = get_conn()
        if not self.cn:
            self._show_connection_error(); return

        # State
        self.current_user = None
        self.acl = None
        self.allowed_billtypes = []
        self.billtype_meta = {}
        self.bill_tab_ids = []
        self.accent_color = ACCENT_PALETTE[0]

        self.item_groups = []
        self.item_groups_active = None
        self.agent_groups = []
        self.store_groups = []
        self.project_ids = []
        self.costcenter_ids = []

        self.store_map = {}
        self.curr_map = {}
        self.party_map = {}
        self.proj_map = {}
        self.cc_map = {}

        self.current_billtype = None
        self.invoice_items = []
        self.total_amount = Decimal('0.00')

        # Party selection
        self.selected_party_guid = None
        self.selected_project_guid = None
        self.selected_cc_guid = None

        # Search
        self.search_selected = set()
        self.search_data_cache = []

        # UI refs
        self.status_text = None
        self.status_icon = None
        self.accent_bar = None

        self._build_login_ui()

    # ---------- Login ----------
    def _show_connection_error(self):
        self.page.clean()
        msg = ft.Column([
            ft.Text("خطأ في الاتصال", size=24, weight=ft.FontWeight.BOLD, color=COLORS["ERR"]),
            ft.Text("تعذر الاتصال بقاعدة البيانات. تأكد من الاتصال والإعدادات."),
            ft.ElevatedButton("إعادة المحاولة", on_click=lambda e: self._retry_connection())
        ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.page.add(ft.Container(content=msg, alignment=ft.alignment.center, expand=True))
        self.page.update()

    def _retry_connection(self):
        from .db import get_conn
        self.cn = get_conn()
        if self.cn: self._build_login_ui()
        else: self._show_connection_error()

    def _build_login_ui(self):
        self.page.clean()
        self.user_field = ft.TextField(label="اسم المستخدم", width=320, text_align=ft.TextAlign.RIGHT)
        self.pass_field = ft.TextField(label="كلمة المرور", width=320, password=True, can_reveal_password=True, text_align=ft.TextAlign.RIGHT)
        login_btn = ft.ElevatedButton(text="دخول", on_click=self._do_login, width=220)

        temp_status = ft.Container(
            content=ft.Row([
                ft.Icon(name=ICON("INFO"), color=COLORS["INFO"], size=18),
                ft.Text("أدخل بيانات الدخول للبدء", size=14, color=COLORS["TEXT"])
            ], spacing=8),
            bgcolor=COLORS["GREY"], padding=8, 
            border=ft.border.only(top=ft.BorderSide(1, COLORS["BORDER"]))
        )

        col = ft.Column(
            [ft.Text("تسجيل الدخول", size=24, weight=ft.FontWeight.BOLD),
             self.user_field, self.pass_field, login_btn, temp_status],
            alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=16
        )
        self.page.add(ft.Container(content=col, alignment=ft.alignment.center, expand=True))
        self.page.update()

    async def _do_login(self, e):
        if not self.cn: 
            self._show_snackbar("لا يوجد اتصال بقاعدة البيانات")
            return
        u, p = self.user_field.value.strip(), self.pass_field.value.strip()
        if not u or not p: 
            self._show_snackbar("أدخل اسم مستخدم وكلمة مرور.")
            return
        self._show_snackbar("جاري التحقق من بيانات الدخول...")
        # NOTE: Using direct query to TBL013 to avoid dependency on external db_core
        cur = self.cn.cursor()
        cur.execute("SELECT UsGuide, UserName FROM dbo.TBL013 WHERE UserName=? AND CAST(Notes AS nvarchar(MAX))=?", (u,p))
        row = cur.fetchone()
        if not row: 
            self._show_snackbar("بيانات الدخول غير صحيحة.")
            return
        self.current_user = (str(row.UsGuide), row.UserName)
        self._show_snackbar("تم الدخول بنجاح، جاري تحميل الصلاحيات...")

        self.acl = fetch_acl(self.cn, self.current_user[0])
        self.item_groups   = self.acl.get("ItemGroups") or []
        self.agent_groups  = self.acl.get("AgentGroups") or []
        self.store_groups  = self.acl.get("StoreGroups") or []
        self.project_ids   = self.acl.get("Projects") or []
        self.costcenter_ids= self.acl.get("CostCenters") or []

        self._show_snackbar("جاري تحميل أنماط الفواتير...")
        bts = fetch_user_billtypes(self.cn, self.current_user[0])
        if not bts: 
            self._show_snackbar("لا توجد أنماط مفعلة لهذا المستخدم.")
            return
        self.allowed_billtypes = bts
        self.billtype_meta = {str(bt.CardGuide): bt for bt in bts}
        self.bill_tab_ids  = [str(bt.CardGuide) for bt in bts]

        self._show_snackbar("جاري تحميل البيانات الأساسية...")
        self.store_map = dict(fetch_stores(self.cn, self.store_groups))
        self.curr_map  = dict(fetch_currencies(self.cn))
        self.party_map = dict(fetch_parties_by_group(self.cn, self.agent_groups))
        self.proj_map  = dict(fetch_projects_names(self.cn, self.project_ids))
        self.cc_map    = dict(fetch_costcenters_names(self.cn, self.costcenter_ids))

        self._show_snackbar("جاري تحميل واجهة المستخدم...")
        self._build_pos_ui()
        self._set_status("جاهز للعمل - اختر نمط الفاتورة لبدء العمل", "ok")

    # ---------- POS UI ----------
    def _dropdown_options(self, the_map):
        return [ft.dropdown.Option(text=v, key=k) for k, v in the_map.items()]

    def _build_pos_ui(self):
        from .search_pricing import search_items, find_product_by_code_or_barcode, get_price_for_product
        self.page.clean()

        tabs_list = [ft.Tab(text=bt.InvoiceName) for bt in self.allowed_billtypes]
        self.bill_tabs = ft.Tabs(tabs=tabs_list, selected_index=0, on_change=self._on_bill_tab_change)

        self.accent_bar = ft.Container(height=4, bgcolor=self.accent_color, border_radius=2, expand=True)
        self.billtype_title = ft.Text("—", size=22, weight=ft.FontWeight.BOLD, color=self.accent_color)

        self.party_field = ft.TextField(
            label="ابحث عن المتعامل (اسم/رقم بطاقة)",
            width=420,
            on_change=self._on_party_search,
            on_submit=self._on_party_submit,
            hint_text="اكتب جزء من الاسم أو رقم البطاقة ثم اختر من القائمة"
        )
        self.party_suggestions = ft.Container(
            visible=False,
            content=ft.ListView(controls=[], height=160, spacing=2, padding=6),
            border=ft.border.all(1, COLORS["BORDER"]), border_radius=6, bgcolor=COLORS["GREY"]
        )

        self.store_dropdown    = ft.Dropdown(label="المخزن",  options=self._dropdown_options(self.store_map), width=220, on_change=lambda e: self._set_status("تم تغيير المخزن.", "info"))
        self.currency_dropdown = ft.Dropdown(label="العملة",  options=self._dropdown_options(self.curr_map), width=160, on_change=lambda e: self._set_status("تم تغيير العملة.", "info"))
        self.project_dropdown  = ft.Dropdown(label="المشروع", options=self._dropdown_options(self.proj_map), width=300, on_change=lambda e: (self._select_project(e.control.value, self.proj_map.get(e.control.value,"")), self._set_status("تم اختيار مشروع.", "info")))
        self.costcenter_dropdown=ft.Dropdown(label="مركز الكلفة", options=self._dropdown_options(self.cc_map), width=240, on_change=lambda e: (self._select_costcenter(e.control.value, self.cc_map.get(e.control.value,"")), self._set_status("تم اختيار مركز كلفة.", "info")))
        self.notes_field       = ft.TextField(label="ملاحظة", width=320, multiline=True, min_lines=1, max_lines=3)

        self.item_search_field = ft.TextField(label="ابحث بالصنف أو الباركود", width=600, on_change=self._on_item_search_change, on_submit=self._on_item_search_submit)
        self.results_panel_list = ft.ListView(height=220, spacing=4, padding=8, controls=[])
        self.results_panel = ft.Container(visible=False, content=self.results_panel_list, bgcolor=COLORS["GREY"], border=ft.border.all(1, COLORS["BORDER"]), border_radius=8)
        self.add_selected_btn = ft.ElevatedButton(text="إضافة المحدد", icon=ICON("ADD"), on_click=lambda e: self._add_selected_results())

        self.items_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("الصنف", weight=ft.FontWeight.BOLD)),
                ft.DataColumn(ft.Text("الكمية"), numeric=True),
                ft.DataColumn(ft.Text("السعر"), numeric=True),
                ft.DataColumn(ft.Text("الإجمالي"), numeric=True),
                ft.DataColumn(ft.Text("إجراءات")),
            ],
            rows=[],
        )

        self.barcode_field = ft.TextField(label="أدخل الباركود/الكود ثم Enter", width=300, on_submit=self._add_by_barcode)
        self.barcode_btn = ft.ElevatedButton(text="إضافة بالباركود", icon=ICON("QR_CODE_SCANNER"), on_click=self._add_by_barcode)

        self.total_text = ft.Text("0.00", size=18, weight=ft.FontWeight.BOLD)
        test_btn = ft.ElevatedButton(text="تجربة (Rollback)", on_click=lambda e: self.save_invoice(False))
        save_btn = ft.ElevatedButton(
            text="حفظ (Commit)", icon=ICON("SAVE"),
            on_click=lambda e: (self._set_status("راجِع جيدًا بيانات الإضافة قبل الحفظ.", "warn"), self.save_invoice(True)),
            style=ft.ButtonStyle(color=COLORS["WHITE"], bgcolor=COLORS["GREEN"])
        )

        self.status_icon = ft.Icon(name=ICON("INFO"), color=COLORS["INFO"], size=18)
        self.status_text = ft.Text("جاري التهيئة...", size=14, color=COLORS["TEXT"])
        status_bar = ft.Container(
            bgcolor=COLORS["GREY"], padding=8, border=ft.border.only(top=ft.BorderSide(1, COLORS["BORDER"])),
            content=ft.Row([self.status_icon, self.status_text], spacing=8)
        )

        self.page.add(
            ft.Column([
                ft.Row([self.bill_tabs, self.billtype_title], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                self.accent_bar,
                ft.Divider(),

                ft.ResponsiveRow([
                    ft.Container(ft.Column([ft.Text("المتعامل"), self.party_field, self.party_suggestions], spacing=6), col=6),
                    ft.Container(ft.Column([ft.Text("المخزن"), self.store_dropdown], spacing=6), col=3),
                    ft.Container(ft.Column([ft.Text("العملة"), self.currency_dropdown], spacing=6), col=3),
                ], run_spacing=10),

                ft.ResponsiveRow([
                    ft.Container(ft.Column([ft.Text("المشروع"), self.project_dropdown], spacing=6), col=6),
                    ft.Container(ft.Column([ft.Text("مركز الكلفة"), self.costcenter_dropdown], spacing=6), col=3),
                    ft.Container(ft.Column([ft.Text("ملاحظة"), self.notes_field], spacing=6), col=3),
                ], run_spacing=10),

                ft.Divider(),

                ft.Row([self.item_search_field], alignment=ft.MainAxisAlignment.START),
                self.results_panel,
                ft.Row([self.barcode_field, self.barcode_btn, self.add_selected_btn], wrap=True, spacing=10),

                ft.Divider(),

                ft.Text("عناصر الفاتورة", size=16, weight=ft.FontWeight.BOLD),
                ft.Container(content=self.items_table, border=ft.border.all(1, COLORS["BORDER"]), border_radius=8, padding=8, height=360),

                ft.Divider(),

                ft.Row([
                    ft.Row([ft.Text("الإجمالي الصافي:", size=16), self.total_text]),
                    ft.Row([test_btn, save_btn], spacing=10)
                ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),

                status_bar,
            ], spacing=10)
        )

        if self.allowed_billtypes:
            self._switch_billtype(self.bill_tab_ids[0])
        self.page.update()

    # ---------- Tabs handlers ----------
    def _on_bill_tab_change(self, e):
        new_index = self.bill_tabs.selected_index
        if new_index is None or new_index < 0 or new_index >= len(self.bill_tab_ids): return
        new_guid = self.bill_tab_ids[new_index]
        self._clear_current_bill_data()
        self._switch_billtype(new_guid)

    def _clear_current_bill_data(self):
        self._set_status("جاري تصفير البيانات للفاتورة الجديدة...", "info")
        self.invoice_items.clear()
        self._rebuild_items_table()
        self._recalculate_total()
        self.party_field.value = ""
        self.selected_party_guid = None
        self.project_dropdown.value = None
        self.selected_project_guid = None
        self.costcenter_dropdown.value = None
        self.selected_cc_guid = None
        self.notes_field.value = ""
        self.item_search_field.value = ""
        self._hide_results_panel()
        self._set_status("تم تصفير بيانات الفاتورة السابقة", "info")

    def _switch_billtype(self, billtype_guid: str):
        self.current_billtype = billtype_guid
        idx = self.bill_tab_ids.index(billtype_guid) if billtype_guid in self.bill_tab_ids else 0
        self.accent_color = ACCENT_PALETTE[idx % len(ACCENT_PALETTE)]
        self.accent_bar.bgcolor = self.accent_color
        self.billtype_title.color = self.accent_color

        self._set_status(f"جاري تحميل إعدادات النمط الجديد...", "info")

        meta = self.billtype_meta.get(billtype_guid)
        if meta:
            self.billtype_title.value = str(meta.InvoiceName)
            ag = getattr(meta, "AgentsGroup", None)
            if ag:
                self.party_map = dict(fetch_parties_by_group(self.cn, _clean_ids([str(ag)])))
            else:
                self.party_map = dict(fetch_parties_by_group(self.cn, self.agent_groups))
            dg = getattr(meta, "DefaultGroup", None)
            self.item_groups_active = _clean_ids([str(dg)]) if dg else (self.item_groups or None)
            try:
                if getattr(meta,"DefaultStore",None):
                    store_id = str(meta.DefaultStore)
                    for opt in self.store_dropdown.options:
                        if opt.key == store_id: self.store_dropdown.value = opt.key; break
                if getattr(meta,"DefaultCurrency",None):
                    cur_id = str(meta.DefaultCurrency)
                    for opt in self.currency_dropdown.options:
                        if opt.key == cur_id: self.currency_dropdown.value = opt.key; break
            except: pass

        self.page.update()
        self._set_status(f"تم التبديل إلى: {self.billtype_title.value} - جاهز للإضافة", "ok")

    # ---------- Party search ----------
    def _active_agent_groups_for_search(self):
        meta = self.billtype_meta.get(self.current_billtype)
        if meta and getattr(meta, 'AgentsGroup', None):
            return [str(meta.AgentsGroup)]
        return list(self.agent_groups) if self.agent_groups else None

    def _on_party_search(self, e):
        from .search_pricing import search_parties
        query = (self.party_field.value or "").strip()
        lv: ft.ListView = self.party_suggestions.content
        lv.controls.clear()
        if len(query) < 2:
            self.party_suggestions.visible = False
            self.page.update()
            return
        try:
            self._set_status("جاري البحث عن المتعاملين...", "info")
            groups = self._active_agent_groups_for_search()
            rows = search_parties(self.cn, query, groups, limit=60)
        except Exception as ex:
            self._show_snackbar(f"فشل بحث المتعاملين: {ex}")
            return
        for gid, display, name_only in rows[:12]:
            lv.controls.append(ft.ListTile(title=ft.Text(display), on_click=lambda ev, g=gid, n=name_only: self._select_party(g, n)))
        self.party_suggestions.visible = bool(lv.controls)
        self._set_status(f"تم العثور على {len(lv.controls)} متعامل", "info")
        self.page.update()

    def _on_party_submit(self, e):
        from .search_pricing import search_parties
        lv: ft.ListView = self.party_suggestions.content
        if lv.controls:
            try:
                groups = self._active_agent_groups_for_search()
                rows = search_parties(self.cn, self.party_field.value.strip(), groups, limit=1)
                if rows:
                    gid, _, name_only = rows[0]
                    self._select_party(gid, name_only)
                    return
            except: pass
        self._show_snackbar("اختر متعاملاً من القائمة بالضغط عليها أو Enter بعد ظهور النتائج.")

    def _select_party(self, guid, name):
        self.selected_party_guid = guid
        self.party_field.value = str(name)
        self.party_suggestions.visible = False
        self.page.update()
        self._set_status("تم تحديد المتعامل بنجاح.", "ok")

    def _select_project(self, guid, name): self.selected_project_guid = guid
    def _select_costcenter(self, guid, name): self.selected_cc_guid = guid

    # ---------- Items & totals ----------
    def _rebuild_items_table(self):
        self.items_table.rows.clear()
        for idx, item in enumerate(self.invoice_items):
            delete_btn = ft.IconButton(icon=ICON("DELETE"), tooltip="حذف", on_click=lambda e, i=idx: self._delete_item(i))
            self.items_table.rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(str(item["name"]))),
                    ft.DataCell(ft.Text(f"{item['qty']}")),
                    ft.DataCell(ft.Text(fmt_money(item['price']))),
                    ft.DataCell(ft.Text(fmt_money(item['total']))),
                    ft.DataCell(delete_btn)
                ])
            )

    def _add_item_to_table(self, name, qty, price, prodguid):
        nm = str(name or '')
        qty_d = Decimal(str(qty))
        price_d = quantize2(Decimal(str(price)))
        line_total = quantize2(qty_d * price_d)
        self.invoice_items.append({"name": nm, "qty": qty_d, "price": price_d, "total": line_total, "guid": prodguid})
        self._recalculate_total()
        self._rebuild_items_table()
        self.page.update()
        self._set_status(f"تم إضافة الصنف: {nm} × {qty_d}", "info")

    def _delete_item(self, index):
        if 0 <= index < len(self.invoice_items):
            self.invoice_items.pop(index)
            self._recalculate_total(); self._rebuild_items_table(); self.page.update()
            self._set_status(f"تم حذف صنف. المتبقي: {len(self.invoice_items)}.", "warn")

    def _recalculate_total(self):
        total = quantize2(sum((it["total"] for it in self.invoice_items), Decimal("0")))
        self.total_text.value = fmt_money(total)
        self.total_amount = total

    # ---------- Item search UI ----------
    def _on_item_search_change(self, e):
        query = self.item_search_field.value.strip()
        lv = self.results_panel_list
        lv.controls.clear()
        if not query:
            self._hide_results_panel(); return
        try:
            self._set_status("جاري البحث عن الأصناف...", "info")
            groups_for_search = self.item_groups_active if self.item_groups_active else self.item_groups
            data = search_items(self.cn, query, groups_for_search, limit=120, billtype_guid=self.current_billtype)
        except Exception as ex:
            self._show_snackbar(f"فشل البحث: {ex}"); return
        self.search_data_cache = data
        self.search_selected = set()
        for pg, nm, pr in data:
            qty_field = ft.TextField(value="1", width=80, text_align=ft.TextAlign.CENTER, height=40, content_padding=5)
            cb = ft.Checkbox(value=False, on_change=lambda ev, k=pg: self._toggle_select(k, ev.control.value))
            row = ft.Row(
                controls=[cb, ft.Text(str(nm), expand=True), ft.Text(fmt_money(pr), width=100),
                         qty_field, ft.IconButton(icon=ICON("ADD"), tooltip="إضافة",
                         on_click=lambda ev, name=nm, price=pr, guid=pg, qty_field=qty_field: self._add_from_search(name, price, guid, qty_field))],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER
            )
            lv.controls.append(row)
        self.results_panel.visible = True
        self._set_status(f"تم العثور على {len(data)} صنف", "info")
        self.page.update()

    def _on_item_search_submit(self, e):
        q = self.item_search_field.value.strip()
        if not q: return
        exact = find_product_by_code_or_barcode(self.cn, q, self.item_groups_active or self.item_groups)
        if exact:
            prod, name = exact
            price = get_price_for_product(self.cn, prod, self.current_billtype)
            qty_value = Decimal("1")
            self._add_item_to_table(name, qty_value, price, prod)
            self.item_search_field.value = ""
            self._hide_results_panel()
            self.page.update()
            return
        if len(self.search_data_cache) == 1:
            pg, nm, pr = self.search_data_cache[0]
            self._add_item_to_table(nm, Decimal('1'), pr, pg)
            self.item_search_field.value = ""
            self._hide_results_panel()
            self.page.update()

    def _toggle_select(self, product_guid, checked):
        if checked: self.search_selected.add(product_guid)
        else: self.search_selected.discard(product_guid)

    def _add_from_search(self, name, price, guid, qty_field):
        try:
            qty_value = Decimal(str(qty_field.value or "1"))
            if qty_value <= 0: qty_value = Decimal("1")
        except: qty_value = Decimal("1")
        self._add_item_to_table(name, qty_value, price, guid)
        self.item_search_field.value = ""
        self._hide_results_panel()
        self.page.update()

    def _add_selected_results(self):
        if not self.search_selected:
            self._show_snackbar("لم يتم اختيار عناصر من النتائج."); return
        self._set_status("جاري إضافة الأصناف المحددة...", "info")
        added_count = 0
        for i, (pg, nm, pr) in enumerate(self.search_data_cache):
            if pg in self.search_selected:
                if i < len(self.results_panel_list.controls):
                    row_control = self.results_panel_list.controls[i]
                    qty_field = None
                    for control in row_control.controls:
                        if isinstance(control, ft.TextField) and control.width == 80:
                            qty_field = control; break
                    try:
                        qty_value = Decimal(str(qty_field.value or "1")) if qty_field else Decimal("1")
                        if qty_value <= 0: qty_value = Decimal("1")
                    except: qty_value = Decimal("1")
                    self._add_item_to_table(nm, qty_value, pr, pg)
                    added_count += 1
        self.item_search_field.value = ""
        self._hide_results_panel()
        self._set_status(f"تم إضافة {added_count} صنف بنجاح", "ok")
        self.page.update()

    def _hide_results_panel(self):
        self.results_panel.visible = False
        self.results_panel_list.controls.clear()

    # ---------- Barcode quick add ----------
    def _add_by_barcode(self, e=None):
        code = (self.barcode_field.value or "").strip()
        if not code: return
        try:
            self._set_status("جاري البحث عن الصنف بالباركود...", "info")
            res = find_product_by_code_or_barcode(self.cn, code, self.item_groups_active or self.item_groups)
            if not res:
                smart = search_items(self.cn, code, self.item_groups_active or self.item_groups, limit=1, billtype_guid=self.current_billtype)
                if smart:
                    prod, name, price = smart[0]
                    qty_value = Decimal("1")
                    self._add_item_to_table(name, qty_value, price, prod)
                    self.barcode_field.value = ""; self.page.update(); 
                    self._set_status("تم إضافة الصنف بالباركود", "ok")
                    return
                self._show_snackbar("لم يتم العثور على الصنف."); return
            prod, name = res
            price = get_price_for_product(self.cn, prod, self.current_billtype)
            qty_value = Decimal("1")
            self._add_item_to_table(name, qty_value, price, prod)
            self.barcode_field.value = ""; self.page.update()
            self._set_status("تم إضافة الصنف بالباركود", "ok")
        except Exception as ex:
            self._show_snackbar(f"فشل الإضافة بالباركود/الكود: {ex}")

    # ---------- Status / Snackbar ----------
    def _set_status(self, msg: str, level: str = "info"):
        if hasattr(self, 'status_icon') and self.status_icon is not None:
            color = COLORS["INFO"]; icon = ICON("INFO")
            if level == "ok":    color, icon = COLORS["OK"],   ICON("CHECK_CIRCLE")
            if level == "warn":  color, icon = COLORS["WARN"], ICON("WARNING")
            if level == "err":   color, icon = COLORS["ERR"],  ICON("ERROR")
            self.status_icon.name  = icon
            self.status_icon.color = color
            self.status_text.value = str(msg)
            self.page.update()

    def _show_snackbar(self, message):
        self.page.snack_bar = ft.SnackBar(ft.Text(str(message)))
        self.page.snack_bar.open = True
        self.page.update()

    # ---------- Save ----------
    def save_invoice(self, commit: bool):
        if not self.cn: self._show_snackbar("لا يوجد اتصال بقاعدة البيانات"); return
        try:
            if not self.current_billtype:
                self._show_snackbar("اختر نمط فاتورة"); return
            store = self.store_dropdown.value
            if not store:
                self._show_snackbar("اختر مخزنًا"); return
            currency = self.currency_dropdown.value
            if not currency:
                self._show_snackbar("اختر عملة"); return
            if not self.invoice_items:
                self._show_snackbar("لا توجد عناصر"); return
            party = getattr(self, 'selected_party_guid', None)
            if not party:
                self._show_snackbar("يجب اختيار المتعامل من نتائج البحث."); return

            costcenter = getattr(self, 'selected_cc_guid', None)
            project    = getattr(self, 'selected_project_guid', None)
            notes      = self.notes_field.value.strip() or None

            self._set_status("جاري حفظ الفاتورة...", "info")
            cur = self.cn.cursor()

            cols_022 = _table_cols(self.cn, 'TBL022')
            header_store_col = _pick(cols_022, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreGuide'
            cols_023 = _table_cols(self.cn, 'TBL023')
            detail_store_col = _pick(cols_023, 'StoreGuide','StoreID','Store','StoreGuid') or 'StoreID'

            self._set_status("جاري ترقيم الفاتورة...", "info")
            bill_number = self._reserve_bill_number(cur)
            bill_guid   = str(uuid.uuid4())
            now = datetime.now()

            self._set_status("جاري حفظ رأس الفاتورة...", "info")
            cur.execute(f"""
                INSERT INTO dbo.TBL022(
                    MainGuide, CardGuide, AgentGuide, BillDate, CurrencyGuide, {header_store_col}, PayMethod,
                    BillNumber, PostToAccount, Posted, Notes, CostCenter, Project
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (self.current_billtype, bill_guid, party, now, currency, store, 2, bill_number, None, 1, notes, costcenter, project))

            self._set_status("جاري حفظ تفاصيل الفاتورة...", "info")
            for it in self.invoice_items:
                q = float(it["qty"])
                p = quantize2(it["price"])
                t = quantize2(it["total"])
                cur.execute(f"""
                    INSERT INTO dbo.TBL023 (MainGuide, Quantity, TotalValue, ProductGuide, {detail_store_col}, SalesPrice)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (bill_guid, q, t, it["guid"], store, p))

            if commit:
                self.cn.commit()
                self._show_snackbar(f"تم الحفظ! رقم الفاتورة: {bill_number}")
                self._set_status("تم حفظ الفاتورة بنجاح.", "ok")
                self.invoice_items.clear()
                self._rebuild_items_table(); self._recalculate_total()
                self.party_field.value = ""; self.selected_party_guid = None
                self.project_dropdown.value = None; self.selected_project_guid = None
                self.costcenter_dropdown.value = None; self.selected_cc_guid = None
                self.notes_field.value = ""
                self.page.update()
            else:
                self.cn.rollback()
                self._show_snackbar("تم الاختبار بنجاح")
                self._set_status("اختبار (Rollback) ناجح.", "info")
        except Exception as ex:
            try: self.cn.rollback()
            except: pass
            self._show_snackbar(f"خطأ: {ex}")
            self._set_status("حدث خطأ أثناء الحفظ.", "err")

    def _reserve_bill_number(self, cur):
        try:
            cur.execute("SELECT NEXT VALUE FOR dbo.BillNumberSeq;")
            return cur.fetchone()[0]
        except:
            cur.execute("SELECT ISNULL(MAX(BillNumber),0)+1 FROM dbo.TBL022 WITH (UPDLOCK, HOLDLOCK) WHERE MainGuide = ?", (self.current_billtype,))
            return cur.fetchone()[0]

def main(page: ft.Page):
    POSApp(page)
