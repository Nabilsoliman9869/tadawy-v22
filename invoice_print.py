# -*- coding: utf-8 -*-
# Standalone HTML invoice printing (RTL, A5 | margins via inv["style"]["margin_mm"])
import os, uuid, base64, mimetypes, tempfile, webbrowser
from datetime import datetime

def _data_uri(path):
    if not path or not os.path.exists(path):
        return None
    mime = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        return f"data:{mime};base64,{base64.b64encode(f.read()).decode('ascii')}"

def _fmt(n):
    try:
        return f"{float(n):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    except:
        return "0.00"

def print_invoice(page, inv: dict):
    """
    توقعات البيانات في inv:
      - hospital: { name, address, phone, logo_path, slogan }
      - invoice:  { number, date, cashier, branch }
      - patient:  { name, file_no, insurance, policy_no, doctor }
      - items:    [{ name, unit, qty, price, total }, ...]
      - totals:   { subtotal, discount, tax, grand_total,
                    share_patient, share_ins, paid_cash, paid_card, remaining }
      - style:    { page_size: "A5"|"A4"|..., margin_mm: [mt, mr, mb, ml] }
      - notes:    str
    """
    H = inv.get("hospital", {}) or {}
    I = inv.get("invoice", {}) or {}
    P = inv.get("patient", {}) or {}
    T = inv.get("totals", {}) or {}
    S = inv.get("style", {}) or {}

    logo = _data_uri(H.get("logo_path"))
    size = S.get("page_size", "A5")
    m = S.get("margin_mm") or [8, 10, 10, 10]
    mt, mr, mb, ml = m

    rows = inv.get("items", []) or []
    body_rows = "".join(
        f"<tr><td>{i+1}</td><td>{r.get('name','')}</td><td>{r.get('unit','-')}</td>"
        f"<td>{_fmt(r.get('qty',0))}</td><td>{_fmt(r.get('price',0))}</td>"
        f"<td>{_fmt(r.get('total',0))}</td></tr>"
        for i, r in enumerate(rows)
    )

    html = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<title>فاتورة {I.get('number','')}</title>
