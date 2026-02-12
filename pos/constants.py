
# -*- coding: utf-8 -*-
import flet as ft

COLORS = {
    "BLUE":   "#1976d2",
    "GREEN":  "#2e7d32",
    "RED":    "#d32f2f",
    "ORANGE": "#ef6c00",
    "PURPLE": "#6a1b9a",
    "TEAL":   "#00897b",
    "WHITE":  "#ffffff",
    "GREY":   "#f3f4f6",
    "BORDER": "#e0e0e0",
    "TEXT":   "#222222",
    "WARN":   "#ffb300",
    "OK":     "#2e7d32",
    "ERR":    "#c62828",
    "INFO":   "#1976d2",
}
ACCENT_PALETTE = [COLORS["BLUE"], COLORS["GREEN"], COLORS["ORANGE"], COLORS["PURPLE"], COLORS["TEAL"], COLORS["RED"]]

def ICON(name: str):
    try:
        return getattr(ft.Icons, name)
    except Exception:
        return name.lower()
