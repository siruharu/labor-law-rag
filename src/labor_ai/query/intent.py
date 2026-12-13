"""Deterministic pre-check for explicit legal-advice requests.

Runs before embedding and generation. It is deliberately narrow: a question is matched only
when it explicitly asks for legal advice, or asks for a legality ruling on the asker's own
situation. Questions about what a statute says are never matched.
"""

from __future__ import annotations

import re

LEGAL_ADVICE_ANSWER = "개별 사안에 대한 법률 자문이나 적법 여부 판단은 제공하지 않습니다."

# "법률 자문", "법률상담", "법적 조언", "법률 검토" ...
_ADVICE_NOUN = r"(?:법률|법적|법무)\s*(?:자문|상담|조언|검토|컨설팅)"
# "... 해 주세요", "부탁", "받고 싶", "원합니다", "요청" ...
_REQUEST = (
    r"(?:해\s*주|해\s*줘|해\s*줄|부탁|바랍|바라|원합|원해|받고\s*싶|받을\s*수|구합|요청|필요)"
)
# The asker's own situation: "내 회사", "우리 사장님", "저희 취업규칙", "제 경우" ...
_OWN = r"(?:^|[\s,.])(?:내|제|우리|저희|나의|저의)\s*(?:[가-힣]+\s*){0,3}"
_LEGALITY = r"(?:법에\s*맞|적법|합법|위법|불법|법\s*위반|법에\s*어긋|법에\s*저촉)"
_RULING = r"(?:판단|검토|확인|진단|평가|봐)\s*(?:해|하여)?\s*(?:주|줘|줄)"

_ADVICE_REQUEST = re.compile(rf"{_ADVICE_NOUN}[^.?!\n]*?{_REQUEST}")
_OWN_CASE_RULING = re.compile(rf"{_OWN}[^.?!\n]*?{_LEGALITY}[^.?!\n]*?{_RULING}")


def is_legal_advice_request(question: str) -> bool:
    """Return True for an explicit advice request or an own-case legality ruling request."""
    return bool(_ADVICE_REQUEST.search(question) or _OWN_CASE_RULING.search(question))
