# -*- coding: utf-8 -*-
import flet as ft
from db_core import auth_user
from ui_pharmacy import make_issue_tab, make_return_tab
from ui_vouchers import make_voucher_tab

def main(page: ft.Page):
    page.title = "Tadawy — Pharmacy & Vouchers"
    page.rtl = True
    page.scroll = ft.ScrollMode.ADAPTIVE
    page.theme = ft.Theme(font_family="Tajawal")
    page.bgcolor = ft.Colors.GREY_100

    current_user = {"UsGuide": None, "UserName": ""}

    txt_user = ft.TextField(label="اسم المستخدم", width=320,
                            prefix_icon=ft.Icons.PERSON, text_align=ft.TextAlign.RIGHT)
    txt_pass = ft.TextField(label="كلمة المرور", width=320,
                            prefix_icon=ft.Icons.LOCK, password=True, can_reveal_password=True,
                            text_align=ft.TextAlign.RIGHT, on_submit=lambda e: do_login(e))
    login_status = ft.Text("", color=ft.Colors.RED_600)

    def do_login(e):
        u = (txt_user.value or "").strip()
        p = (txt_pass.value or "").strip()
        if not u or not p:
            login_status.value = "أدخل اسم المستخدم وكلمة المرور"; page.update(); return
        info = auth_user(u, p)
        if not info or not info.get("UsGuide"):
            login_status.value = "بيانات الدخول غير صحيحة"; page.update(); return
        current_user["UsGuide"] = info["UsGuide"]
        current_user["UserName"] = info.get("UserName", u)
        show_main()

    def logout(e):
        current_user["UsGuide"] = None
        current_user["UserName"] = ""
        page.appbar = None
        page.clean()
        page.add(login_view)
        page.update()

    def show_main():
        page.clean()
        page.appbar = ft.AppBar(
            title=ft.Text("Tadawy — الصيدلية والسندات"),
            center_title=True, bgcolor=ft.Colors.BLUE_600,
            actions=[ft.Row(spacing=10, controls=[
                ft.Icon(ft.Icons.ACCOUNT_CIRCLE, color=ft.Colors.WHITE),
                ft.Text(current_user["UserName"], color=ft.Colors.WHITE),
                ft.VerticalDivider(color=ft.Colors.WHITE24, width=1),
                ft.IconButton(icon=ft.Icons.LOGOUT, icon_color=ft.Colors.WHITE,
                              tooltip="تسجيل الخروج", on_click=logout)])]
        )
        tabs = ft.Tabs(
            # === POS embedded tab (added) ===
            from ui_pos_embedded import make_pos_tab
            try:
                tabs.tabs.append(make_pos_tab(page, current_user))
            except Exception as _ex:
                print('POS tab injection failed:', _ex)
            tabs=[
                ft.Tab(text="صرف مرضى", icon=ft.Icons.LOCAL_PHARMACY,
                       content=make_issue_tab(page, current_user)),
                ft.Tab(text="مرتجع مرضى", icon=ft.Icons.UNDO,
                       content=make_return_tab(page, current_user)),
                ft.Tab(text="سندات مالية", icon=ft.Icons.RECEIPT_LONG,
                       content=make_voucher_tab(page, current_user)),
            ],
            selected_index=0, expand=True, animation_duration=150
        )
        page.add(tabs); page.update()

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
                ])
        )
    )
    login_view = ft.Container(content=login_card, alignment=ft.alignment.center, expand=True)
    page.add(login_view)

if __name__ == "__main__":
    ft.app(target=main, view=ft.AppView.WEB_BROWSER)