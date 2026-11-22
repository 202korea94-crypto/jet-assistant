"""
masking.py — AI에 보내기 전에 거래처·사람 이름을 가린다 [PY]

왜 가리나?
  감사인이 고객 데이터를 외부 AI 서비스에 보낼 때 가장 먼저 받는 질문이 "무엇을 보냈나"이다.
  적요 검토에는 거래처나 사람이 '누구인지'가 필요 없고 '어떤 성격의 거래인지'만 필요하다.
  그래서 이름은 가리고, 무엇을 가렸는지는 기록으로 남긴다 (조서에 첨부 가능).

가리는 것
  - 거래처 목록의 거래처명 → [거래처]
  - 목록에 없어도 "(주)○○", "○○(주)" 형태의 회사명 → [거래처]
  - 사용자 목록의 사람 이름 → [인물]
가리지 않는 것
  - "대표이사", "부장" 같은 직위 — 적요 판단(사적 사용 의심 등)에 필요하다
  - 금액·날짜는 애초에 AI에 보내지 않는다 (narrative_review.py 가 적요와 계정명만 보냄)
"""

import re

COMPANY_PATTERN = re.compile(r"\(주\)\s*[가-힣A-Za-z0-9]+|[가-힣A-Za-z0-9]+\s*\(주\)|주식회사\s*[가-힣A-Za-z0-9]+")


class Masker:
    def __init__(self, counterparty_names=(), person_names=()):
        # 긴 이름부터 바꿔야 "한빛"이 "한빛홀딩스"를 먼저 망가뜨리지 않는다
        self.counterparties = sorted({n for n in counterparty_names if n}, key=len, reverse=True)
        self.people = sorted({n for n in person_names if n and n != "SYSTEM"}, key=len, reverse=True)

    @classmethod
    def from_reference(cls, counterparties, users):
        return cls(counterparties["name"].tolist(), users["name"].tolist())

    def mask(self, text):
        """가린 문장과, 가린 항목 수를 돌려준다."""
        if not text:
            return "", 0
        count = 0
        for name in self.counterparties:
            if name in text:
                count += text.count(name)
                text = text.replace(name, "[거래처]")
        text, n = COMPANY_PATTERN.subn("[거래처]", text)
        count += n
        for name in self.people:
            if name in text:
                count += text.count(name)
                text = text.replace(name, "[인물]")
        return text, count
