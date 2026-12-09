"""Compatibility imports; all confirmation paths use the validated delivery service."""

from app.qr.service import _render_qr, generate_qr, get_qr, process_scan

__all__ = ["_render_qr", "generate_qr", "get_qr", "process_scan"]
