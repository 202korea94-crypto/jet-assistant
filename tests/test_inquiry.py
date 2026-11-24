"""질의 문안 에이전트 테스트 — AI 가 숫자를 지어내거나 기준을 빠뜨리면 Python 이 막는지 확인 (API 비용 없음)."""
from datetime import date

import pandas as pd
import pytest

import config
import inquiry_drafter as Q
from tests.fake_llm import FakeClient, good_inquiry_answer

SENT = {"entry_id": "JE1", "criteria": ["결산일 이후 입력", "라운드 금액"],
        "narrative_flag": {"category": "성격 불명확", "reason": "조정 내용 불명확"},
        "lines": [], "description": "12월 매출 조정"}


def item(**changes):
    base = {"entry_id": "JE1",
            "question": "{전표번호} 전표({금액})를 결산일 이후 {입력일}에 입력한 경위와 '12월 매출 조정'의 내용을 설명해 주시기 바랍니다.",
            "requested_evidence": ["품의서·승인 문서", "세금계산서"],
            "covers": ["결산일 이후 입력", "라운드 금액", "적요 검토"]}
    base.update(changes)
    return base


def test_good_inquiry_passes():
    ok, note = Q.validate(item(), SENT)
    assert ok, note


@pytest.mark.parametrize("changes, expected", [
    ({"question": "{전표번호} 전표 5억원의 경위를 알려 주십시오."}, "숫자"),                      # 금액 직접 기재
    ({"question": "{전표번호} 전표를 2026년 1월 20일에 입력한 경위를 알려 주십시오."}, "숫자"),   # 날짜 직접 기재
    ({"question": "JE000123 전표의 경위를 알려 주십시오."}, "{전표번호}"),                     # 자리표시자 없음
    ({"question": "{전표번호} 전표 {거래처명} 관련 경위를 알려 주십시오."}, "모르는 자리표시자"),
    ({"question": "{전표번호} 전표는 회계기준 위반으로 보입니다. 설명 바랍니다."}, "단정"),
    ({"requested_evidence": ["녹취록"]}, "요청 증빙"),
    ({"requested_evidence": []}, "요청 증빙"),
    ({"covers": ["결산일 이후 입력", "적요 검토"]}, "다루지 않은 기준"),                      # 라운드 금액 빠뜨림
    ({"covers": ["결산일 이후 입력", "라운드 금액"]}, "적요 검토"),
])
def test_bad_inquiries_rejected(changes, expected):
    ok, note = Q.validate(item(**changes), SENT)
    assert not ok and expected in note


def test_blank_description_requires_explanation_request():
    sent = {**SENT, "description": "", "narrative_flag": None}
    ok, note = Q.validate(item(question="{전표번호} 전표의 입력 경위를 알려 주십시오.",
                               covers=["결산일 이후 입력", "라운드 금액"]), sent)
    assert not ok and "거래 내용 설명" in note
    q = "{전표번호} 전표의 입력 경위와 금액 산정 근거를 알려 주십시오. 거래 내용을 설명해 주시기 바랍니다."
    assert Q.validate(item(question=q, covers=["결산일 이후 입력", "라운드 금액"]), sent)[0]


def test_fill_uses_ledger_values_not_ai():
    entry = {"je_id": "JE000777", "amount": 500_000_000, "posting_date": date(2025, 12, 31),
             "entry_date": date(2026, 1, 20)}
    filled = Q.fill("{전표번호} 전표({금액}, 전기일 {전기일}, 입력일 {입력일})", entry)
    assert filled == "JE000777 전표(500,000,000원, 전기일 2025-12-31, 입력일 2026-01-20)"


def test_batch_missing_and_extra_entries():
    payload = [dict(SENT, entry_id=j) for j in ("A", "B")]
    answer = {"inquiries": [item(entry_id="A"), item(entry_id="Z")]}
    results, missing, _ = Q.draft_batch(payload, "q1", FakeClient(lambda p: answer))
    assert results["A"]["status"] == "초안" and "Z" not in results and missing == ["B"]


@pytest.mark.skipif(not (Q.ROOT / "data" / "ledger.csv").exists(), reason="가상 데이터 없음")
def test_run_end_to_end_with_fake_ai(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", "data")
    monkeypatch.setattr(Q, "load_narrative_flags", lambda prompt: ({}, None))   # 적요 결과 없이 선별 전표만
    path = Q.run("q1", client=FakeClient(good_inquiry_answer), output_dir=tmp_path)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert len(df) > 0 and (df["status"] == "초안").all()
    assert not df["question_filled"].str.contains(r"\{").any()           # 자리표시자가 모두 채워짐
    assert df.apply(lambda r: r["je_id"] in r["question_filled"], axis=1).all()


# ----- q2: 감사 절차 비공개 -----
@pytest.mark.parametrize("question", [
    "{전표번호} 전표는 라운드 금액으로 처리되었는데 금액 산정 근거를 알려 주십시오.",
    "{전표번호} 전표는 승인 한도 바로 아래 금액이므로 승인 경위를 설명해 주십시오.",
    "{전표번호} 전표가 선별되어 확인을 요청드립니다. 거래 내용을 알려 주십시오.",
    "{전표번호} 전표는 사적 사용이 의심되어 문의드립니다.",
])
def test_q2_rejects_questions_revealing_procedure(question):
    ok, note = Q.validate(item(question=question), SENT, "q2")
    assert not ok and "감사 절차" in note


def test_q2_accepts_factual_question():
    q = ("{전표번호} 전표({금액})를 {입력일}에 입력하신 사유와 금액 산정 근거, 승인하신 분을 알려 주시기 바랍니다. "
         "적요의 '12월 매출 조정' 내용도 설명해 주시기 바랍니다.")
    ok, note = Q.validate(item(question=q), SENT, "q2")
    assert ok, note


def test_q1_does_not_apply_leak_check():
    q = "{전표번호} 전표는 라운드 금액으로 처리되었는데 금액 산정 근거를 알려 주십시오."
    assert Q.validate(item(question=q), SENT, "q1")[0]


def test_blank_description_accepts_paraphrase():
    # q1 실행에서 막혔던 표현: "거래 내용을 자세히 설명해 주시고"
    sent = {**SENT, "description": "", "narrative_flag": None}
    q = "{전표번호} 전표는 적요가 비어 있습니다. 거래 내용을 자세히 설명해 주시고 승인 절차도 알려 주시기 바랍니다."
    assert Q.validate(item(question=q, covers=["결산일 이후 입력", "라운드 금액"]), sent, "q2")[0]
