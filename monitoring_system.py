# monitoring_system.py
import logging
import traceback
import os
from datetime import datetime
from functools import wraps

class CodeMonitor:
    def __init__(self):
        self.errors_log = []
        self.performance_data = []
        self.start_time = datetime.now()
    
    def monitor_function(self, func):
        """ديكورات لمراقبة أي دالة"""
        @wraps(func)
        def wrapper(*args, **kwargs):
            func_name = func.__name__
            start_time = datetime.now()
            
            try:
                result = func(*args, **kwargs)
                execution_time = (datetime.now() - start_time).total_seconds()
                
                self.performance_data.append({
                    'function': func_name,
                    'execution_time': execution_time,
                    'timestamp': start_time,
                    'status': 'success'
                })
                
                return result
                
            except Exception as e:
                execution_time = (datetime.now() - start_time).total_seconds()
                
                error_info = {
                    'function': func_name,
                    'error_type': type(e).__name__,
                    'error_message': str(e),
                    'timestamp': start_time,
                    'execution_time': execution_time,
                    'traceback': traceback.format_exc()
                }
                
                self.errors_log.append(error_info)
                logging.error(f"❌ فشل في {func_name}: {e}")
                raise
        
        return wrapper
    
    def generate_error_report(self):
        """توليد تقرير الأخطاء"""
        if not self.errors_log:
            return "✅ لا توجد أخطاء مسجلة"
        
        report = ["📊 تقرير أخطاء الكود", "="*50]
        
        for error in self.errors_log[-10:]:
            report.extend([
                f"🕒 الوقت: {error['timestamp'].strftime('%Y-%m-%d %H:%M:%S')}",
                f"📁 الدالة: {error['function']}",
                f"🚨 الخطأ: {error['error_type']} - {error['error_message']}",
                f"⏱️  المدة: {error['execution_time']:.2f} ثانية",
                "-" * 30
            ])
        
        return "\n".join(report)
    
    def generate_performance_report(self):
        """توليد تقرير الأداء"""
        if not self.performance_data:
            return "📈 لا توجد بيانات أداء"
        
        slow_functions = [f for f in self.performance_data if f['execution_time'] > 1.0]
        
        report = ["📊 تقرير أداء الكود", "="*50]
        report.append(f"🕒 وقت التشغيل: {(datetime.now() - self.start_time).total_seconds():.0f} ثانية")
        report.append(f"📊 عدد الدوال البطيئة: {len(slow_functions)}")
        
        if slow_functions:
            report.append("🐌 الدوال البطيئة:")
            for func in slow_functions[-5:]:
                report.append(f"  - {func['function']}: {func['execution_time']:.2f} ثانية")
        
        return "\n".join(report)
    
    def get_system_health(self):
        """الحالة الصحية للنظام"""
        total_errors = len(self.errors_log)
        total_functions = len(self.performance_data)
        success_rate = (total_functions - total_errors) / total_functions * 100 if total_functions > 0 else 100
        
        health_status = "🟢 ممتاز" if success_rate > 95 else "🟡 جيد" if success_rate > 80 else "🔴 يحتاج اهتمام"
        
        return {
            'status': health_status,
            'success_rate': f"{success_rate:.1f}%",
            'total_errors': total_errors,
            'total_functions': total_functions,
            'uptime': f"{(datetime.now() - self.start_time).total_seconds():.0f} ثانية"
        }

# إنشاء نسخة عامة من المونيتور
code_monitor = CodeMonitor()

# ديكورات سريعة للاستخدام
monitor = code_monitor.monitor_function