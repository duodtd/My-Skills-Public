"""Shared sellable-SKU filtering rules for source inspection and QC."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

UNSELLABLE_SPEC_INFO = {"不卖", "单个不卖"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalized_label(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _text(value))).casefold()


def sku_row_status(spec: Any, spec_info: Any) -> tuple[str, str]:
    """Return (status, reason): reference, sellable, or excluded."""
    spec_text = _text(spec)
    info_text = _text(spec_info)
    if not spec_text and not info_text:
        return "reference", "规格和规格信息均为空，不是SKU行"
    if not info_text:
        return "excluded", "规格信息为空"
    if _normalized_label(info_text) in {_normalized_label(item) for item in UNSELLABLE_SPEC_INFO}:
        return "excluded", f"规格信息标记为{info_text}"
    return "sellable", ""
