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
    assert wb.sheetnames == ["1 개요", "2 완전성 대사"]
