"""Deterministic checks for row-level Chinese/Thai detail alignment."""

import re


ANCHOR = re.compile(r"(?:[A-Za-z]+\d+[A-Za-z0-9.-]*|\d+(?:[.,x×-]\d+)*)", re.I)
CN_NUMBER_ALIASES = {
    "1": ("一", "单"),
    "2": ("二", "两"),
    "3": ("三",),
    "4": ("四",),
    "5": ("五",),
    "6": ("六",),
    "7": ("七",),
    "8": ("八",),
    "9": ("九",),
    "10": ("十",),
}


def _normalize_token(value: str) -> str:
    return value.casefold().replace("×", "x")


def missing_detail_anchors(thai: str, chinese: str) -> list[str]:
    """Return numeric/model anchors present in Thai but absent from its Chinese review text."""
    source = {_normalize_token(value) for value in ANCHOR.findall(thai or "")}
    target = {_normalize_token(value) for value in ANCHOR.findall(chinese or "")}
    missing = []
    for token in sorted(source):
        if token in target:
            continue
        if token in CN_NUMBER_ALIASES and any(alias in chinese for alias in CN_NUMBER_ALIASES[token]):
            continue
        missing.append(token)
    return missing
