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


# ----- q3: 기준 이름 대신 '물어볼 사실'만 보냄 -----
from jet_rules import RULE_NAMES, FIRST_BATCH


def test_every_scored_rule_has_a_topic():
    scored = {r for r, w in config.RULE_WEIGHTS.items() if w > 0}
    assert scored <= set(config.RULE_TOPICS), sorted(scored - set(config.RULE_TOPICS))
    assert set(config.NARRATIVE_TOPICS) == {"계정 불일치", "사적 사용 의심", "성격 불명확", "의심 표현"}


def test_topics_merge_rules_so_ai_cannot_tell_which():
    # 드문 사용자(R07)와 임원 입력(R17)은 같은 사실로 합쳐진다
    assert Q.to_topics(["R07", "R17", "R04"], None) == ["입력한 담당자와 입력하게 된 경위", "금액을 산정한 근거"]
    assert Q.to_topics([], {"category": "사적 사용 의심", "reason": "x"}) == ["지출의 목적과 회사 비용으로 처리한 사유"]
    assert Q.to_topics([], None) == ["거래 내용"]


def test_topics_never_contain_rule_names_or_judgments():
    words = list(RULE_NAMES.values()) + ["의심", "불일치", "불명확"]
    texts = list(config.RULE_TOPICS.values()) + list(config.NARRATIVE_TOPICS.values())
    leaked = [(t, w) for t in texts for w in words if w in t]
    assert not leaked, leaked
    assert not any(Q.leaked_words(t) for t in texts)


def test_q3_payload_has_no_criteria_or_narrative_judgment():
    from tests.helpers import make_lines
    from masking import Masker
    lines = make_lines([dict(je="JE1", lines=[("830", 100, 0), ("253", 0, 100)], desc="대표이사 자택 가전제품 구입")])
    targets = pd.DataFrame([{"je_id": "JE1", "description": "대표이사 자택 가전제품 구입",
                             "criteria": ["입력이 드문 사용자"], "topics": ["입력한 담당자와 입력하게 된 경위"]}])
    flags = {"JE1": {"category": "사적 사용 의심", "reason": "대표이사 개인 용도 의심"}}
    payload, _ = Q.build_payload(targets, lines, Masker(), flags, "q3")
    p = payload[0]
    assert set(p) == {"entry_id", "topics", "lines", "description"}
    assert "드문" not in str(payload) and "의심" not in str(payload)


def test_q3_validation_checks_topics():
    sent = {"entry_id": "JE1", "topics": ["금액을 산정한 근거", "승인 절차와 승인한 사람"], "lines": [],
            "description": "시스템 구축 용역비"}
    good = {"entry_id": "JE1", "question": "{전표번호} 건의 금액 산정 근거와 승인하신 분, 승인 절차를 알려 주시기 바랍니다.",
            "requested_evidence": ["품의서·승인 문서"], "covers": sent["topics"]}
    assert Q.validate(good, sent, "q3")[0]
    partial = {**good, "covers": ["금액을 산정한 근거"]}
    ok, note = Q.validate(partial, sent, "q3")
    assert not ok and "다루지 않은 사실" in note


@pytest.mark.parametrize("question", [
    "{전표번호} 건은 담당자가 드문 분께서 처리하셨는데 경위를 알려 주십시오.",
    "{전표번호} 건은 임원 직접 입력하신 건으로 경위를 알려 주십시오.",
    "{전표번호} 건은 기말에 집중된 고액 거래입니다. 내용을 알려 주십시오.",
])
def test_paraphrased_leaks_from_q2_are_now_caught(question):
    assert Q.leaked_words(question)


def test_to_topics_merges_overlapping_topics():
    """q3 실험에서 발견: 같은 뜻의 주제가 두 번 들어가 질문이 중복됨."""
    from inquiry_drafter import to_topics
    # 시점 기준 R01·R02는 같은 주제 하나로
    assert to_topics(["R01", "R02"], None) == ["입력·처리 시점과 그 시점에 처리한 사유"]
    # "거래 내용"(R09)은 계정 주제(R06)에 포함되므로 빠짐
    assert to_topics(["R06", "R09"], None) == ["이 계정으로 처리한 사유와 거래 내용"]
    # 아무 기준이 없어도 기본 주제는 남음
    assert to_topics([], None) == ["거래 내용"]


def test_fill_restores_masked_names_for_client():
    """q3 결과를 읽다 발견: 회사에 보낼 문장에 '[거래처]'가 남아 있었음."""
    from masking import Masker
    masker = Masker(["(주)태광메카"], ["김민수"])   # 실제 거래처 목록처럼 (주) 포함
    entry = {"je_id": "JE1", "amount": 1000, "posting_date": "2025-03-06", "entry_date": "2025-03-06",
             "description": "(주)태광메카 구매 담당자 회식비 지원"}
    # AI가 가린 적요를 통째로 인용한 경우 → 원래 적요로
    q = Q.fill("{전표번호} 전표의 '[거래처] 구매 담당자 회식비 지원' 거래 내용을 알려 주세요.", entry, masker)
    assert "[거래처]" not in q and "(주)태광메카 구매 담당자 회식비 지원" in q
    # 일부만 인용해도 이름이 하나뿐이면 되돌림
    q = Q.fill("[거래처]와의 거래 조건을 알려 주세요.", entry, masker)
    assert "[거래처]" not in q


def test_unmask_leaves_token_when_ambiguous():
    """거래처가 둘이면 어느 이름인지 알 수 없으므로 바꾸지 않고 남긴다 (감사인이 직접 수정)."""
    from masking import Masker, unmask
    masker = Masker(["한빛", "태광"], [])
    text, left = unmask("[거래처] 관련 거래를 설명해 주세요.", "한빛 태광 공동 구매", masker)
    assert left == 1
