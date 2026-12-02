"""Find text that overflowed its box in a rendered .odp / .odt, by asking LibreOffice."""

from .layout import LayoutFinding, LayoutReport, check_layout, check_layout_pdf
from .preview import PreviewUnavailable, convert_to_pdf, rasterise_pdf, render_pages
from .soffice import find_soffice, run_soffice_convert

__version__ = "0.1.0"

__all__ = [
    "LayoutFinding",
    "LayoutReport",
    "PreviewUnavailable",
    "check_layout",
    "check_layout_pdf",
    "convert_to_pdf",
    "find_soffice",
    "rasterise_pdf",
    "render_pages",
    "run_soffice_convert",
]
