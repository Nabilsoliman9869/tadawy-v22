# -*- coding: utf-8 -*-
import flet as ft
import logging
from datetime import datetime, timedelta
from typing import Optional

def make_reports_tab(page: ft.Page, session: dict) -> ft.Control:
    """واجهة التقارير والإحصائيات"""
    
    # المتغيرات
    report_type = ft.Dropdown(
        label="نوع التقرير",
        width=300,
        options=[
            ft.dropdown.Option("daily", "تقرير يومي"),
            ft.dropdown.Option("monthly", "تقرير شهري"),
            ft.dropdown.Option("patients", "تقرير المرضى"),
            ft.dropdown.Option("financial", "تقرير مالي"),
            ft.dropdown.Option("inventory", "تقرير المخزون"),
        ],
        value="daily"
    )
    
    start_date = ft.TextField(
        label="من تاريخ",
        width=200,
        value=datetime.now().strftime("%Y-%m-%d"),
        read_only=True
    )
    
    end_date = ft.TextField(
        label="إلى تاريخ",
        width=200,
        value=datetime.now().strftime("%Y-%m-%d"),
        read_only=True
    )
    
    date_picker = ft.DatePicker(
        first_date=datetime(2020, 1, 1),
        last_date=datetime(2030, 12, 31),
    )
    
    page.overlay.append(date_picker)
    
    report_output = ft.Column(
        scroll=ft.ScrollMode.ADAPTIVE,
        expand=True
    )
    
    status_text = ft.Text("", color=ft.Colors.BLUE_700)
    
    def generate_report(e):
        """توليد التقرير"""
        try:
            report_output.controls.clear()
            status_text.value = "⏳ جاري توليد التقرير..."
            page.update()
            
            rtype = report_type.value
            start = start_date.value
            end = end_date.value
            
            if not rtype:
                status_text.value = "❌ اختر نوع التقرير"
                page.update()
                return
            
            # محاكاة بيانات التقرير
            if rtype == "daily":
                report_data = generate_daily_report(start, end)
            elif rtype == "monthly":
                report_data = generate_monthly_report(start, end)
            elif rtype == "patients":
                report_data = generate_patients_report(start, end)
            elif rtype == "financial":
                report_data = generate_financial_report(start, end)
            elif rtype == "inventory":
                report_data = generate_inventory_report()
            else:
                report_data = []
            
            # عرض التقرير
            display_report(report_data, rtype)
            
            status_text.value = f"✅ تم توليد التقرير بنجاح - {len(report_data)} سجل"
            
        except Exception as ex:
            logging.error(f"خطأ في توليد التقرير: {ex}")
            status_text.value = f"❌ خطأ في توليد التقرير: {ex}"
        finally:
            page.update()
    
    def generate_daily_report(start, end):
        """تقرير يومي"""
        return [
            {"time": "08:00-10:00", "patients": 15, "income": 7500, "services": 45},
            {"time": "10:00-12:00", "patients": 22, "income": 11000, "services": 68},
            {"time": "12:00-14:00", "patients": 18, "income": 9000, "services": 54},
            {"time": "14:00-16:00", "patients": 12, "income": 6000, "services": 36},
            {"time": "16:00-18:00", "patients": 8, "income": 4000, "services": 24},
        ]
    
    def generate_monthly_report(start, end):
        """تقرير شهري"""
        return [
            {"date": "2024-10-01", "patients": 120, "income": 60000, "avg_income": 500},
            {"date": "2024-10-02", "patients": 135, "income": 67500, "avg_income": 500},
            {"date": "2024-10-03", "patients": 110, "income": 55000, "avg_income": 500},
            {"date": "2024-10-04", "patients": 125, "income": 62500, "avg_income": 500},
            {"date": "2024-10-05", "patients": 140, "income": 70000, "avg_income": 500},
        ]
    
    def generate_patients_report(start, end):
        """تقرير المرضى"""
        return [
            {"id": "P001", "name": "أحمد محمد", "age": 35, "gender": "ذكر", "visit_date": "2024-10-01", "department": "باطنة"},
            {"id": "P002", "name": "فاطمة علي", "age": 28, "gender": "أنثى", "visit_date": "2024-10-01", "department": "نساء"},
            {"id": "P003", "name": "محمد إبراهيم", "age": 45, "gender": "ذكر", "visit_date": "2024-10-02", "department": "عظام"},
            {"id": "P004", "name": "سارة عبدالله", "age": 32, "gender": "أنثى", "visit_date": "2024-10-02", "department": "أطفال"},
            {"id": "P005", "name": "خالد حسن", "age": 50, "gender": "ذكر", "visit_date": "2024-10-03", "department": "باطنة"},
        ]
    
    def generate_financial_report(start, end):
        """تقرير مالي"""
        return [
            {"type": "كشوفات", "amount": 150000, "count": 300, "percentage": 60},
            {"type": "تحاليل", "amount": 50000, "count": 250, "percentage": 20},
            {"type": "أشعة", "amount": 30000, "count": 150, "percentage": 12},
            {"type": "صيدلية", "amount": 20000, "count": 100, "percentage": 8},
        ]
    
    def generate_inventory_report():
        """تقرير المخزون"""
        return [
            {"item": "باراسيتامول", "current_stock": 150, "min_stock": 50, "status": "جيد"},
            {"item": "أموكسيسيلين", "current_stock": 80, "min_stock": 30, "status": "جيد"},
            {"item": "إبر طبية", "current_stock": 25, "min_stock": 100, "status": "منخفض"},
            {"item": "قفازات", "current_stock": 40, "min_stock": 200, "status": "منخفض"},
            {"item": "شرائط تحليل", "current_stock": 15, "min_stock": 50, "status": "منخفض"},
        ]
    
    def display_report(data, report_type):
        """عرض التقرير في الواجهة"""
        report_output.controls.clear()
        
        if not data:
            report_output.controls.append(
                ft.Text("لا توجد بيانات للتقرير المطلوب", color=ft.Colors.ORANGE_700)
            )
            return
        
        # عنوان التقرير
        report_titles = {
            "daily": "التقرير اليومي",
            "monthly": "التقرير الشهري", 
            "patients": "تقرير المرضى",
            "financial": "التقرير المالي",
            "inventory": "تقرير المخزون"
        }
        
        report_output.controls.append(
            ft.Text(report_titles.get(report_type, "تقرير"), 
                   size=18, weight=ft.FontWeight.BOLD)
        )
        
        # جدول البيانات
        if report_type == "daily":
            display_daily_table(data)
        elif report_type == "monthly":
            display_monthly_table(data)
        elif report_type == "patients":
            display_patients_table(data)
        elif report_type == "financial":
            display_financial_table(data)
        elif report_type == "inventory":
            display_inventory_table(data)
    
    def display_daily_table(data):
        """عرض الجدول اليومي"""
        headers = ["الفترة", "عدد المرضى", "الإيرادات", "عدد الخدمات"]
        rows = []
        
        for row in data:
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(row["time"])),
                    ft.DataCell(ft.Text(str(row["patients"]))),
                    ft.DataCell(ft.Text(f"{row['income']:,}")),
                    ft.DataCell(ft.Text(str(row["services"]))),
                ])
            )
        
        report_output.controls.append(
            ft.DataTable(
                columns=[ft.DataColumn(ft.Text(h)) for h in headers],
                rows=rows,
            )
        )
    
    def display_monthly_table(data):
        """عرض الجدول الشهري"""
        headers = ["التاريخ", "عدد المرضى", "إجمالي الإيرادات", "متوسط الكشف"]
        rows = []
        
        for row in data:
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(row["date"])),
                    ft.DataCell(ft.Text(str(row["patients"]))),
                    ft.DataCell(ft.Text(f"{row['income']:,}")),
                    ft.DataCell(ft.Text(f"{row['avg_income']:,}")),
                ])
            )
        
        report_output.controls.append(
            ft.DataTable(
                columns=[ft.DataColumn(ft.Text(h)) for h in headers],
                rows=rows,
            )
        )
    
    def display_patients_table(data):
        """عرض جدول المرضى"""
        headers = ["الكود", "اسم المريض", "العمر", "النوع", "تاريخ الزيارة", "القسم"]
        rows = []
        
        for row in data:
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(row["id"])),
                    ft.DataCell(ft.Text(row["name"])),
                    ft.DataCell(ft.Text(str(row["age"]))),
                    ft.DataCell(ft.Text(row["gender"])),
                    ft.DataCell(ft.Text(row["visit_date"])),
                    ft.DataCell(ft.Text(row["department"])),
                ])
            )
        
        report_output.controls.append(
            ft.DataTable(
                columns=[ft.DataColumn(ft.Text(h)) for h in headers],
                rows=rows,
            )
        )
    
    def display_financial_table(data):
        """عرض الجدول المالي"""
        headers = ["نوع الخدمة", "المبلغ", "العدد", "النسبة"]
        rows = []
        
        total = sum(row["amount"] for row in data)
        
        for row in data:
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(row["type"])),
                    ft.DataCell(ft.Text(f"{row['amount']:,}")),
                    ft.DataCell(ft.Text(str(row["count"]))),
                    ft.DataCell(ft.Text(f"{row['percentage']}%")),
                ])
            )
        
        # إجمالي
        rows.append(
            ft.DataRow(cells=[
                ft.DataCell(ft.Text("الإجمالي", weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text(f"{total:,}", weight=ft.FontWeight.BOLD)),
                ft.DataCell(ft.Text("")),
                ft.DataCell(ft.Text("100%", weight=ft.FontWeight.BOLD)),
            ])
        )
        
        report_output.controls.append(
            ft.DataTable(
                columns=[ft.DataColumn(ft.Text(h)) for h in headers],
                rows=rows,
            )
        )
    
    def display_inventory_table(data):
        """عرض جدول المخزون"""
        headers = ["اسم الصنف", "المخزون الحالي", "الحد الأدنى", "الحالة"]
        rows = []
        
        for row in data:
            status_color = ft.Colors.GREEN if row["status"] == "جيد" else ft.Colors.RED
            
            rows.append(
                ft.DataRow(cells=[
                    ft.DataCell(ft.Text(row["item"])),
                    ft.DataCell(ft.Text(str(row["current_stock"]))),
                    ft.DataCell(ft.Text(str(row["min_stock"]))),
                    ft.DataCell(ft.Text(row["status"], color=status_color)),
                ])
            )
        
        report_output.controls.append(
            ft.DataTable(
                columns=[ft.DataColumn(ft.Text(h)) for h in headers],
                rows=rows,
            )
        )
    
    def export_to_excel(e):
        """تصدير إلى Excel"""
        status_text.value = "⏳ جاري التصدير إلى Excel..."
        page.update()
        
        # محاكاة التصدير
        import time
        time.sleep(2)
        
        status_text.value = "✅ تم التصدير بنجاح إلى reports.xlsx"
        page.update()
    
    def print_report(e):
        """طباعة التقرير"""
        status_text.value = "🖨️ جاري التحضير للطباعة..."
        page.update()
        
        # محاكاة الطباعة
        import time
        time.sleep(1)
        
        status_text.value = "✅ تم إرسال التقرير للطابعة"
        page.update()
    
    # واجهة المستخدم
    return ft.Container(
        padding=20,
        content=ft.Column(
            controls=[
                ft.Text("التقارير والإحصائيات", size=20, weight=ft.FontWeight.BOLD),
                
                ft.Card(
                    content=ft.Container(
                        padding=15,
                        content=ft.Column([
                            ft.Text("معلمات التقرير", size=16, weight=ft.FontWeight.BOLD),
                            ft.Row([
                                report_type,
                                start_date,
                                end_date,
                            ], spacing=20),
                            ft.Row([
                                ft.FilledButton(
                                    "توليد التقرير",
                                    icon=ft.Icons.ANALYTICS,
                                    on_click=generate_report
                                ),
                                ft.OutlinedButton(
                                    "تصدير Excel",
                                    icon=ft.Icons.DOWNLOAD,
                                    on_click=export_to_excel
                                ),
                                ft.OutlinedButton(
                                    "طباعة",
                                    icon=ft.Icons.PRINT,
                                    on_click=print_report
                                ),
                            ], spacing=10)
                        ])
                    )
                ),
                
                ft.Container(
                    content=report_output,
                    border=ft.border.all(1, ft.Colors.GREY_300),
                    border_radius=8,
                    padding=15,
                    expand=True
                ),
                
                status_text
            ],
            spacing=20,
            expand=True
        )
    )