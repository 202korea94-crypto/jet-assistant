"""테스트용 가짜 AI. 실제 API 를 부르지 않고, 받은 전표 목록을 보고 정해진 방식으로 답한다."""
import json
import re


class FakeResponse:
    def __init__(self, text):
        self.output_text = text
        self.usage = type("U", (), {"input_tokens": 100, "output_tokens": 50})()


class FakeClient:
    """answer(payload) → AI 답 dict 를 만드는 함수를 받아, responses.create 를 흉내 낸다."""
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0
        self.responses = self

    def create(self, model, instructions, input, text):
        self.calls += 1
        payload = json.loads(input[input.index("["):])
        out = self.answer(payload)
        return FakeResponse(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False))


KEYWORDS = {"자녀": "사적 사용 의심", "개인": "사적 사용 의심", "가족": "사적 사용 의심",
            "임시": "의심 표현", "증빙 없음": "의심 표현", "골프": "계정 불일치", "명품": "계정 불일치"}


def keyword_answer(payload):
    """키워드가 있으면 그 단어를 인용해 의심, 없으면 정상 — 규칙을 아는 '모범 답안'."""
    results = []
    for p in payload:
        hit = next(((k, c) for k, c in KEYWORDS.items() if k in p["description"]), None)
        if hit:
            results.append({"entry_id": p["entry_id"], "category": hit[1], "quote": hit[0],
                            "reason": "추가 확인 필요", "confidence": "medium"})
        elif not re.sub(r"\[(거래처|인물)\]", "", p["description"]).strip():
            results.append({"entry_id": p["entry_id"], "category": "성격 불명확", "quote": "",
                            "reason": "적요 없음", "confidence": "low"})
        else:
            results.append({"entry_id": p["entry_id"], "category": "정상", "quote": "", "reason": "",
                            "confidence": "high"})
    return {"results": results}


def good_inquiry_answer(payload):
    """질의 문안 '모범 답안': 기준을 모두 다루고 숫자는 자리표시자로."""
    out = []
    for p in payload:
        if "topics" in p:                                   # q3
            covers = list(p["topics"])
        else:                                               # q1·q2
            covers = list(p["criteria"]) + (["적요 검토"] if p["narrative_flag"] else [])
        q = "{전표번호} 전표({금액}, 전기일 {전기일})의 거래 내용과 승인 경위를 설명해 주시기 바랍니다."
        if not re.sub(r"\[(거래처|인물)\]", "", p["description"]).strip():
            q += " 거래 내용을 설명해 주시기 바랍니다."
        out.append({"entry_id": p["entry_id"], "question": q, "requested_evidence": ["품의서·승인 문서"],
                    "covers": covers})
    return {"inquiries": out}
