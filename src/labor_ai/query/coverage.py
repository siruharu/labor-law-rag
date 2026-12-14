"""Deterministic coverage gate for questions that name a statute.

Runs before embedding and generation. When a question explicitly names statutes and none
of them has a ready index version on the reference date, the query is refused instead of
being answered from whatever other statute happens to be indexed.

Only names in KNOWN_LAWS are recognised. A question that names no known statute, or names
at least one indexed statute, keeps the normal retrieval flow.

The same names also limit retrieval (search_scope): a question about one statute should not
have its context filled with look-alike provisions of another.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from labor_ai.db.models import DocumentVersion, LegalDocument

# Canonical statute name -> official abbreviation, if any (the canonical name itself always
# matches). Matching ignores whitespace and middle dots. Names and abbreviations are the
# "법령명한글" and "법령약칭명" values returned by the National Law Information Center search
# API (https://www.law.go.kr/DRF/lawSearch.do, target=law), checked on 2026-12-13.
KNOWN_LAWS: dict[str, tuple[str, ...]] = {
    "근로기준법": (),
    "최저임금법": (),
    "근로자퇴직급여 보장법": ("퇴직급여법",),
    "산업재해보상보험법": ("산재보험법",),
    "산업안전보건법": (),
    "고용보험법": (),
    "임금채권보장법": (),
    "노동조합 및 노동관계조정법": ("노동조합법",),
    "남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률": ("남녀고용평등법",),
    "기간제 및 단시간근로자 보호 등에 관한 법률": ("기간제법",),
    "파견근로자 보호 등에 관한 법률": ("파견법",),
    "근로자참여 및 협력증진에 관한 법률": ("근로자참여법",),
    "중대재해 처벌 등에 관한 법률": ("중대재해처벌법",),
    "노동위원회법": (),
    "직업안정법": (),
    "공인노무사법": (),
}

_SUBORDINATE = ("시행령", "시행규칙")
_SEPARATORS = re.compile(r"[\s·ㆍ・]+")


def normalize_law_name(value: str) -> str:
    """Drop whitespace and middle dots so spacing variants compare equal."""
    return _SEPARATORS.sub("", value)


def _spellings() -> list[tuple[str, str]]:
    pairs = [
        (normalize_law_name(spelling), canonical)
        for canonical, aliases in KNOWN_LAWS.items()
        for spelling in (canonical, *aliases)
    ]
    # Longest first, so a short name never claims part of a longer one.
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


_SPELLINGS = _spellings()


def named_laws(question: str) -> list[str]:
    """Return canonical names of the known statutes a question names, in order of appearance.

    "근로기준법 시행령" is reported as that decree, not as 근로기준법.
    """
    text = normalize_law_name(question)
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for spelling, canonical in _SPELLINGS:
        start = text.find(spelling)
        while start != -1:
            end = start + len(spelling)
            if not any(start < other_end and other_start < end for other_start, other_end in taken):
                name = canonical
                for suffix in _SUBORDINATE:
                    if text.startswith(suffix, end):
                        name = f"{canonical} {suffix}"
                        end += len(suffix)
                        break
                taken.append((start, end))
                found.append((start, name))
            start = text.find(spelling, start + 1)
    ordered: list[str] = []
    for _, name in sorted(found):
        if name not in ordered:
            ordered.append(name)
    return ordered


def search_scope(question: str) -> list[str]:
    """Return the statutes retrieval should be limited to, or an empty list for no limit.

    A named act brings its enforcement decree and rule with it, because questions about an
    act are often answered there. A named decree or rule stands alone. Several named
    statutes give the union. A question naming no known statute is not limited.
    """
    scope: list[str] = []
    for name in named_laws(question):
        family = (
            [name]
            if name.endswith(_SUBORDINATE)
            else [name, *(f"{name} {suffix}" for suffix in _SUBORDINATE)]
        )
        for member in family:
            if member not in scope:
                scope.append(member)
    return scope


def unindexed_named_laws(session: Session, question: str, as_of: date) -> list[str]:
    """Return the named statutes to refuse on, or an empty list to keep the normal flow.

    Non-empty only when the question names known statutes, some statute is searchable on
    as_of, and none of the named ones is. With nothing searchable at all the normal flow
    reports out_of_coverage, which this gate must not mask.
    """
    named = named_laws(question)
    if not named:
        return []
    indexed = {
        normalize_law_name(name)
        for name in session.scalars(
            select(LegalDocument.law_name_kr)
            .join(DocumentVersion, DocumentVersion.document_id == LegalDocument.id)
            .where(
                DocumentVersion.effective_date <= as_of,
                (DocumentVersion.end_date.is_(None) | (DocumentVersion.end_date > as_of)),
                DocumentVersion.index_state == "ready",
            )
            .distinct()
        ).all()
    }
    if not indexed:
        return []
    if any(normalize_law_name(name) in indexed for name in named):
        return []
    return named
