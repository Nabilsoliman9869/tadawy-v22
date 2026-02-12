# -*- coding: utf-8 -*-
import threading
import flet as ft

def debounce_call(page: ft.Page, wait_ms: int = 350):
    """يرجّع (schedule, timer_ref) — استدعِ schedule(callback) عند كل تغيير، وسيُنفَّذ callback بعد توقف الكتابة."""
    timer_ref = [None]
    def schedule(callback):
        def run():
            timer_ref[0] = None
            try:
                callback()
                page.update()
            except Exception:
                pass
        if timer_ref[0]:
            timer_ref[0].cancel()
        timer_ref[0] = threading.Timer(wait_ms / 1000.0, run)
        timer_ref[0].start()
    return schedule

def snack(page: ft.Page, msg: str, ok: bool = False):
    page.snack_bar = ft.SnackBar(
        content=ft.Text(msg),
        bgcolor=ft.Colors.GREEN if ok else ft.Colors.RED
    )
    page.snack_bar.open = True
    page.update()

def update_total(total_lbl: ft.Text, selected_items: list):
    total = sum(float(x.get("total", 0) or 0) for x in selected_items)
    total_lbl.value = f"الإجمالي: {total:.2f}"

def rebuild_selected_table(table: ft.DataTable, total_lbl: ft.Text, selected_items: list):
    table.rows.clear()
    for item in selected_items:
        rb = ft.IconButton(
            icon=ft.Icons.DELETE,
            icon_color=ft.Colors.RED,
            tooltip="حذف السطر",
            on_click=lambda e, g=item["guid"]: remove_line(g, table, total_lbl, selected_items)
        )
        table.rows.append(ft.DataRow(cells=[
            ft.DataCell(ft.Text(item["name"])),
            ft.DataCell(ft.Text(str(item.get("issued_qty", 0)))),
            ft.DataCell(ft.Text(str(item.get("prev_return_qty", 0)))),
            ft.DataCell(ft.Text(str(item.get("qty", 0)))),
            ft.DataCell(ft.Text(f"{float(item['price']):.2f}")),
            ft.DataCell(ft.Text(f"{float(item['total']):.2f}")),
            ft.DataCell(rb),
        ]))
    update_total(total_lbl, selected_items)

def remove_line(guid: str, table: ft.DataTable, total_lbl: ft.Text, selected_items: list):
    selected_items[:] = [item for item in selected_items if item["guid"] != guid]
    rebuild_selected_table(table, total_lbl, selected_items)

def card(title: str, *controls):
    return ft.Card(
        elevation=2,
        content=ft.Container(
            padding=16,
            bgcolor=ft.Colors.WHITE,
            content=ft.Column(
                spacing=12,
                controls=[ft.Text(title, size=16, weight=ft.FontWeight.BOLD),
                          ft.Divider(height=1), *controls]
            )
        )
    )
