
# -*- coding: utf-8 -*-
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from .config import PRICE_Q, PRICING_POLICY

def quantize2(x: Decimal):
    mode = ROUND_HALF_EVEN if PRICING_POLICY.endswith("BANKERS") else ROUND_HALF_UP
    return Decimal(str(x)).quantize(PRICE_Q, rounding=mode)

def fmt_money(x): 
    return f"{quantize2(Decimal(str(x))):.2f}"

def _clean_ids(seq):
    return [str(x).strip() for x in (seq or []) if x and str(x).strip().upper() not in ("", "NONE", "NULL")]

def _split_ids(value: str):
    if not value: return []
    txt = str(value)
    for sep in [';', ' ', '\n', '\t']: txt = txt.replace(sep, ',')
    return [p.strip() for p in txt.split(',') if p.strip()]
