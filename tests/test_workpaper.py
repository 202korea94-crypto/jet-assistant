"""감사조서·검토 화면용 표 테스트 (AI 호출 없음, 작은 표를 손으로 만듦)."""
import pandas as pd

import review_view as V
from masking import Masker
from workpaper import build_workbook


def _result():
    return pd.DataFrame({
        "je_id": ["JE1", "JE2"], "posting_date": ["2025-03-06", "2025-12-31"],
        "entry_datetime": ["2025-03-06 14:10", "2026-01-20 23:10"], "preparer_id": ["U01", "U07"],
        "approver_id": ["U05", "U07"], "source": ["수기", "수기"], "amount": [1_628_000, 500_000_000],
        "description": ["(주)태광메카 구매 담당자 회식비 지원", "12월 매출 조정"],
        "rules": [[], ["R01", "R05"]], "score": [0, 5], "selected": [False, True],
        "selection_reason": ["", "단독 기준 R05 + 점수 5점"], "reference": [False, False],
    })


def _inquiries():
    return pd.DataFrame({
        "je_id": ["JE1", "JE2"], "criteria": ["", "결산일 이후 입력 / 입력자=승인자 또는 미승인"],
        "narrative_category": ["계정 불일치", ""],
        "topics": ["이 계정으로 처리한 사유와 거래 내용", "입력·처리 시점과 그 시점에 처리한 사유"],
        "status": ["초안", "직접 작성 필요"],
        "question_filled": ["JE1 전표의 '[거래처] 구매 담당자 회식비 지원' 내용을 알려 주세요.", ""],
        "requested_evidence": ["거래명세서", ""], "check_note": ["", "기준 누락"],
    })


def _narrative():
    return pd.DataFrame({
        "je_id": ["JE1"], "description": ["(주)태광메카 구매 담당자 회식비 지원"], "status": ["유효"],
        "category": ["계정 불일치"], "quote": ["[거래처] 구매 담당자 회식비 지원"], "expected_account": ["접대비"],
        "reason": ["거래처 회식비인데 복리후생비"], "confidence": ["medium"], "check_note": [""],
    })


def _table():
    return V.inquiry_table(_inquiries(), _narrative(), _result(), Masker(["(주)태광메카"], []))


def test_inquiry_table_puts_reason_and_question_on_one_row():
    t = _table().set_index("전표번호")
    # 감사인 전용: 왜 물었나 (AI 판단 이유는 적요 검토 파일에서 붙음)
    assert t.at["JE1", "AI 판단 이유"] == "거래처 회식비인데 복리후생비"
    assert t.at["JE1", "선별 사유"] == "AI 적요 의심만"
    assert t.at["JE2", "선별 사유"] == "단독 기준 R05 + 점수 5점"
    # 회사 발송: 가린 이름은 되돌리고, 검증 실패는 직접 작성 표시
    assert "(주)태광메카" in t.at["JE1", "회사 발송 문안"] and "[거래처]" not in t.at["JE1", "회사 발송 문안"]
    assert t.at["JE2", "회사 발송 문안"].startswith("[직접 작성 필요")


def test_columns_are_grouped_in_order():
    """화면·조서 모두 '왜 → 무엇을 보내나 → 판단' 순서로 읽히게."""
    cols = list(_table().columns)
    last_auditor = max(cols.index(c) for c in V.AUDITOR_ONLY_COLS)
    first_client = min(cols.index(c) for c in V.CLIENT_COLS)
    first_input = min(cols.index(c) for c in V.AUDITOR_INPUT_COLS)
    assert last_auditor < first_client < first_input


def test_client_export_has_no_auditor_only_columns():
    t = _table()
    t.loc[t["전표번호"] == "JE2", "검토 결과"] = "보류"
    t.loc[t["전표번호"] == "JE1", "검토 결과"] = "수정 후 발송"
    t.loc[t["전표번호"] == "JE1", "수정 문안"] = "수정한 문장"
    out = V.client_export(t)
    assert list(out.columns) == ["전표번호"] + V.CLIENT_COLS
    assert list(out["전표번호"]) == ["JE1"]                  # 보류는 빠짐
    assert out.at[0, "회사 발송 문안"] == "수정한 문장"     # 수정 문안 우선
    text = out.to_csv()
    for word in ("결산일 이후", "입력자=승인자", "계정 불일치", "복리후생비"):
        assert word not in text


def test_missing_ai_results_show_no_data():
    t = V.inquiry_table(None, None, _result())
    assert V.NO_DATA in t.iloc[0, 0]
    assert V.NO_DATA in V.narrative_table(None, _result()).iloc[0, 0]


def test_workbook_stops_after_reconcile_failure():
    inputs = {"data_dir": "test", "reconcile": {"status": "FAIL", "checks": [
                  {"code": "C1", "name": "차대 일치", "result": "FAIL", "detail": "차이 1원"}]},
              "narrative_prompt": "n3", "inquiry_prompt": "q3",
              "result": None, "info": None, "narrative": None, "inquiries": None, "masker": None}
    wb = build_workbook(inputs)
    assert wb.sheetnames == ["0 읽는 법", "1 개요", "2 완전성 대사"]


