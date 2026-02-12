# export_print_service.py
# -*- coding: utf-8 -*-
import logging
import io
import csv
import base64
from datetime import date
import flet as ft


class ExportPrintService:
    """
    خدمة موحّدة للتصدير والطباعة تعمل على الويب و Desktop.
    - export_csv(records, filename_hint)
    - print_preview(title, controls)
    - print_html_table(title, headers, rows)
    - set_current_view(ctrl) لتفعيل الـ fallback على DataTable عند عدم وجود hooks
    """
    def __init__(self, page: ft.Page):
        self.page = page
        self.current_view: ft.Control | None = None
        self._print_dialog: ft.AlertDialog | None = None

        # FilePicker لاختيار مسار الحفظ أو للتنزيل في الويب
        self._picker = ft.FilePicker(on_result=self._on_picker_result)
        try:
            # تأكد أن الـ picker موجود في الـ overlay
            if self._picker not in (self.page.overlay or []):
                self.page.overlay.append(self._picker)
            self.page.update()
        except Exception as ex:
            logging.warning("Failed to append FilePicker: %s", ex)

    # --------- أدوات عامة ----------
    def set_current_view(self, ctrl: ft.Control | None):
        self.current_view = ctrl
        logging.info("Current view set -> %s", type(ctrl).__name__ if ctrl else "None")

    def notify_ok(self, msg: str):
        try:
            self.page.snack_bar = ft.SnackBar(ft.Text(msg))
            self.page.snack_bar.open = True
            self.page.update()
        except Exception:
            logging.info("[OK] %s", msg)

    def notify_err(self, msg: str):
        try:
            self.page.snack_bar = ft.SnackBar(ft.Text(msg))
            self.page.snack_bar.open = True
            self.page.update()
        except Exception:
            logging.error("[ERR] %s", msg)

    def _on_picker_result(self, e: ft.FilePickerResultEvent):
        # للمعلومة فقط؛ في الويب التنزيل يتم تلقائياً
        pass

    # --------- تنزيل CSV ----------
    def export_csv(self, records: list[dict], filename_hint: str = "export"):
        try:
            if not records:
                self.notify_err("لا توجد بيانات للتصدير.")
                return

            # كتابة CSV بترميز UTF-8-SIG للمحتوى العربي
            output = io.StringIO()
            headers = list(records[0].keys())
            writer = csv.DictWriter(output, fieldnames=headers, quoting=csv.QUOTE_ALL)
            writer.writeheader()
            for r in records:
                writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in headers})
            csv_text = output.getvalue()
            output.close()
            data_bytes = csv_text.encode("utf-8-sig")
            file_name = f"{filename_hint}_{date.today()}.csv"

            # المحاولة 1: FilePicker.save_file(data=...)
            try:
                # بعض نسخ Flet لا تدعم data، لذلك نختبر نداء الدالة
                self._picker.save_file(file_name=file_name, data=data_bytes)
                self.notify_ok(f"تم تجهيز ملف: {file_name}")
                return
            except Exception as ex:
                logging.warning("FilePicker.save_file(data=...) failed, fallback to data-HTML: %s", ex)

            # المحاولة 2: صفحة HTML صغيرة (data URL) تنفّذ التنزيل تلقائياً
            self._download_via_data_html(file_name, data_bytes, "text/csv")
            self.notify_ok(f"تم تجهيز ملف: {file_name}")

        except Exception as ex:
            self.notify_err(f"فشل التصدير: {ex}")

    def _download_via_data_html(self, filename: str, content: bytes, mime: str):
        """
        Fallback آمن: نبني صفحة HTML (data:text/html;base64,...) وبداخلها سكربت
        يعيد بناء Blob ويضغط على <a download> تلقائياً.
        لا يعتمد على javascript: scheme مباشرة.
        """
        b64 = base64.b64encode(content).decode("ascii")
        html = f"""<!doctype html>
<html lang="ar" dir="rtl"><head>
<meta charset="utf-8" />
<title>تنزيل</title>
</head><body>
<script>
try {{
  var b64 = "{b64}";
  var str = atob(b64);
  var bytes = new Uint8Array(str.length);
  for (var i = 0; i < str.length; i++) {{
    bytes[i] = str.charCodeAt(i);
  }}
  var blob = new Blob([bytes], {{type: "{mime}"}});
  var url = URL.createObjectURL(blob);
  var a = document.createElement('a');
  a.href = url;
  a.download = "{filename}";
  document.body.appendChild(a);
  a.click();
  setTimeout(function() {{
    URL.revokeObjectURL(url);
    document.body.removeChild(a);
    window.close && window.close();
  }}, 400);
}} catch(e) {{
  document.body.innerHTML = "<pre style='direction:ltr;color:#b00'>" + e.toString() + "</pre>";
}}
</script>
</body></html>"""
        try:
            self.page.launch_url("data:text/html;base64," + base64.b64encode(html.encode("utf-8")).decode("ascii"))
        except Exception as ex:
            logging.error("launch_url(data-HTML) failed: %s", ex)

    # --------- معاينة وطباعة ----------
    def print_preview(self, title: str | None, controls: list[ft.Control] | None):
        """
        يعرض AlertDialog للمعاينة مع زر 'طباعة'.
        إن لم تُمرّر controls، سيُحاول طباعة الصفحة (Ctrl+P).
        """
        try:
            if not controls:
                # fallback: اطبع الصفحة كلها
                try:
                    self.page.launch_url("javascript:window.print()")
                except Exception:
                    self.notify_err("لا توجد معاينة للطباعة لهذه الشاشة.")
                return

            content_col = ft.Column(controls=controls, scroll=ft.ScrollMode.ADAPTIVE)
            self._print_dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text(title or "معاينة الطباعة"),
                content=ft.Container(width=700, height=500, content=content_col),
                actions=[
                    ft.TextButton("طباعة", on_click=lambda e: self._do_print_controls(controls)),
                    ft.TextButton("إغلاق", on_click=lambda e: self.page.close(self._print_dialog)),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            self.page.dialog = self._print_dialog
            self._print_dialog.open = True
            self.page.update()

        except Exception as ex:
            self.notify_err(f"فشل فتح المعاينة: {ex}")

    def _do_print_controls(self, controls: list[ft.Control]):
        """
        يحاول طباعة العناصر نفسها عبر page.print؛ وإن فشل، يستخدم window.print().
        """
        try:
            self.page.print(ft.Column(controls=controls))
            self.page.close(self._print_dialog)
            self.page.update()
        except Exception as ex:
            logging.warning("page.print failed -> fallback to window.print(): %s", ex)
            try:
                self.page.launch_url("javascript:window.print()")
            except Exception as ex2:
                self.notify_err(f"فشل الطباعة: {ex2}")

    # --------- طباعة HTML مبسّطة ----------
    def print_html_table(self, title: str, headers: list[str], rows: list[dict]):
        """
        يبني HTML بسيط (جدول) ويُفتَح في نافذة جديدة جاهزة للطباعة.
        """
        try:
            thead = "".join(f"<th style='border:1px solid #999;padding:6px;text-align:right'>{h}</th>" for h in headers)
            trs = []
            for r in rows:
                tds = "".join(f"<td style='border:1px solid #ccc;padding:6px;text-align:right'>{(r.get(h,'') or '')}</td>" for h in headers)
                trs.append(f"<tr>{tds}</tr>")
            tbody = "".join(trs)

            html = f"""<!doctype html>
<html lang="ar" dir="rtl"><head>
<meta charset="utf-8" />
<title>{title or "تقرير"}</title>
<style>
body {{ font-family: Tahoma, Arial, sans-serif; }}
h1 {{ text-align:center; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
</style>
</head><body>
<h1>{title or "تقرير"}</h1>
<table>
<thead><tr>{thead}</tr></thead>
<tbody>{tbody}</tbody>
</table>
<script>window.onload = function() {{ window.print(); }}</script>
</body></html>"""

            b64 = base64.b64encode(html.encode("utf-8")).decode("ascii")
            url = "data:text/html;base64," + b64
            self.page.launch_url(url)
            self.notify_ok("تم فتح معاينة الطباعة.")

        except Exception as ex:
            self.notify_err(f"فشل إنشاء معاينة HTML: {ex}")
