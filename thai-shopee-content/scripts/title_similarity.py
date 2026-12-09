"""Accuracy-first title similarity shared by production validation and workbook QC."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import unicodedata


OPTIONAL_WORD_WARNING_THRESHOLD = 0.50
OPTIONAL_CHAR_WARNING_THRESHOLD = 0.70
NEAR_COPY_ORDERED_THRESHOLD = 0.92
NEAR_COPY_CHAR_THRESHOLD = 0.75
TITLE_SIMILARITY_STOPWORDS = {
    "และ", "สำหรับ", "พร้อม", "ใช้", "กับ", "ใน", "ของ", "ที่", "มี", "เป็น",
    "ได้", "แบบ", "จาก", "หรือ", "ขนาด", "ประมาณ", "ช่วย", "เหมาะ", "บริเวณ",
    "ตัว", "ตาม", "ต่อ", "โดย", "ให้", "เพื่อ", "รวม", "มา", "บน", "ไว้",
    "หลัง", "ก่อน", "ขณะ", "หนึ่ง", "สอง", "สาม", "สี", "มล", "ซม", "มม",
}
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]+|[\u0E00-\u0E7F]+")


@dataclass(frozen=True)
class SimilarityFinding:
    left: int
    right: int
    severity: str
    kind: str
    score: float
    word_overlap: float
    char_overlap: float
    ordered_overlap: float


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold().strip()
    return re.sub(r"\s+", " ", text)


def _remove_protected_terms(value: object, protected_terms: tuple[str, ...] | list[str]) -> str:
    cleaned = normalize_title(value)
    terms = sorted(
        {normalize_title(term) for term in protected_terms if normalize_title(term)},
        key=len,
        reverse=True,
    )
    for term in terms:
        if re.fullmatch(r"[a-z0-9][a-z0-9._+\-]*", term):
            cleaned = re.sub(
                rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])",
                " ",
                cleaned,
                flags=re.I,
            )
        else:
            cleaned = cleaned.replace(term, " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def tokenize_title(value: object, protected_terms: tuple[str, ...] | list[str] = ()) -> set[str]:
    """Return optional content tokens after removing accurate mandatory terms."""
    tokens = TOKEN_PATTERN.findall(_remove_protected_terms(value, protected_terms))
    return {
        token
        for token in tokens
        if token not in TITLE_SIMILARITY_STOPWORDS and not any(char.isdigit() for char in token)
    }


def title_similarity(
    left: object,
    right: object,
    protected_terms: tuple[str, ...] | list[str] = (),
) -> float:
    """Return Jaccard overlap for optional words, not mandatory accurate terms."""
    left_tokens = tokenize_title(left, protected_terms)
    right_tokens = tokenize_title(right, protected_terms)
    union = left_tokens | right_tokens
    return len(left_tokens & right_tokens) / len(union) if union else 0.0


def _compact(value: object, protected_terms: tuple[str, ...] | list[str] = ()) -> str:
    return "".join(TOKEN_PATTERN.findall(_remove_protected_terms(value, protected_terms)))


def _token_sequence(value: object) -> tuple[str, ...]:
    return tuple(TOKEN_PATTERN.findall(normalize_title(value)))


def _grams(value: object, size: int, protected_terms: tuple[str, ...] | list[str]) -> set[str]:
    compact = _compact(value, protected_terms)
    if not compact:
        return set()
    if len(compact) < size:
        return {compact}
    return {compact[index:index + size] for index in range(len(compact) - size + 1)}


def char_ngram_similarity(
    left: object,
    right: object,
    size: int = 4,
    protected_terms: tuple[str, ...] | list[str] = (),
) -> float:
    """Return Thai-friendly character overlap after optional protected-term removal."""
    left_grams = _grams(left, size, protected_terms)
    right_grams = _grams(right, size, protected_terms)
    union = left_grams | right_grams
    return len(left_grams & right_grams) / len(union) if union else 0.0


def ordered_char_similarity(left: object, right: object) -> float:
    """Return an order-sensitive full-title score used only for near-copy blocking."""
    left_compact = _compact(left)
    right_compact = _compact(right)
    if not left_compact or not right_compact:
        return 0.0
    return SequenceMatcher(None, left_compact, right_compact, autojunk=False).ratio()


def similarity_findings(
    titles: list[str],
    protected_terms_by_title: list[list[str]] | None = None,
) -> list[SimilarityFinding]:
    """Classify exact duplicates, ordered near-copies, and optional-word overlap."""
    findings: list[SimilarityFinding] = []
    normalized = [normalize_title(title) for title in titles]
    protected = protected_terms_by_title or [[] for _ in titles]
    if len(protected) != len(titles):
        raise ValueError("protected_terms_by_title must match titles length")

    for left in range(len(titles)):
        if not normalized[left]:
            continue
        for right in range(left + 1, len(titles)):
            if not normalized[right]:
                continue
            if normalized[left] == normalized[right]:
                findings.append(SimilarityFinding(
                    left + 1, right + 1, "error", "exact", 1.0, 1.0, 1.0, 1.0,
                ))
                continue

            ordered_ratio = ordered_char_similarity(titles[left], titles[right])
            full_char_ratio = char_ngram_similarity(titles[left], titles[right])
            pair_protected = list(dict.fromkeys(protected[left] + protected[right]))
            word_ratio = title_similarity(titles[left], titles[right], pair_protected)
            optional_char_ratio = char_ngram_similarity(
                titles[left], titles[right], protected_terms=pair_protected,
            )
            left_sequence = _token_sequence(titles[left])
            right_sequence = _token_sequence(titles[right])
            pure_reorder = (
                left_sequence != right_sequence
                and (
                    Counter(left_sequence) == Counter(right_sequence)
                    or Counter(_compact(titles[left])) == Counter(_compact(titles[right]))
                )
            )

            if (
                not pure_reorder
                and ordered_ratio >= NEAR_COPY_ORDERED_THRESHOLD
                and full_char_ratio >= NEAR_COPY_CHAR_THRESHOLD
            ):
                findings.append(SimilarityFinding(
                    left + 1,
                    right + 1,
                    "error",
                    "near_copy",
                    max(ordered_ratio, full_char_ratio),
                    word_ratio,
                    optional_char_ratio,
                    ordered_ratio,
                ))
            elif (
                word_ratio >= OPTIONAL_WORD_WARNING_THRESHOLD
                or optional_char_ratio >= OPTIONAL_CHAR_WARNING_THRESHOLD
            ):
                findings.append(SimilarityFinding(
                    left + 1,
                    right + 1,
                    "warning",
                    "optional_overlap",
                    max(word_ratio, optional_char_ratio),
                    word_ratio,
                    optional_char_ratio,
                    ordered_ratio,
                ))
    return findings
