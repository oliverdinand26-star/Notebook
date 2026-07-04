"""Wissenschaftliche Paper zusammenfassen (Claude) und in Zotero ablegen."""

from .summarize import PaperSummary, summarize_pdf
from .zotero_sink import add_to_zotero

__all__ = ["PaperSummary", "summarize_pdf", "add_to_zotero"]
