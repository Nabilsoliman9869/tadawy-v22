# db_pharm.py
import uuid, logging
from datetime import datetime
from db_core import get_conn, table_has_cols
from config import CONN_STR

def _next_cardnumber(cur, typeguide):
    cur.execute("""
        SELECT ISNULL(MAX(CardNumber), 0) + 1
        FROM dbo.TBL085 WITH (UPDLOCK, HOLDLOCK)
        WHERE TypeGuide = ?
    """, (typeguide,))
    r = cur.fetchone()
    return int(r[0]) if r and r[0] is not None else None

def _billnumber_for_invoice(cur, invoice_guide):
    cur.execute("SELECT TOP 1 BillNumber FROM dbo.TBL022 WITH (NOLOCK) WHERE CardGuide = ?", (invoice_guide,))
    r = cur.fetchone()
    return int(r[0]) if r and r[0] is not None else None

def _insert_085_header(cur, *, typeguide, store_guid, invoice_guide, user_guide, notes, total_sum):
    archive_guid = str(uuid.uuid4())
    base_cols = ["CardGuide", "TypeGuide", "InvoiceGuide", "Store", "Notes", "DateValue02", "UserGuide"]
    optional_cols = ["NumberValue", "CardNumber", "NumberValue01"]  # Total, Seq, BillNo
    cols085 = base_cols + table_has_cols(cur, "TBL085", optional_cols)
    placeholders = ", ".join("?" for _ in cols085)
    sql085 = f"INSERT INTO dbo.TBL085 ({', '.join(cols085)}) VALUES ({placeholders});"

    vals085 = [archive_guid, typeguide, invoice_guide, store_guid, notes or "", datetime.now(), user_guide]
    if "NumberValue" in cols085:
        vals085.append(float(total_sum))
    if "CardNumber" in cols085:
        vals085.append(_next_cardnumber(cur, typeguide))
    if "NumberValue01" in cols085:
        vals085.append(_billnumber_for_invoice(cur, invoice_guide))

    cur.execute(sql085, vals085)
    return archive_guid

def _insert_093_lines(cur, archive_guid, items):
    preferred = ["MainGuide","Item01","NumberValue","NumberValue3","NumberValue2"]
    existing = table_has_cols(cur, "TBL093", preferred)
    if not {"MainGuide","Item01"}.issubset(set(existing)):
        raise Exception("TBL093: أعمدة أساسية مفقودة (MainGuide/Item01).")
    qty_col   = "NumberValue"  if "NumberValue"  in existing else None
    total_col = "NumberValue3" if "NumberValue3" in existing else None
    price_col = "NumberValue2" if "NumberValue2" in existing else None
    if not (qty_col and total_col and price_col):
        raise Exception("TBL093: أعمدة الكمية/الإجمالي/السعر غير متوفرة.")

    sql093 = f"INSERT INTO dbo.TBL093 (MainGuide, Item01, {qty_col}, {total_col}, {price_col}) VALUES (?,?,?,?,?)"
    for it in items:
        cur.execute(sql093, (archive_guid, it["guid"], float(it["qty"]), float(it["total"]), float(it["price"])))

def save_pharm_issue_or_return(*, selected_typeguide: str, store_guid: str,
                               invoice_guide: str, user_guide: str,
                               items: list, notes: str = "") -> bool:
    if not items:
        return False
    cn = get_conn()
    if not cn: return False
    try:
        cur = cn.cursor()
        total_sum = sum(float(it.get("total", 0) or 0) for it in items)
        archive_guid = _insert_085_header(
            cur,
            typeguide=selected_typeguide,
            store_guid=store_guid,
            invoice_guide=invoice_guide,
            user_guide=user_guide,
            notes=notes,
            total_sum=total_sum
        )
        _insert_093_lines(cur, archive_guid, items)
        try:
            cur.execute("EXEC dbo.SP_Addpharmacyservices ?", (archive_guid,))
        except Exception as ex:
            logging.warning("SP_Addpharmacyservices warning: %s", ex)
        cn.commit()
        return True
    except Exception as ex:
        logging.error("save_pharm_issue_or_return error: %s", ex)
        try: cn.rollback()
        except: pass
        return False
    finally:
        try: cn.close()
        except: pass
