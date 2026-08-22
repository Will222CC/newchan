# -*- coding: utf-8 -*-
"""报表生成模块"""

from .report_generator import ReportGenerator, generate_full_report
from .html_components import render_module, render_all, RENDERERS
from .html_assembler import assemble_html, MODULE_ORDER
from .apple_css_base import get_css

__all__ = [
    "ReportGenerator",
    "generate_full_report",
    "render_module",
    "render_all",
    "RENDERERS",
    "assemble_html",
    "MODULE_ORDER",
    "get_css",
]
