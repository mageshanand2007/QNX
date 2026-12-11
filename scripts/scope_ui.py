"""Shared presentation + data layer (aggregator).

Import from here in both front ends::

    from scope_ui import APP_CSS, CORE_JS, ANALYSER_JS, SECTIONS_JS, REPORT_JS

The modules split by concern:

``ui_tokens``    design tokens, app shell and report CSS
``ui_core``      pure data layer (``Core`` global)
``ui_analyser``  canvas instrument (``Scope`` global)
``ui_sections``  section renderers (``Render`` global)
``ui_boot``      workbench polling boot / report snapshot boot
``ui_report``    numbered report composition (``Report`` global)
"""

from __future__ import annotations

from ui_analyser import ANALYSER_JS
from ui_boot import REPORT_JS, WORKBENCH_JS
from ui_core import CORE_JS
from ui_report import REPORT_JS as REPORT_SECTIONS_JS
from ui_sections import SECTIONS_JS
from ui_tokens import APP_CSS

__all__ = [
    "APP_CSS", "CORE_JS", "ANALYSER_JS", "SECTIONS_JS", "REPORT_SECTIONS_JS",
    "WORKBENCH_JS", "REPORT_JS",
]
