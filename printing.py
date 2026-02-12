# -*- coding: utf-8 -*-
import flet as ft
from datetime import datetime
from decimal import Decimal

class InvoicePrintDialog:
    def __init__(self, page, invoice_data):
        self.page = page
        self.data = invoice_data
        self.dialog = None
        
    def create_print_dialog(self):
        """إنشاء نافذة طباعة الفاتورة"""
        content = self._create_print_content()
        
        self.dialog = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.RECEIPT_LONG, color=ft.Colors.BLUE_700, size=24),
                ft.Text("طباعة الفاتورة", size=20, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
            ]),
            content=ft.Container(
                content=content,
                width=800,
                height=600,
                padding=20,
                bgcolor=ft.Colors.WHITE,
            ),
            actions=[
                ft.TextButton(
                    "إغلاق",
                    icon=ft.Icons.CLOSE,
                    style=ft.ButtonStyle(color=ft.Colors.RED_700),
                    on_click=lambda e: self._close_dialog()
                ),
                ft.FilledButton(
                    "طباعة",
                    icon=ft.Icons.PRINT,
                    style=ft.ButtonStyle(
                        bgcolor=ft.Colors.BLUE_600,
                        color=ft.Colors.WHITE
                    ),
                    on_click=lambda e: self._print_invoice()
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        return self.dialog
    
    def _create_print_content(self):
        """إنشاء محتوى الفاتورة للطباعة"""
        return ft.Column(
            scroll=ft.ScrollMode.ADAPTIVE,
            controls=[
                # رأس الفاتورة
                self._create_header(),
                ft.Divider(height=2, color=ft.Colors.BLUE_GREY_100),
                
                # معلومات المريض والجهة
                self._create_patient_section(),
                ft.Divider(height=1, color=ft.Colors.GREY_300),
                
                # جدول العناصر
                self._create_items_table(),
                
                # المجاميع والمدفوعات
                self._create_totals_section(),
                
                # التوقيعات
                self._create_signatures(),
            ]
        )
    
    def _create_header(self):
        """رأس الفاتورة"""
        return ft.Container(
            padding=10,
            content=ft.Row([
                # الشعار
                ft.Container(
                    width=80,
                    height=80,
                    border_radius=8,
                    bgcolor=ft.Colors.BLUE_50,
                    content=ft.Column([
                        ft.Icon(ft.Icons.LOCAL_HOSPITAL, color=ft.Colors.BLUE_700, size=40),
                        ft.Text("عيادات", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_800),
                    ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
                ),
                
                # معلومات العيادة
                ft.Column([
                    ft.Text("عيادات خارجية", size=24, weight=ft.FontWeight.BOLD, 
                           color=ft.Colors.BLUE_900),
                    ft.Text("مستشفى الأمل التخصصي", size=14, color=ft.Colors.BLUE_700),
                    ft.Text("الشهامة - شارع الملك فهد - الرياض", size=12, color=ft.Colors.GREY_600),
                ], expand=True, alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                
                # معلومات الفاتورة
                ft.Container(
                    padding=10,
                    border_radius=8,
                    bgcolor=ft.Colors.BLUE_50,
                    content=ft.Column([
                        ft.Text(f"الفاتورة: #{self.data.get('invoice_number', '0001')}", 
                               size=16, weight=ft.FontWeight.BOLD),
                        ft.Text(f"التاريخ: {self.data.get('date', datetime.now().strftime('%Y-%m-%d'))}", 
                               size=12),
                        ft.Text(f"الوقت: {datetime.now().strftime('%H:%M')}", size=12),
                    ], spacing=2)
                ),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        )
    
    def _create_patient_section(self):
        """معلومات المريض والجهة"""
        return ft.Container(
            padding=10,
            content=ft.Row([
                # معلومات المريض
                ft.Container(
                    expand=1,
                    padding=10,
                    border_radius=8,
                    bgcolor=ft.Colors.GREY_50,
                    content=ft.Column([
                        ft.Text("معلومات المريض", size=14, weight=ft.FontWeight.BOLD, 
                               color=ft.Colors.BLUE_800),
                        ft.Row([ft.Text("الاسم:", width=80), 
                               ft.Text(self.data.get('patient_name', 'غير محدد'), expand=True)]),
                        ft.Row([ft.Text("الهاتف:", width=80), 
                               ft.Text(self.data.get('patient_phone', 'غير محدد'))]),
                    ], spacing=5)
                ),
                
                ft.VerticalDivider(width=20),
                
                # معلومات الجهة
                ft.Container(
                    expand=1,
                    padding=10,
                    border_radius=8,
                    bgcolor=ft.Colors.GREEN_50,
                    content=ft.Column([
                        ft.Text("معلومات الجهة", size=14, weight=ft.FontWeight.BOLD, 
                               color=ft.Colors.GREEN_800),
                        ft.Row([ft.Text("الجهة:", width=80), 
                               ft.Text(self.data.get('project_name', 'غير محدد'), expand=True)]),
                        ft.Row([ft.Text("الطبيب:", width=80), 
                               ft.Text(self.data.get('doctor_name', 'غير محدد'))]),
                    ], spacing=5)
                ),
            ])
        )
    
    def _create_items_table(self):
        """جدول عناصر الفاتورة"""
        items = self.data.get('items', [])
        
        # رأس الجدول
        header_row = ft.DataRow(
            cells=[
                ft.DataCell(ft.Text("م", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("الصنف", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("الكمية", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("السعر", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("التحمل %", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("المريض", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("الجهة", size=12, weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("الإجمالي", size=12, weight=ft.FontWeight.BOLD)),
            ]
        )
        
        # صفوف البيانات
        data_rows = []
        for idx, item in enumerate(items, 1):
            data_rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(idx))),
                        ft.DataCell(ft.Text(item.get('name', ''))),
                        ft.DataCell(ft.Text(f"{item.get('qty', 0):.2f}")),
                        ft.DataCell(ft.Text(f"{item.get('price', 0):.2f}")),
                        ft.DataCell(ft.Text(f"{item.get('share_pct', 0):.1f}%")),
                        ft.DataCell(ft.Text(f"{item.get('patient_amt', 0):.2f}")),
                        ft.DataCell(ft.Text(f"{item.get('ins_amt', 0):.2f}")),
                        ft.DataCell(ft.Text(f"{item.get('total', 0):.2f}")),
                    ]
                )
            )
        
        return ft.Container(
            margin=ft.margin.only(top=10),
            content=ft.Column([
                ft.Text("تفاصيل الخدمات", size=16, weight=ft.FontWeight.BOLD, 
                       color=ft.Colors.BLUE_800),
                ft.Card(
                    content=ft.Container(
                        padding=10,
                        content=ft.DataTable(
                            columns=[
                                ft.DataColumn(ft.Text("")),
                                ft.DataColumn(ft.Text("")),
                                ft.DataColumn(ft.Text(""), numeric=True),
                                ft.DataColumn(ft.Text(""), numeric=True),
                                ft.DataColumn(ft.Text(""), numeric=True),
                                ft.DataColumn(ft.Text(""), numeric=True),
                                ft.DataColumn(ft.Text(""), numeric=True),
                                ft.DataColumn(ft.Text(""), numeric=True),
                            ],
                            rows=[header_row] + data_rows,
                            border=ft.border.all(1, ft.Colors.GREY_300),
                            border_radius=8,
                            vertical_lines=ft.border.BorderSide(1, ft.Colors.GREY_200),
                            horizontal_lines=ft.border.BorderSide(1, ft.Colors.GREY_200),
                        )
                    )
                )
            ])
        )
    
    def _create_totals_section(self):
        """قسم المجاميع والمدفوعات"""
        totals = self.data.get('totals', {})
        payments = self.data.get('payments', {})
        
        return ft.Container(
            margin=ft.margin.only(top=10),
            content=ft.Row([
                # المجاميع
                ft.Container(
                    expand=1,
                    content=ft.Card(
                        content=ft.Container(
                            padding=15,
                            content=ft.Column([
                                ft.Text("المجاميع", size=16, weight=ft.FontWeight.BOLD, 
                                       color=ft.Colors.BLUE_800),
                                ft.Divider(),
                                ft.Row([
                                    ft.Text("الإجمالي:", expand=True),
                                    ft.Text(f"{totals.get('gross', 0):.2f}", 
                                           weight=ft.FontWeight.BOLD),
                                ]),
                                ft.Row([
                                    ft.Text("نصيب المريض:", expand=True),
                                    ft.Text(f"{totals.get('patient', 0):.2f}", 
                                           color=ft.Colors.BLUE_700, weight=ft.FontWeight.BOLD),
                                ]),
                                ft.Row([
                                    ft.Text("نصيب الجهة:", expand=True),
                                    ft.Text(f"{totals.get('ins', 0):.2f}", 
                                           color=ft.Colors.GREEN_700, weight=ft.FontWeight.BOLD),
                                ]),
                            ], spacing=8)
                        )
                    )
                ),
                
                # المدفوعات
                ft.Container(
                    expand=1,
                    content=ft.Card(
                        content=ft.Container(
                            padding=15,
                            content=ft.Column([
                                ft.Text("التحصيل", size=16, weight=ft.FontWeight.BOLD, 
                                       color=ft.Colors.GREEN_800),
                                ft.Divider(),
                                *[
                                    ft.Row([
                                        ft.Text(f"{method}:", expand=True),
                                        ft.Text(f"{amount:.2f}"),
                                    ]) for method, amount in payments.items() if amount > 0
                                ],
                                ft.Divider(),
                                ft.Row([
                                    ft.Text("المجموع المدفوع:", expand=True,
                                           weight=ft.FontWeight.BOLD),
                                    ft.Text(f"{sum(payments.values()):.2f}", 
                                           weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_700),
                                ]),
                            ], spacing=5)
                        )
                    )
                ),
            ])
        )
    
    def _create_signatures(self):
        """التوقيعات"""
        return ft.Container(
            margin=ft.margin.only(top=20),
            content=ft.Row([
                ft.Column([
                    ft.Text("_" * 20),
                    ft.Text("توقيع المحصل", size=12, color=ft.Colors.GREY_600),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=1),
                ft.Column([
                    ft.Text("_" * 20),
                    ft.Text("توقيع المريض", size=12, color=ft.Colors.GREY_600),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=1),
                ft.Column([
                    ft.Text("_" * 20),
                    ft.Text("ختم العيادة", size=12, color=ft.Colors.GREY_600),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=1),
            ], alignment=ft.MainAxisAlignment.SPACE_AROUND)
        )
    
    def _close_dialog(self):
        """إغلاق نافذة الطباعة"""
        if self.dialog:
            self.dialog.open = False
            self.page.update()
    
    def _print_invoice(self):
        """محاكاة عملية الطباعة"""
        self.page.show_snack_bar(
            ft.SnackBar(
                content=ft.Row([
                    ft.Icon(ft.Icons.CHECK_CIRCLE, color=ft.Colors.GREEN_500),
                    ft.Text("جاري إرسال الفاتورة إلى الطابعة...", color=ft.Colors.WHITE),
                ]),
                bgcolor=ft.Colors.GREEN_600,
                duration=2000
            )
        )
        # في التطبيق الحقيقي، هنا سيتم إرسال البيانات إلى الطابعة
        self._close_dialog()

def open_print_dialog(page, invoice_data):
    """فتح نافذة طباعة الفاتورة"""
    print_dialog = InvoicePrintDialog(page, invoice_data)
    dialog = print_dialog.create_print_dialog()
    page.dialog = dialog
    dialog.open = True
    page.update()
