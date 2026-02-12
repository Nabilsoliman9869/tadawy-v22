# -*- coding: utf-8 -*-
import flet as ft
from monitoring_system import code_monitor
import logging
from datetime import datetime

def make_code_reports_tab(page: ft.Page, session: dict) -> ft.Control:
    """واجهة تقارير مشاكل الكود"""
    
    health_status = ft.Text("", size=18, weight=ft.FontWeight.BOLD)
    error_report = ft.Text("", selectable=True)
    performance_report = ft.Text("", selectable=True)
    system_info = ft.Column()
    
    def update_reports():
        """تحديث كل التقارير"""
        try:
            # الحالة الصحية
            health = code_monitor.get_system_health()
            health_status.value = f"حالة النظام: {health['status']} - معدل النجاح: {health['success_rate']}"
            health_status.color = (
                ft.Colors.GREEN if "ممتاز" in health['status'] 
                else ft.Colors.ORANGE if "جيد" in health['status'] 
                else ft.Colors.RED
            )
            
            # تقرير الأخطاء
            error_report.value = code_monitor.generate_error_report()
            
            # تقرير الأداء
            performance_report.value = code_monitor.generate_performance_report()
            
            # معلومات النظام
            system_info.controls = [
                ft.Text("معلومات النظام:", weight=ft.FontWeight.BOLD),
                ft.Text(f"• وقت التشغيل: {health['uptime']}"),
                ft.Text(f"• عدد الأخطاء: {health['total_errors']}"),
                ft.Text(f"• عدد الدوال المنفذة: {health['total_functions']}"),
                ft.Text(f"• معدل النجاح: {health['success_rate']}"),
            ]
            
            page.update()
            
        except Exception as e:
            logging.error(f"خطأ في تحديث التقارير: {e}")
    
    def refresh_reports(e):
        """تحديث التقارير"""
        update_reports()
    
    def clear_logs(e):
        """مسح اللوجات"""
        try:
            code_monitor.errors_log.clear()
            code_monitor.performance_data.clear()
            update_reports()
        except Exception as e:
            logging.error(f"خطأ في مسح اللوجات: {e}")
    
    def export_reports(e):
        """تصدير التقارير"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"code_report_{timestamp}.txt"
            
            report_content = f"""
تقرير مشاكل الكود - {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
{"="*50}

{error_report.value}

{performance_report.value}
"""
            
            with open(filename, 'w', encoding='utf-8') as f:
                f.write(report_content)
            
            logging.info(f"✅ تم تصدير التقرير إلى: {filename}")
            
        except Exception as e:
            logging.error(f"خطأ في تصدير التقرير: {e}")
    
    # تحديث التقارير أول مرة
    update_reports()
    
    return ft.Container(
        padding=20,
        content=ft.Column(
            scroll=ft.ScrollMode.ADAPTIVE,
            controls=[
                ft.Text("تقارير مشاكل الكود", size=22, weight=ft.FontWeight.BOLD),
                
                # شريط التحكم
                ft.Card(
                    content=ft.Container(
                        padding=15,
                        content=ft.Row([
                            ft.FilledButton("🔄 تحديث", on_click=refresh_reports),
                            ft.OutlinedButton("🧹 مسح اللوجات", on_click=clear_logs),
                            ft.OutlinedButton("📤 تصدير التقرير", on_click=export_reports),
                        ], spacing=10)
                    )
                ),
                
                # الحالة الصحية
                ft.Card(
                    content=ft.Container(
                        padding=15,
                        content=ft.Column([
                            ft.Text("الحالة الصحية للنظام", size=16, weight=ft.FontWeight.BOLD),
                            health_status,
                            system_info
                        ])
                    )
                ),
                
                # تقرير الأخطاء
                ft.Card(
                    content=ft.Container(
                        padding=15,
                        content=ft.Column([
                            ft.Text("📊 تقرير الأخطاء", size=16, weight=ft.FontWeight.BOLD),
                            ft.Container(
                                content=error_report,
                                border=ft.border.all(1, ft.Colors.GREY_300),
                                padding=10,
                                border_radius=8,
                                height=200
                            )
                        ])
                    )
                ),
                
                # تقرير الأداء
                ft.Card(
                    content=ft.Container(
                        padding=15,
                        content=ft.Column([
                            ft.Text("📈 تقرير الأداء", size=16, weight=ft.FontWeight.BOLD),
                            ft.Container(
                                content=performance_report,
                                border=ft.border.all(1, ft.Colors.GREY_300),
                                padding=10,
                                border_radius=8,
                                height=150
                            )
                        ])
                    )
                )
            ],
            spacing=20
        )
    )