
# -*- coding: utf-8 -*-
"""
Configuration: database & pricing policy
Edit these values to match your environment.
"""

from decimal import Decimal

# ---------- Pricing ----------
PRICE_Q = Decimal("0.01")
# Options: "LINE_HALF_UP" (default) or end with "BANKERS" to use ROUND_HALF_EVEN
PRICING_POLICY = "LINE_HALF_UP"

# ---------- DB Connection ----------
SERVER   = '.,1477'
DATABASE = 'ElTadawy2025'
USERNAME = 'sa'
PASSWORD = '123'
DRIVER   = '{ODBC Driver 17 for SQL Server}'
CONNECTION_TIMEOUT = 30
