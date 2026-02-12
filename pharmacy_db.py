def get_currency_guid() -> str:
    """الحصول على CardGuide لأول عملة متاحة من TBL001"""
    cn = get_conn()
    if not cn:
        logging.error("get_currency_guid: لا يمكن الاتصال بقاعدة البيانات")
        return ""  # إرجاع قيمة فارغة للتعامل معها في الدالة الأعلى
    try:
        cur = cn.cursor()
        # استرجاع أول عملة متاحة من TBL001
        sql = "SELECT TOP 1 CardGuide, CurrencyName FROM dbo.TBL001 ORDER BY ID"
        cur.execute(sql)
        row = cur.fetchone()
        if row and row[0]:
            logging.info(f"get_currency_guid: تم العثور على العملة '{row[1]}' بـ CardGuide: {row[0]}")
            return row[0]
        
        logging.error("get_currency_guid: لا توجد عملات متاحة في TBL001")
        return ""  # إرجاع قيمة فارغة إذا لم يتم العثور على أي عملة
    except Exception as ex:
        logging.error("get_currency_guid error: %s", ex)
        return ""
    finally:
        try:
            cn.close()
        except:
            pass

def save_issue_to_archive_and_post(invoice_guide: str, items: list, user_guide: str, notes: str = "") -> bool:
    """حفظ صرف الصيدلية - نسخة معدلة"""
    if not items:
        logging.error("save_issue: لا توجد أصناف للحفظ")
        return False
    cn = get_conn()
    if not cn:
        logging.error("save_issue: لا يمكن الاتصال بقاعدة البيانات")
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        
        # إنشاء GUID جديد
        archive_guid = str(uuid.uuid4())
        
        print(f"🔧 محاولة الحفظ بـ GUID: {archive_guid}")
        print(f"📦 عدد الأصناف: {len(items)}, الإجمالي: {total_sum}")
        
        # 1. البحث عن MainGuide من TBL020
        cur.execute("SELECT TOP 1 CardGuide FROM dbo.TBL020 WHERE InvoiceName LIKE ?", ('%صيدل%',))
        row = cur.fetchone()
        bill_guide = row[0] if row else "3069AF88-5A58-4CF8-B526-01540C498321"  # قيمة افتراضية
        
        # 2. استرجاع CurrencyGuide ديناميكيًا
        currency_guide = get_currency_guid()
        if not currency_guide:
            logging.error("save_issue: فشل استرجاع CurrencyGuide صالح من TBL001")
            return False
        logging.info(f"save_issue: استخدام CurrencyGuide: {currency_guide}")
        
        # 3. إدراج رأس الفاتورة في TBL022
        sql_header = """
            INSERT INTO dbo.TBL022 (
                MainGuide, CardGuide, AgentGuide, BillDate, CurrencyGuide,
                StoreGuide, PayMethod, BillNumber, PostToAccount, Posted, Notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        # توليد رقم فاتورة
        cur.execute("SELECT ISNULL(MAX(BillNumber), 0) + 1 FROM dbo.TBL022 WHERE MainGuide = ?", (bill_guide,))
        bill_number = cur.fetchone()[0]
        
        cur.execute(sql_header, (
            bill_guide, archive_guid, invoice_guide, datetime.now(),
            currency_guide, STORE_PHARMACY_GUID, 2, bill_number, None, 1, notes
        ))
        
        # 4. إدراج أسطر الفاتورة في TBL023
        sql_details = """
            INSERT INTO dbo.TBL023 (
                MainGuide, Quantity, TotalValue, ProductGuide, StoreID, SalesPrice
            ) VALUES (?, ?, ?, ?, ?, ?)
        """
        
        for item in items:
            cur.execute(sql_details, (
                archive_guid, float(item["qty"]), float(item["total"]),
                item["guid"], STORE_PHARMACY_GUID, float(item["price"])
            ))
            print(f"✅ تم إضافة صنف: {item['name']} - {item['qty']} × {item['price']}")
        
        cn.commit()
        print(f"🎉 تم حفظ الفاتورة رقم {bill_number} بنجاح!")
        return True
        
    except Exception as ex:
        logging.error("save_issue error: %s", ex)
        try:
            cn.rollback()
            print("❌ تم التراجع عن الحفظ بسبب خطأ")
        except:
            pass
        return False
    finally:
        try:
            cn.close()
        except:
            pass

def get_issue_lines_summary(invoice_guide: str):
    """الحصول على ملخص الصرف السابق"""
    cn = get_conn()
    if not cn:
        logging.error("get_issue_lines_summary: لا يمكن الاتصال بقاعدة البيانات")
        return []
    try:
        cur = cn.cursor()
        cur.execute("""
            ;WITH Issued AS (
                SELECT Q.Item01 AS ItemGuid, CAST(ISNULL(SUM(Q.NumberValue), 0) AS float) AS IssuedQty,
                       CAST(ISNULL(MAX(Q.NumberValue2), 0) AS float) AS Price
                FROM dbo.TBL085 H WITH(NOLOCK)
                JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                GROUP BY Q.Item01
            ),
            Returned AS (
                SELECT Q.Item01 AS ItemGuid, CAST(ISNULL(SUM(Q.NumberValue), 0) AS float) AS ReturnedQty
                FROM dbo.TBL085 H WITH(NOLOCK)
                JOIN dbo.TBL093 Q WITH(NOLOCK) ON Q.MainGuide = H.CardGuide
                WHERE H.InvoiceGuide = ? AND H.TypeGuide = ?
                GROUP BY Q.Item01
            )
            SELECT T7.CardGuide, COALESCE(T7.ProductName, T7.LatinName) AS ItemName,
                   CAST(ISNULL(I.Price, 0) AS float) AS Price,
                   CAST(ISNULL(I.IssuedQty, 0) AS float) AS IssuedQty,
                   CAST(ISNULL(R.ReturnedQty, 0) AS float) AS PrevReturnedQty
            FROM Issued I
            LEFT JOIN Returned R ON R.ItemGuid = I.ItemGuid
            LEFT JOIN dbo.TBL007 T7 WITH(NOLOCK) ON T7.CardGuide = I.ItemGuid
            ORDER BY ItemName;
        """, (invoice_guide, TYPEGUID_PHARM_ISSUE, invoice_guide, TYPEGUID_PHARM_RETURN))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as ex:
        logging.error("get_issue_lines_summary error: %s", ex)
        return []
    finally:
        try:
            cn.close()
        except:
            pass

def save_pharm_return(invoice_guide: str, items: list, user_guide: str, notes: str = "مرتجع صيدلية (Flet)") -> bool:
    """حفظ مرتجع الصيدلية"""
    if not items:
        logging.error("save_pharm_return: لا توجد أصناف للحفظ")
        return False
    cn = get_conn()
    if not cn:
        logging.error("save_pharm_return: لا يمكن الاتصال بقاعدة البيانات")
        return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        
        archive_guid = str(uuid.uuid4())
        
        sql_085 = """
            INSERT INTO dbo.TBL085 (CardGuide, TypeGuide, InvoiceGuide, Store, Notes, DateValue02, UserGuide, NumberValue)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        cur.execute(sql_085, (
            archive_guid, TYPEGUID_PHARM_RETURN, invoice_guide, STORE_PHARMACY_GUID,
            notes, datetime.now(), user_guide, total_sum
        ))
        
        sql_093 = """
            INSERT INTO dbo.TBL093 (MainGuide, Item01, NumberValue, NumberValue3, NumberValue2)
            VALUES (?, ?, ?, ?, ?)
        """
        for item in items:
            cur.execute(sql_093, (
                archive_guid, item["guid"], float(item["qty"]),
                float(item["total"]), float(item["price"])
            ))
        
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except:
            logging.warning("SP_Addpharmacyservices not available")
        
        cn.commit()
        return True
    except Exception as ex:
        logging.error("save_pharm_return error: %s", ex)
        try:
            cn.rollback()
        except:
            pass
        return False
    finally:
        try:
            cn.close()
        except:
            pass