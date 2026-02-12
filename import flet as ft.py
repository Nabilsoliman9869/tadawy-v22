import flet as ft
from ui_residence import make_residence_tab

def test(page: ft.Page):
    page.add(make_residence_tab(page, {"UsGuide": "00000000-0000-0000-0000-000000000000", "UserName": "test"}))

ft.app(target=test)