<style>
  @page {{
    size: {size};
    margin: {mt}mm {mr}mm {mb}mm {ml}mm;
  }}
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  body {{
    font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
    color:#143a52; background:#fff; line-height:1.4;
  }}
  .invoice-container {{ max-width:100%; margin:0 auto; padding:15px; background:#fff; }}
  .header {{ display:flex; align-items:center; gap:15px; margin-bottom:20px; padding-bottom:15px; border-bottom:2px solid #e8f3ff; }}
  .logo {{ width:70px; height:70px; object-fit:contain; border-radius:8px; border:1px solid #e5e7eb; }}
  .hospital-info {{ flex-grow:1; }}
  .hospital-name {{ font-weight:700; font-size:20px; color:#0a58a5; margin-bottom:5px; }}
  .hospital-details {{ font-size:11px; color:#6b7280; line-height:1.3; }}
  .badge {{ background:#f0f9ff; color:#0ea5e9; border:1px solid #bae6fd; padding:4px 12px; border-radius:15px; font-size:12px; font-weight:700; }}
  .info-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:10px; margin-bottom:20px; font-size:11px; }}
  .info-item {{ display:flex; justify-content:space-between; padding:4px 0; border-bottom:1px dotted #e5e7eb; }}
  .info-label {{ color:#64748b; font-weight:500; }}
  .info-value {{ color:#143a52; font-weight:600; }}
  .section-title {{ font-weight:700; font-size:14px; color:#1e40af; margin:15px 0 8px 0; padding-bottom:5px; border-bottom:2px solid #e8f3ff; }}
  table {{ width:100%; border-collapse:collapse; }}
  .items-table {{ font-size:11px; margin-bottom:20px; border:1px solid #e5e7eb; }}
  .items-table th {{
    background:#e8f3ff; color:#1e40af; font-weight:700; padding:8px 6px; border:1px solid #cfe3ff; text-align:center;
  }}
  .items-table td {{ padding:6px 5px; border:1px solid #e5e7eb; text-align:center; }}
  .totals-section {{ margin-top:20px; padding:15px; background:#f8fafc; border-radius:8px; border:1px solid #e5e7eb; }}
  .total-line {{ display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px dotted #cbd5e1; }}
  .total-line:last-child {{ border-bottom:none; }}
  .total-label {{ color:#334155; font-weight:500; font-size:11px; }}
  .total-value {{ font-weight:700; color:#111827; font-size:11px; }}
  .footer {{ margin-top:20px; text-align:center; font-size:10px; color:#475569; border-top:1px dashed #cbd5e1; padding-top:10px; }}
  .notes {{ margin-top:15px; text-align:center; font-size:10px; color:#6b7280; font-style:italic; }}
  .no-print-controls {{ position:fixed; top:10px; left:10px; z-index:10000; background:rgba(255,255,255,.95); padding:10px; border-radius:8px; border:2px solid #0ea5e9; box-shadow:0 4px 12px rgba(0,0,0,.15); }}
  .print-btn {{ display:block; width:100%; padding:8px 12px; margin:5px 0; background:#0ea5e9; color:#fff; border:none; border-radius:5px; cursor:pointer; font-size:12px; font-weight:700; text-align:center; }}
  .print-btn:hover {{ background:#0284c7; }}
  .close-btn {{ background:#6b7280; }} .close-btn:hover {{ background:#4b5563; }}
  .print-hint {{ background:#fef3c7; color:#92400e; padding:8px; border-radius:5px; margin:5px 0; font-size:10px; text-align:center; border:1px solid #f59e0b; }}
  @media print {{
    .no-print {{ display:none!important; }}
    .no-print-controls {{ display:none!important; }}
    body, .invoice-container {{ margin:0; padding:0; background:#fff; }}
  }}
</style>
</head>
<body>
  <!-- عناصر تحكم للي يطبع من المتصفح -->
  <div class="no-print no-print-controls">
    <div class="print-hint">🖨️ نافذة الطباعة</div>
    <button class="print-btn" onclick="window.print()">🖨️ طباعة</button>
    <button class="print-btn close-btn" onclick="window.close()">❌ إغلاق</button>
    <div class="print-hint">اختصار: Ctrl+P</div>
  </div>

  <div class="invoice-container">
    <div class="header">
      {f'<img class="logo" src="{logo}" />' if logo else '<div class="logo"></div>'}
      <div class="hospital-info">
        <div class="hospital-name">{H.get('name','مستشفى التداوي')}</div>
        <div class="hospital-details">📞 هاتف: {H.get('phone','01010366468 - 01124122452')}</div>
        <div class="hospital-details">📍 {H.get('address','القاهرة-شارع الكابلات أمام باب حي المطريه')}</div>
      </div>
      <div class="badge">{'مسودة' if str(I.get('number','')).upper()=='DRAFT' else 'فاتورة'}</div>
    </div>

    <div class="info-grid">
      <div class="info-item"><span class="info-label">رقم الفاتورة:</span><span class="info-value">{I.get('number','DRAFT')}</span></div>
      <div class="info-item"><span class="info-label">التاريخ والوقت:</span><span class="info-value">{I.get('date',datetime.now().strftime('%Y-%m-%d %H:%M'))}</span></div>
      <div class="info-item"><span class="info-label">المحاسب:</span><span class="info-value">{I.get('cashier','غير محدد')}</span></div>
      <div class="info-item"><span class="info-label">الفرع:</span><span class="info-value">{I.get('branch','الفرع الرئيسي')}</span></div>
    </div>

    <div class="info-grid">
      <div class="info-item"><span class="info-label">المريض:</span><span class="info-value">{P.get('name','غير محدد')}</span></div>
      <div class="info-item"><span class="info-label">الجهة:</span><span class="info-value">{P.get('insurance','غير محدد')}</span></div>
      <div class="info-item"><span class="info-label">الطبيب:</span><span class="info-value">{P.get('doctor','غير محدد')}</span></div>
      <div class="info-item"><span class="info-label">رقم الملف:</span><span class="info-value">{P.get('file_no','---')}</span></div>
    </div>

    <div class="section-title">تفاصيل العناصر</div>
    <table class="items-table">
      <thead>
        <tr>
          <th style="width:30px">#</th>
          <th>اسم البند</th>
          <th style="width:50px">الوحدة</th>
          <th style="width:50px">الكمية</th>
          <th style="width:70px">السعر</th>
          <th style="width:80px">الإجمالي</th>
        </tr>
      </thead>
      <tbody>
        {body_rows}
      </tbody>
    </table>

    <div class="totals-section">
      <div class="total-line"><span class="total-label">الإجمالي:</span><span class="total-value">{_fmt(T.get('subtotal',0))}</span></div>
      <div class="total-line"><span class="total-label">الخصم:</span><span class="total-value">{_fmt(T.get('discount',0))}</span></div>
      <div class="total-line"><span class="total-label">الضريبة:</span><span class="total-value">{_fmt(T.get('tax',0))}</span></div>
      <div class="total-line" style="border-bottom:2px solid #cfe3ff; padding-bottom:8px;">
        <span class="total-label">الصافي:</span>
        <span class="total-value" style="color:#1e40af; font-size:12px;">{_fmt(T.get('grand_total',0))}</span>
      </div>
      <div class="total-line"><span class="total-label">نصيب المريض:</span><span class="total-value" style="color:#059669;">{_fmt(T.get('share_patient',0))}</span></div>
      <div class="total-line"><span class="total-label">نصيب الجهة:</span><span class="total-value" style="color:#dc2626;">{_fmt(T.get('share_ins',0))}</span></div>
      <div class="total-line"><span class="total-label">المدفوع نقداً:</span><span class="total-value">{_fmt(T.get('paid_cash',0))}</span></div>
      <div class="total-line"><span class="total-label">المدفوع بطاقة/تحويل:</span><span class="total-value">{_fmt(T.get('paid_card',0))}</span></div>
      <div class="total-line" style="border-top:2px solid #1e40af; padding-top:8px;">
        <span class="total-label">المتبقي:</span>
        <span class="total-value" style="color:#1e40af; font-size:13px; font-weight:800;">{_fmt(T.get('remaining',0))}</span>
      </div>
    </div>

    <div class="notes">{inv.get('notes','شكراً لثقتكم')}</div>
    <div class="footer">{H.get('slogan','نقدّم خدمات مختلفة لتحسين صحتك')}</div>
  </div>

  <script>
    // طباعة تلقائية بعد الفتح لسهولة الاستخدام
    window.addEventListener('load', function() {{
      setTimeout(function() {{ try {{ window.print(); }} catch(e) {{}} }}, 300);
    }});
    document.addEventListener('keydown', function(e) {{
      if ((e.ctrlKey || e.metaKey) && e.key === 'p') {{ e.preventDefault(); window.print(); }}
      if (e.key === 'Escape') {{ window.close(); }}
    }});
  </script>
</body>
</html>"""

    tmp_dir = tempfile.gettempdir()
    tmp_file = os.path.join(tmp_dir, f"invoice_{uuid.uuid4().hex}.html")
    with open(tmp_file, "w", encoding="utf-8") as f:
        f.write(html)

    file_url = f"file:///{tmp_file.replace(os.sep, '/')}"
    # فتح في المتصفح (لا يعتمد على flet ولا على اتصال قاعدة البيانات)
    webbrowser.open_new_tab(file_url)
    return tmp_file
