"""적요 검토 에이전트 테스트 — 가짜 AI로 'Python 검증이 AI의 실수를 잡는지'를 확인한다 (API 비용 없음)."""
import pytest

import config
import narrative_review as N
from masking import Masker
from tests.fake_llm import FakeClient, keyword_answer
from tests.helpers import make_lines, make_entries, expense


def one(je="JE1", text="대표이사 자녀 영어학원 수강료"):
    payload = [{"entry_id": je, "lines": [], "description": text, "source": "수기"}]
    return payload, {je: text}


# ----- 검증 규칙 -----
def test_valid_suspicion_with_exact_quote():
    ok, _ = N.validate({"category": "사적 사용 의심", "quote": "자녀 영어학원", "reason": "추가 확인 필요",
                        "confidence": "high"}, "대표이사 자녀 영어학원 수강료")
    assert ok


def test_fabricated_quote_rejected():
    # AI가 적요에 없는 표현을 '인용'하면 버린다
    ok, note = N.validate({"category": "사적 사용 의심", "quote": "대표 개인 용도", "reason": "x",
                           "confidence": "high"}, "대표이사 자녀 영어학원 수강료")
    assert not ok and "인용 문구가 적요에 없음" in note


def test_conclusion_word_rejected():
    ok, note = N.validate({"category": "사적 사용 의심", "quote": "자녀", "reason": "횡령으로 보임",
                           "confidence": "high"}, "자녀 학원비")
    assert not ok and note == "결론 단어 사용"


@pytest.mark.parametrize("item", [
    {"category": "위험", "quote": "", "reason": "", "confidence": "high"},           # 목록에 없는 분류
    {"category": "정상", "quote": "", "reason": "", "confidence": "매우 높음"},      # 목록에 없는 확신도
    {"category": "의심 표현", "quote": "", "reason": "x", "confidence": "low"},      # 의심인데 인용 없음
])
def test_malformed_items_rejected(item):
    ok, _ = N.validate(item, "업무 택시비")
    assert not ok


def test_blank_description_may_be_unclear_without_quote():
    ok, _ = N.validate({"category": "성격 불명확", "quote": "", "reason": "적요 없음", "confidence": "low"}, "")
    assert ok


# ----- 묶음 처리 -----
def test_missing_extra_and_duplicate_entries():
    payload = [{"entry_id": j, "lines": [], "description": "업무 택시비", "source": "수기"} for j in ("A", "B", "C")]
    masked = {p["entry_id"]: p["description"] for p in payload}
    normal = {"category": "정상", "quote": "", "reason": "", "confidence": "high"}
    answer = {"results": [{"entry_id": "A", **normal},
                          {"entry_id": "A", **normal},          # 같은 전표 두 번
                          {"entry_id": "Z", **normal}]}         # 보내지 않은 전표 (B, C 는 빠짐)
    results, missing, _ = N.review_batch(payload, masked, "n1", FakeClient(lambda p: answer))
    assert results["A"]["status"] == "확인 불가"
    assert "Z" not in results
    assert missing == ["B", "C"]


def test_non_json_answer_means_all_missing():
    payload, masked = one()
    results, missing, _ = N.review_batch(payload, masked, "n1", FakeClient(lambda p: "죄송합니다, 답할 수 없습니다"))
    assert results == {} and missing == ["JE1"]


# ----- 보내는 내용 -----
def test_payload_has_no_amount_date_or_names():
    import pandas as pd
    lines = make_lines([expense("JE1", amount=1_850_000, desc="(주)대성산업 접대 골프 라운딩", cp="C001",
                                preparer="U01")])
    entries = make_entries([expense("JE1", amount=1_850_000, desc="(주)대성산업 접대 골프 라운딩")])
    payload, masked, account_names = N.build_payload(entries, lines, Masker(["(주)대성산업"], ["김지원"]))
    assert account_names["JE1"] == {"830", "253"}            # 테스트 데이터는 계정명 = 계정코드
    p = payload[0]
    assert set(p) == {"entry_id", "lines", "description", "source"}       # 금액·날짜·입력자 없음
    assert set(p["lines"][0]) == {"account_name", "side"}
    assert "대성산업" not in p["description"] and "[거래처]" in p["description"]
    assert "1850000" not in str(payload) and "1,850,000" not in str(payload)


def test_masker_hides_people_and_unlisted_companies():
    m = Masker(["(주)대성산업"], ["한상철"])
    assert m.mask("한상철 부장 개인 차량 수리비")[0] == "[인물] 부장 개인 차량 수리비"
    assert m.mask("(주)스마트컨설팅 수수료")[0] == "[거래처] 수수료"
    assert m.mask("대표이사 자녀 학원비")[0] == "대표이사 자녀 학원비"       # 직위는 남긴다


# ----- 전체 실행 (가상 데이터가 있을 때) -----
@pytest.mark.skipif(not (N.ROOT / config.DATA_DIR / "ledger.csv").exists(), reason="가상 데이터 없음")
def test_run_end_to_end_with_fake_ai(tmp_path):
    client = FakeClient(keyword_answer)
    path = N.run("n1", max_batches=3, batch_size=40, client=client, output_dir=tmp_path)
    import pandas as pd
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert len(df) == 120 and client.calls == 3
    assert (df["status"] == "유효").all()
    # 이어서 실행하면 이미 한 전표는 다시 보내지 않는다
    N.run("n1", max_batches=1, batch_size=40, client=client, output_dir=tmp_path)
    df2 = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert len(df2) == 160 and df2["je_id"].is_unique


# ----- n2: 계정 불일치 자기모순 검사 -----
def test_self_contradiction_rejected():
    # "명절 선물은 접대비가 맞다"면서 접대비 전표를 계정 불일치로 분류 → 버린다
    item = {"category": "계정 불일치", "quote": "명절 선물", "expected_account": "접대비",
            "reason": "접대비 처리 적정성 확인 필요", "confidence": "medium"}
    ok, note = N.validate(item, "[거래처] 명절 선물", {"접대비", "미지급금"}, "n2")
    assert not ok and note.startswith("자기모순")


def test_real_account_mismatch_passes():
    item = {"category": "계정 불일치", "quote": "접대 골프", "expected_account": "접대비",
            "reason": "접대 성격 지출이 복리후생비로 처리됨", "confidence": "high"}
    ok, _ = N.validate(item, "[거래처] 접대 골프 라운딩", {"복리후생비", "부가세대급금", "미지급금"}, "n2")
    assert ok


def test_n2_requires_expected_account_but_n1_does_not():
    item = {"category": "계정 불일치", "quote": "접대 골프", "reason": "x", "confidence": "high"}
    assert not N.validate(item, "[거래처] 접대 골프", {"복리후생비"}, "n2")[0]
    assert N.validate(item, "[거래처] 접대 골프", {"복리후생비"}, "n1")[0]


def test_result_file_name_includes_prompt_and_data(monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", "data_test")
    assert N.result_path("n2").name == "narrative_n2_data_test.csv"



def test_n3_registered_and_checks_self_contradiction():
    from prompts import NARRATIVE_PROMPTS, REQUIRES_EXPECTED_ACCOUNT, DEFAULT_NARRATIVE_PROMPT
    assert "n3" in NARRATIVE_PROMPTS and "n3" in REQUIRES_EXPECTED_ACCOUNT and DEFAULT_NARRATIVE_PROMPT == "n3"
    item = {"category": "계정 불일치", "quote": "명절 선물", "expected_account": "접대비",
            "reason": "확인 필요", "confidence": "medium"}
    assert not N.validate(item, "[거래처] 명절 선물", {"접대비"}, "n3")[0]
