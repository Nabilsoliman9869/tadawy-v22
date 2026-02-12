
# TadawyPOS_Flet — Unified UI (Pharmacy + Vouchers)

**مقسّم ومرتب**:
```
TadawyPOS_Flet/
├─ main.py              # نقطة التشغيل — Tabs رئيسية
├─ helpers.py           # الاتصال + الاستعلامات + حفظ 085/093 + حفظ سندات 010/012
├─ ui_pharmacy.py       # تبويبات صرف/مرتجع المرضى
├─ ui_vouchers.py       # تبويب السندات المالية
└─ assets/logo.png
```

## المتطلبات
```
pip install flet pyodbc pillow
```

## التشغيل
```
python main.py
```

## ملاحظات
- **السندات المالية:** نقرأ الأنواع المسموحة من `TBL009` عبر `TBL125.Voucher02`، ثم نحاول ربطها بـ `TBL038.TypeGuide` امّا من عمود موجود في `TBL009` (إن وجد) أو بمطابقة `LatinName`.
- **الحسابات المتاحة لأسطر السند** من `TBL004` عبر `TBL125.User_Accounts`.
- **الحفظ:** ننفذ من بايثون نفس منطق الإجراء المخزن (بدون TVP). لو أردت استخدام الإجراء `sp_SaveAndPostVoucher` كما هو، نضيف التفاف (Wrapper) JSON أو TVP لاحقًا.
- **الفواتير (POS):** التبويب موجود كـ Placeholder وجاهز لدمج واجهتك POS الحالية (TBL022/023) بنفس هيكل المشروع.
