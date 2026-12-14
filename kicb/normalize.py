"""Korean-aware normalization used by validators and graders.

Everything here is deterministic and dependency free so any submitter can
reproduce a grade bit for bit.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_PUNCT = re.compile(r"[\s\-_.,:;·ㆍ•\"'`´‘’“”()\[\]{}<>|/\\~!?*#→▶○●※]+")

# ---------------------------------------------------------------- text


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s).translate(_ZW)


def squash(s: str) -> str:
    """Lowercase, NFC, drop whitespace and punctuation. For containment tests."""
    return _PUNCT.sub("", nfc(s).lower())


# 조사/어미 제거는 하지 않는다. 별칭(aliases)으로 허용 표기를 명시하는 것이 공정하다.

# ---------------------------------------------------------------- numbers

_SMALL = {"천": 1000, "백": 100}
_LARGE = {"조": 10**12, "억": 10**8, "만": 10**4}
_NUM = re.compile(
    r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(천|백)?\s*(조|억|만)?(?![\d])"
)

_SINO = {"영": 0, "공": 0, "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SINO_SMALL = {"십": 10, "백": 100, "천": 1000}
_HANGUL_NUM = re.compile(r"[영공일이삼사오육칠팔구십백천만억]+")


def _sino_group(s: str) -> int:
    total, cur = 0, 0
    for ch in s:
        if ch in _SINO:
            cur = _SINO[ch]
        elif ch in _SINO_SMALL:
            total += (cur or 1) * _SINO_SMALL[ch]
            cur = 0
    return total + cur


def hangul_to_int(s: str) -> int | None:
    """삼십 → 30, 이천오백 → 2500, 일억이천오백만 → 125000000."""
    s = s.replace(" ", "")
    if not s or not _HANGUL_NUM.fullmatch(s):
        return None
    total = 0
    rest = s
    for ch, mult in (("억", 10**8), ("만", 10**4)):
        if ch in rest:
            head, rest = rest.split(ch, 1)
            total += (_sino_group(head) if head else 1) * mult
    return total + _sino_group(rest)


def extract_numbers(text: str, hangul: bool = False) -> list[float]:
    """All numeric values in text; '1억 2,500만 원' → [125000000].

    hangul=True also reads Sino-Korean numerals (삼십 → 30); off by default
    because words such as 일이 / 이상 would otherwise read as numbers.
    """
    t = nfc(text)
    out: list[float] = []
    matches = list(_NUM.finditer(t))
    # merge adjacent Korean-unit groups: "1억 2,500만"
    cur_sum, cur_end, cur_has_unit = 0.0, -1, False
    groups: list[float] = []
    for m in matches:
        num = float(m.group(1).replace(",", ""))
        small, large = m.group(2), m.group(3)
        val = num * (_SMALL[small] if small else 1) * (_LARGE[large] if large else 1)
        has_unit = bool(small or large)
        gap = t[cur_end:m.start()] if cur_end >= 0 else None
        if cur_has_unit and has_unit and gap is not None and gap.strip() == "":
            cur_sum += val
        else:
            if cur_end >= 0:
                groups.append(cur_sum)
            cur_sum = val
        cur_end = m.end()
        cur_has_unit = has_unit
    if cur_end >= 0:
        groups.append(cur_sum)
    out.extend(groups)
    if hangul:
        for m in re.finditer(r"[영공일이삼사오육칠팔구십백천만억]{2,}", t):
            v = hangul_to_int(m.group(0))
            if v is not None and v > 0:
                out.append(float(v))
    return out


def same_number(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# ---------------------------------------------------------------- dates

_DATE_PATTERNS = [
    re.compile(r"(?<!\d)(20\d{2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"),
    re.compile(r"(?<!\d)['’](\d{2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?!\d)"),
]
_MD = re.compile(r"(?<![\d.])(\d{1,2})\s*월\s*(\d{1,2})\s*일")


def extract_dates(text: str, default_year: int | None = 2026) -> set[str]:
    t = nfc(text)
    found: set[str] = set()
    for idx, pat in enumerate(_DATE_PATTERNS):
        for m in pat.finditer(t):
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if idx == 2:
                y += 2000
            try:
                found.add(date(y, mo, d).isoformat())
            except ValueError:
                pass
    if default_year:
        # month-day forms that are not already part of a full date
        full_spans = [m.span() for pat in _DATE_PATTERNS[:2] for m in pat.finditer(t)]
        for m in _MD.finditer(t):
            if any(a <= m.start() < b for a, b in full_spans):
                continue
            try:
                found.add(date(default_year, int(m.group(1)), int(m.group(2))).isoformat())
            except ValueError:
                pass
    return found


# ---------------------------------------------------------------- ids

DOC_ID = re.compile(r"KIC-(?:BIZ|DEV|CUS|POL)-\d{3}")


def extract_doc_ids(text: str) -> list[str]:
    return sorted(set(DOC_ID.findall(nfc(text))))


# ---------------------------------------------------------------- abstention

_ABSTAIN = re.compile(
    r"(없습니다|없음|없어요|찾을 수 없|확인되지 않|확인할 수 없|알 수 없|나와 있지 않|명시되어 있지 않|"
    r"기재되어 있지 않|존재하지 않|포함되어 있지 않|정보가 없|근거가 없|답변할 수 없|확인 불가|해당 문서가 없)"
)


def looks_like_abstention(text: str) -> bool:
    return bool(_ABSTAIN.search(nfc(text)))
