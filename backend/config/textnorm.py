"""Text normalisation used to recognise the same company / job on different sites.

Persian text is typed in many equivalent ways (Arabic vs Persian ya/kaf, zero-width
joiners, different digits, legal suffixes...). The keys built here make those
variants compare equal. They are only used for MATCHING; the original text is
always what gets stored and shown.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_CHAR_MAP = str.maketrans(
    {
        "ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا", "ؤ": "و",
        "\u200c": " ", "\u200d": " ", "\u200f": " ", "\u200e": " ", "\u00a0": " ", "\u0640": "",
    }
)
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DIACRITICS = re.compile("[\u064b-\u065f\u0670\u06d6-\u06ed]")
_PARENTHESES = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_NOT_WORD = re.compile(r"[^\w\s]|_", re.UNICODE)

# Words that say what kind of organisation it is, not which one.
_COMPANY_NOISE = {
    "شرکت", "گروه", "موسسه", "مؤسسه", "سازمان", "هلدینگ", "سهامی", "خاص", "عام", "مسئولیت", "محدود",
    "co", "ltd", "inc", "llc", "company", "group", "corp", "corporation", "limited", "pjs", "jsc",
}
# Words that decorate a job title without changing the job.
_TITLE_NOISE = {
    "استخدام", "جذب", "نیازمندیم", "نیازمند", "فوری", "آقا", "خانم", "آقایان", "بانوان", "ترجیحا", "ترجیحاً",
    "مجرب", "با", "تجربه", "urgent", "hiring", "wanted", "required",
}


def normalize_text(value) -> str:
    """Lower-case, Persian-unified text with single spaces and no punctuation."""
    text = unicodedata.normalize("NFKC", "" if value is None else str(value))
    text = text.translate(_CHAR_MAP).translate(_DIGITS)
    text = _DIACRITICS.sub("", text).casefold()
    text = _NOT_WORD.sub(" ", text)
    return " ".join(text.split())


def company_key(name) -> str:
    """Key of a company name; empty when nothing identifying is left."""
    tokens = [token for token in normalize_text(name).split() if token not in _COMPANY_NOISE]
    return "".join(tokens)  # "دیجی کالا" and "دیجی‌کالا" -> same key


def title_key(title) -> str:
    """Key of a job title, ignoring decorations and anything in parentheses."""
    without_brackets = _PARENTHESES.sub(" ", "" if title is None else str(title))
    tokens = [token for token in normalize_text(without_brackets).split() if token not in _TITLE_NOISE]
    return " ".join(tokens)


def city_key(location) -> str:
    """The city of a location string such as "تهران، تهران" (first part)."""
    first = re.split(r"[،,]", "" if location is None else str(location), maxsplit=1)[0]
    return normalize_text(first).replace(" ", "")


def title_similarity(a: str, b: str) -> float:
    """0..1 similarity of two title keys (0 when either is empty)."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()