def test_unreviewed_or_unfixed_drafts_are_not_exported():
    """감사인이 검토하지 않은 문안, '[직접 작성 필요]'를 고치지 않은 문안은 회사로 나가지 않는다."""
    t = _table()
    assert V.client_export(t).empty                          # 둘 다 미검토
    t["검토 결과"] = "발송"
    out = V.client_export(t)
    assert list(out["전표번호"]) == ["JE1"]                  # JE2 는 직접 작성 필요인데 수정 안 함
    t.loc[t["전표번호"] == "JE2", "수정 문안"] = "직접 쓴 질문"
    assert list(V.client_export(t)["전표번호"]) == ["JE2", "JE1"]     # 우선순위 순서 (JE2 통제 우회·유용 의심)


def test_decisions_round_trip(tmp_path, monkeypatch):
    """화면에서 저장한 입력이 조서 노란 칸으로 들어간다."""
    import narrative_review
    monkeypatch.setattr(narrative_review, "OUTPUT", tmp_path)
    V.save_decision("JE1", {"검토 결과": "발송", "검토자": "김감사"})
    V.save_decision("JE1", {"검토 결과": "보류", "검토자": "김감사"})     # 같은 전표 → 덮어씀
    d = V.load_decisions()
    assert len(d) == 1 and d.at[0, "검토 결과"] == "보류"
    t = V.apply_decisions(_table(), d).set_index("전표번호")
    assert t.at["JE1", "검토 결과"] == "보류" and t.at["JE2", "검토 결과"] == ""


def test_must_check_reason():
    """통제 우회·유용 근거 = 경영진 통제 무시·권한 관련 기준 또는 AI 사적 사용 의심 (config.MUST_CHECK_*)."""
    assert V.must_check_reason(["R04", "R17"]) == "임원 직접 입력"
    assert V.must_check_reason(["R04"]) == ""
    assert V.must_check_reason([], "사적 사용 의심") == "AI: 사적 사용 의심"
    assert V.must_check_reason([], "계정 불일치") == ""
    t = _table().set_index("전표번호")
    assert t.at["JE2", V.REASON_COL] == "입력자=승인자 또는 미승인"
    assert t.at["JE2", V.RISK_COL] == V.OVERRIDE
    assert t.at["JE1", V.RISK_COL] == V.NARR          # 기준 없음 + AI 계정 불일치


def test_priority_order_must_check_before_score():
    """통제 우회·유용 의심(3점)이 이상 패턴 고점수(8점)보다 먼저 온다."""
    df = pd.DataFrame({"전표번호": ["A", "B", "C"], V.RISK_COL: [V.PATTERN, V.OVERRIDE, V.PATTERN],
                       "점수": [8, 3, 5], "금액": [1, 1, 100]})
    assert list(V.priority_sort(df)["전표번호"]) == ["B", "A", "C"]
    assert list(_table()["전표번호"]) == ["JE2", "JE1"]          # JE2 는 입력자=승인자 → 먼저


def test_entry_detail_shows_people_and_rule_meaning():
    """전표 상세: 분개 줄, 기준의 뜻, 위험 종류, 입력자·승인자(퇴사 후 처리 경고)."""
    result = _result().assign(population="당기", posting_date=["2025-03-06", "2025-12-31"])
    result.loc[1, "rules"] = ["R16"]                       # JE2: 권한 없는 ID
    result.loc[1, ["preparer_id", "approver_id"]] = ["U09", "U05"]
    lines = pd.DataFrame({"je_id": ["JE2", "JE2"], "account_code": ["831", "253"],
                          "account_name": ["지급수수료", "미지급금"], "debit": [5, 0], "credit": [0, 5],
                          "counterparty_id": ["C1", ""]})
    users = pd.DataFrame({"user_id": ["U09", "U05"], "name": ["오퇴사", "정팀장"], "position": ["회계 담당", "회계팀장"],
                          "role": ["입력", "입력·승인"], "hire_date": [None, None],
                          "leave_date": [pd.Timestamp("2025-06-30"), pd.NaT]})
    cps = pd.DataFrame({"counterparty_id": ["C1"], "name": ["(주)가나"]})
    inputs = {"result": result, "lines": lines, "users": users, "counterparties": cps, "narrative": None}
    d = V.entry_detail("JE2", inputs)
    assert d["risk"] == V.OVERRIDE and d["reason"] == "퇴사자·권한 없는 ID"
    assert list(d["journal"]["거래처"]) == ["(주)가나", ""]
    assert d["rules"].at[0, "뜻"].startswith("퇴사자 ID")
    preparer, approver = d["people"]
    assert preparer["이름"] == "오퇴사" and "퇴사일(2025-06-30) 이후" in preparer["주의"]
    assert approver["역할"] == "승인자" and approver["주의"] == ""
