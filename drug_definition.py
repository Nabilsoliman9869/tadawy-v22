import flet as ft
import uuid
import pyodbc

def main(page: ft.Page):
    page.title = "تعريف دواء"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.scroll = ft.ScrollMode.ADAPTIVE

    # حقل رقم الصنف (تلقائي)
    card_code_field = ft.TextField(
        label="رقم الصنف",
        read_only=True,
        width=250,
        value=str(uuid.uuid4())[:8].upper()
    )

    # حقل المجموعة (مطلوب)
    group_guid_field = ft.Dropdown(
        label="المجموعة",
        width=250,
        options=[],
        hint_text="اختر المجموعة"
    )

    # حقل اسم الدواء (مطلوب)
    product_name_field = ft.TextField(
        label="اسم الدواء",
        width=372,
        hint_text="أدخل اسم الدواء"
    )

    # حقل الاسم بالإنجليزية
    latin_name_field = ft.TextField(
        label="الاسم بالانجليزية",
        width=372,
        hint_text="أدخل الاسم بالإنجليزية"
    )

    # حقل الوحدة (مطلوب)
    unit_field = ft.TextField(
        label="الوحدة",
        width=250,
        hint_text="أدخل الوحدة"
    )

    # حقل الباركود
    barcode_field = ft.TextField(
        label="رمز الباركود",
        width=250,
        hint_text="أدخل رمز الباركود"
    )

    # حقل سعر المستهلك (مطلوب)
    end_user_price_field = ft.TextField(
        label="سعر المستهلك",
        width=250,
        hint_text="0.0",
        keyboard_type=ft.KeyboardType.NUMBER
    )

    # حقل التكلفة الافتراضية (مطلوب)
    stander_cost_field = ft.TextField(
        label="التكلفة الافتراضية",
        width=250,
        hint_text="0.0",
        keyboard_type=ft.KeyboardType.NUMBER
    )

    # حقل توقف
    not_active_field = ft.Checkbox(
        label="توقف",
        value=False
    )

    # حقل المستخدم
    by_user_field = ft.Dropdown(
        label="المستخدم",
        width=226,
        options=[],
        read_only=True
    )

    # حقل الصورة
    card_image_field = ft.Image(
        width=150,
        height=150,
        src=""
    )

    def pick_files_result(e: ft.FilePickerResultEvent):
        if e.files:
            card_image_field.src = e.files[0].path
            page.update()

    file_picker = ft.FilePicker(on_result=pick_files_result)
    page.overlay.append(file_picker)

    attach_picture_btn = ft.ElevatedButton(
        "ارفاق صورة",
        width=150,
        on_click=lambda _: file_picker.pick_files()
    )

    # زر الإدخال
    def insert_record(e):
        if not validate_form():
            return
        
        try:
            success = insert_into_database()
            if success:
                page.snack_bar = ft.SnackBar(ft.Text("تم إدخال الدواء بنجاح!"))
                page.snack_bar.open = True
                clear_form()
            else:
                page.snack_bar = ft.SnackBar(ft.Text("خطأ في إدخال البيانات!"))
                page.snack_bar.open = True
        except Exception as ex:
            page.snack_bar = ft.SnackBar(ft.Text(f"خطأ: {str(ex)}"))
            page.snack_bar.open = True
        
        page.update()

    def validate_form():
        if not product_name_field.value:
            product_name_field.error_text = "اسم الدواء مطلوب"
            page.update()
            return False
        else:
            product_name_field.error_text = None
        
        if not unit_field.value:
            unit_field.error_text = "الوحدة مطلوبة"
            page.update()
            return False
        else:
            unit_field.error_text = None
        
        if not end_user_price_field.value:
            end_user_price_field.error_text = "سعر المستهلك مطلوب"
            page.update()
            return False
        else:
            end_user_price_field.error_text = None
        
        if not stander_cost_field.value:
            stander_cost_field.error_text = "التكلفة الافتراضية مطلوبة"
            page.update()
            return False
        else:
            stander_cost_field.error_text = None
        
        return True

    def insert_into_database():
        try:
            # اتصال بقاعدة البيانات
            connection_string = "DRIVER={SQL Server};SERVER=.;DATABASE=ElTadawy2025;Trusted_Connection=yes;"
            conn = pyodbc.connect(connection_string)
            cursor = conn.cursor()

            # إعداد القيم للإدخال
            card_guide = str(uuid.uuid4())
            card_code = card_code_field.value
            product_name = product_name_field.value
            latin_name = latin_name_field.value or product_name
            unit = unit_field.value
            barcode = barcode_field.value or ""
            end_user_price = float(end_user_price_field.value or 0)
            stander_cost = float(stander_cost_field.value or 0)
            not_active = 1 if not_active_field.value else 0

            # استعلام الإدخال
            insert_query = """
            INSERT INTO [dbo].[TBL007] (
                [CardGuide], [CardCode], [ProductName], [LatinName], [StatementName],
                [Unit], [Barcode], [EndUserPrice], [StanderCost], [NotActive],
                [ByUser], [StockProduct], [ListAlternatives], [GroupGuid]
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
            """

            # تنفيذ الإدخال
            cursor.execute(insert_query, 
                card_guide, card_code, product_name, latin_name, product_name,
                unit, barcode, end_user_price, stander_cost, not_active,
                None, None  # ByUser و GroupGuid يمكن إضافتهما لاحقاً
            )
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"Database error: {e}")
            return False

    def clear_form(e=None):
        card_code_field.value = str(uuid.uuid4())[:8].upper()
        product_name_field.value = ""
        latin_name_field.value = ""
        unit_field.value = ""
        barcode_field.value = ""
        end_user_price_field.value = ""
        stander_cost_field.value = ""
        not_active_field.value = False
        card_image_field.src = ""
        page.update()

    def close_form(e):
        page.window_close()

    # الأزرار
    buttons_row = ft.Row([
        ft.ElevatedButton("إدخال", on_click=insert_record, width=88),
        ft.ElevatedButton("جديد", on_click=clear_form, width=88),
        ft.ElevatedButton("تعديل", width=88),
        ft.ElevatedButton("حذف", width=88),
        ft.ElevatedButton("طباعة", width=88),
        ft.ElevatedButton("إغلاق", on_click=close_form, width=88),
    ])

    # تخطيط النموذج
    form = ft.Container(
        content=ft.Column([
            # العنوان والإرشادات
            ft.Container(
                content=ft.Text("الارشادات", size=20, weight=ft.FontWeight.BOLD),
                padding=10
            ),
            
            # الصف الأول: المجموعة ورقم الصنف
            ft.Row([
                ft.Column([
                    ft.Text("اختار المجموعة اجباري", size=12),
                    group_guid_field
                ]),
                ft.Column([
                    ft.Text("رقم الصنف", size=12),
                    card_code_field
                ])
            ]),
            
            # الصف الثاني: اسم الدواء
            ft.Row([
                ft.Column([
                    ft.Text("الاسم اجباري", size=12),
                    product_name_field
                ])
            ]),
            
            # الصف الثالث: الاسم بالإنجليزية
            ft.Row([
                ft.Column([
                    ft.Text("الاسم بالانجليزية", size=12),
                    latin_name_field
                ])
            ]),
            
            # الصف الرابع: الوحدة والباركود
            ft.Row([
                ft.Column([
                    ft.Text("الوحدة اجباري", size=12),
                    unit_field
                ]),
                ft.Column([
                    ft.Text("الرفم بالاسكانر او يدوي", size=12),
                    barcode_field
                ])
            ]),
            
            # عنوان الأسعار
            ft.Container(
                content=ft.Text("الاسعـــــــــــــــــار", size=12, weight=ft.FontWeight.BOLD),
                padding=ft.padding.only(top=20)
            ),
            
            # الصف الخامس: الأسعار
            ft.Row([
                ft.Column([
                    end_user_price_field
                ]),
                ft.Column([
                    stander_cost_field
                ])
            ]),
            
            # الصف السادس: الصورة وخيار التوقف
            ft.Row([
                ft.Column([
                    card_image_field,
                    attach_picture_btn
                ]),
                ft.Column([
                    not_active_field
                ])
            ]),
            
            # الصف السابع: المستخدم
            ft.Row([
                by_user_field
            ]),
            
            # أزرار التحكم
            ft.Container(
                content=buttons_row,
                padding=ft.padding.only(top=20)
            )
        ]),
        padding=20
    )

    page.add(form)

if __name__ == "__main__":
    ft.app(target=main)