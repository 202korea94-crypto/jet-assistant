"""선별 기준 테스트 — 기준마다 '걸려야 하는 전표'와 '걸리면 안 되는 전표'를 함께 확인한다."""
from datetime import date, datetime

import pytest

import config
import jet_rules as R
from tests.helpers import make_entries, expense


def hits(fn, *entries):
    return fn(make_entries(list(entries)))


def with_background(*entries):
    """평범한 전표 10건을 같이 넣는다. 전표가 몇 건뿐이면 모든 입력자가 'R07 입력이 드문 사용자'가 되기 때문."""
    background = [expense(f"BG{i}", preparer=p) for i in range(10) for p in ("U01", "U02")]
    return make_entries(list(entries) + background)


def test_plain_expense_hits_no_scored_rule():
    result, _ = R.apply_rules(with_background(expense("JE1")))
    row = result.set_index("je_id").loc["JE1"]
    assert row["score"] == 0 and not row["selected"] and not row["reference"]


def test_r01_entered_after_year_end():
    late = expense("JE1", posting=date(2025, 12, 31), entered=datetime(2026, 1, 15, 10, 0))
    normal = expense("JE2", posting=date(2025, 12, 31), entered=datetime(2025, 12, 31, 10, 0))
    assert hits(R.r01_after_year_end, late, normal) == {"JE1"}


def test_r02_weekend_manual_only():
    sat = datetime(2025, 3, 15, 15, 0)                          # 토요일
    assert hits(R.r02_weekend_holiday,
                expense("JE1", posting=date(2025, 3, 15), entered=sat),
                expense("JE2", posting=date(2025, 3, 15), entered=sat, source="자동")) == {"JE1"}


def test_r02_holiday():
    assert hits(R.r02_weekend_holiday,
                expense("JE1", posting=date(2025, 10, 6), entered=datetime(2025, 10, 6, 11, 0))) == {"JE1"}


def test_r03_late_night_manual_only():
    night = datetime(2025, 8, 22, 2, 13)
    assert hits(R.r03_late_night,
                expense("JE1", entered=night),
                expense("JE2", entered=datetime(2025, 8, 22, 23, 50), source="자동"),
                expense("JE3", entered=datetime(2025, 8, 22, 21, 59))) == {"JE1"}


@pytest.mark.parametrize("amount, hit", [(30_000_000, True), (9_000_000, False), (30_000_010, False)])
def test_r04_round_amount(amount, hit):
    assert hits(R.r04_round_amount, expense("JE1", amount=amount)) == ({"JE1"} if hit else set())


def test_r05_self_approval_and_missing_approval():
    assert hits(R.r05_self_or_no_approval,
                expense("JE1", preparer="U02", approver="U02"),
                expense("JE2", approver=""),
                expense("JE3"),
                expense("JE4", approver="", source="자동")) == {"JE1", "JE2"}


def test_r06_revenue_with_unusual_counter_account():
    odd = dict(je="JE1", lines=[("134", 70_000_000, 0), ("404", 0, 70_000_000)])
    normal = dict(je="JE2", lines=[("108", 11_000_000, 0), ("404", 0, 10_000_000), ("255", 0, 1_000_000)])
    assert hits(R.r06_unusual_revenue_pair, odd, normal) == {"JE1"}


def test_r07_rare_user():
    many = [expense(f"JE{i}", preparer="U01") for i in range(10)]
    assert hits(R.r07_rare_user, *many, expense("JE99", preparer="U10")) == {"JE99"}


def test_r08_over_performance_materiality():
    big = config.PERFORMANCE_MATERIALITY + 10
    assert hits(R.r08_over_performance_materiality, expense("JE1", amount=big), expense("JE2")) == {"JE1"}


@pytest.mark.parametrize("text, hit", [("", True), ("정리", True), ("업무 택시비", False)])
def test_r09_short_description(text, hit):
    assert hits(R.r09_short_description, expense("JE1", desc=text)) == ({"JE1"} if hit else set())


def test_r10_year_end_sale_reversed_in_next_year():
    sale = dict(je="JE1", posting=date(2025, 12, 30), cp="C005",
                lines=[("108", 418_000_000, 0), ("404", 0, 380_000_000), ("255", 0, 38_000_000)])
    reversal = dict(je="JE2", posting=date(2026, 1, 5), entered=datetime(2026, 1, 5, 10, 0), cp="C005",
                    lines=[("404", 380_000_000, 0), ("255", 38_000_000, 0), ("108", 0, 418_000_000)])
    other = dict(je="JE3", posting=date(2025, 12, 30), cp="C001",
                 lines=[("108", 418_000_000, 0), ("404", 0, 380_000_000), ("255", 0, 38_000_000)])
    assert R.r10_period_end_reversal(make_entries([sale, reversal, other])) == {"JE1", "JE2"}


def test_r10_reversal_entry_appears_in_result_as_subsequent_period():
    sale = dict(je="JE1", posting=date(2025, 12, 30), cp="C005",
                lines=[("108", 100_000_000, 0), ("404", 0, 100_000_000)])
    reversal = dict(je="JE2", posting=date(2026, 1, 5), entered=datetime(2026, 1, 5, 10, 0), cp="C005",
                    lines=[("404", 100_000_000, 0), ("108", 0, 100_000_000)])
    result, _ = R.apply_rules(make_entries([sale, reversal]))
    row = result.set_index("je_id").loc["JE2"]
    assert row["population"].startswith("후속기간") and row["selected"]


def test_r11_backdated_but_not_closing_entries():
    back = expense("JE1", posting=date(2025, 9, 30), entered=datetime(2025, 11, 20, 10, 0))
    closing = expense("JE2", posting=date(2025, 12, 31), entered=datetime(2026, 2, 5, 10, 0))
    assert hits(R.r11_backdated, back, closing) == {"JE1"}


def test_r12_period_end_large_pl_entry():
    big_sale = dict(je="JE1", posting=date(2025, 12, 31),
                    lines=[("108", 260_000_000, 0), ("404", 0, 260_000_000)])
    big_bs = dict(je="JE2", posting=date(2025, 12, 31), lines=[("114", 260_000_000, 0), ("103", 0, 260_000_000)])
    assert hits(R.r12_period_end_large, big_sale, big_bs) == {"JE1"}


@pytest.mark.parametrize("amount, hit", [(99_500_000, True), (100_000_000, True), (94_000_000, False),
                                         (100_000_010, False), (980_000_000, True)])
def test_r13_just_below_approval_limit(amount, hit):
    assert hits(R.r13_just_below_limit, expense("JE1", amount=amount)) == ({"JE1"} if hit else set())


def test_r14_duplicate_manual_entries():
    a = expense("JE1", amount=7_350_000, posting=date(2025, 7, 9))
    b = expense("JE2", amount=7_350_000, posting=date(2025, 7, 9))
    c = expense("JE3", amount=7_350_000, posting=date(2025, 7, 10))
    assert hits(R.r14_duplicates, a, b, c) == {"JE1", "JE2"}


@pytest.mark.parametrize("amount, hit", [(9_999_990, True), (33_333_330, True), (12_345_670, False), (5_000_000, False)])
def test_r15_repeated_digits(amount, hit):
    assert hits(R.r15_repeated_digits, expense("JE1", amount=amount)) == ({"JE1"} if hit else set())


def test_r19_and_r20_account_lists():
    susp = dict(je="JE1", lines=[("960", 6_000_000, 0), ("253", 0, 6_000_000)])
    est = dict(je="JE2", lines=[("835", 45_000_000, 0), ("109", 0, 45_000_000)])
    entries = make_entries([susp, est, expense("JE3")])
    assert R.r19_suspense_accounts(entries) == {"JE1"}
    assert R.r20_estimate_accounts(entries) == {"JE2"}


def test_standalone_rule_selects_even_with_low_score():
    # 중복 전표(R14, 가중치 2)는 단독 기준이라 점수가 3 미만이어도 선별
    a = expense("JE1", amount=7_350_000)
    b = expense("JE2", amount=7_350_000)
    result, _ = R.apply_rules(with_background(a, b))
    picked = result[result["je_id"].isin(["JE1", "JE2"])]
    assert picked["selected"].all()
    assert (picked["selection_reason"] == "단독 기준 R14").all()


def test_weak_single_rule_goes_to_reference_list_not_dropped():
    # 라운드 금액(R04, 가중치 1) 하나만 → 선별은 안 되지만 참고 목록에 남는다
    result, _ = R.apply_rules(with_background(expense("JE1", amount=30_000_000)))
    row = result.set_index("je_id").loc["JE1"]
    assert not row["selected"] and row["reference"]


def test_same_input_same_result():
    # 재수행 가능성: 같은 입력이면 같은 결과
    data = [expense("JE1", amount=30_000_000), expense("JE2", approver=""), expense("JE3")]
    r1, _ = R.apply_rules(make_entries(data))
    r2, _ = R.apply_rules(make_entries(data))
    assert r1[["je_id", "score", "selected"]].equals(r2[["je_id", "score", "selected"]])


# ===== 2차 기준: 사용자·거래처 목록, 벤포드 =====
import pandas as pd


def users_df():
    rows = [("U01", "회계 담당", "입력", "2019-03-02", ""), ("U05", "회계팀장", "입력·승인", "2015-02-02", ""),
            ("U07", "CFO", "입력·승인", "2016-04-01", ""), ("U09", "회계 담당", "입력", "2017-03-02", "2025-06-30")]
    df = pd.DataFrame(rows, columns=["user_id", "position", "role", "hire_date", "leave_date"])
    df["hire_date"] = pd.to_datetime(df["hire_date"]).dt.date
    df["leave_date"] = pd.to_datetime(df["leave_date"], errors="coerce").dt.date
    return df


def counterparties_df():
    rows = [("C001", "N", "2016-03-10"), ("C016", "Y", "2015-01-05"), ("S010", "N", "2025-12-20")]
    df = pd.DataFrame(rows, columns=["counterparty_id", "related_party", "registered_date"])
    df["registered_date"] = pd.to_datetime(df["registered_date"]).dt.date
    return df


def test_r16_departed_unknown_and_unauthorized_approver():
    e = make_entries([
        expense("JE1", preparer="U09", entered=datetime(2025, 8, 14, 10, 0)),   # 퇴사 후 입력
        expense("JE2", preparer="U09", entered=datetime(2025, 5, 14, 10, 0)),   # 퇴사 전 — 정상
        expense("JE3", preparer="U99"),                                          # 목록에 없는 ID
        expense("JE4", preparer="U01", approver="U01"),                          # 승인 권한 없음
        expense("JE5"),
    ])
    assert R.r16_unauthorized_user(e, users_df()) == {"JE1", "JE3", "JE4"}


def test_r17_executive_entry():
    e = make_entries([expense("JE1", preparer="U07"), expense("JE2", preparer="U05")])
    assert R.r17_executive_entry(e, users_df()) == {"JE1"}


def test_r21_related_party():
    e = make_entries([expense("JE1", cp="C016"), expense("JE2", cp="C001"), expense("JE3")])
    assert R.r21_related_party(e, counterparties_df()) == {"JE1"}


def test_r22_new_counterparty_large():
    e = make_entries([
        expense("JE1", cp="S010", amount=95_000_000, posting=date(2025, 12, 22)),   # 등록 2일 후 고액
        expense("JE2", cp="S010", amount=1_000_000, posting=date(2025, 12, 22)),    # 소액
        expense("JE3", cp="C001", amount=95_000_000, posting=date(2025, 12, 22)),   # 오래된 거래처
    ])
    assert R.r22_new_counterparty_large(e, counterparties_df()) == {"JE1"}


def test_benford_finds_planted_digit_and_ignores_natural_data():
    import math, random
    rng = random.Random(1)
    natural = [int(math.exp(rng.uniform(math.log(1e5), math.log(1e7)))) for _ in range(400)]
    entries = [dict(je=f"N{i}", lines=[("820", a, 0), ("253", 0, a)]) for i, a in enumerate(natural)]
    from tests.helpers import make_lines
    assert R.benford_findings(make_lines(entries)).query("account_code == '820'").empty

    planted = [dict(je=f"P{i}", lines=[("820", 9_100_000 + i * 10_000, 0), ("253", 0, 9_100_000 + i * 10_000)])
               for i in range(60)]
    lines_bad = make_lines(entries + planted)
    findings = R.benford_findings(lines_bad)
    row = findings[findings["account_code"] == "820"]
    assert list(row["digit"]) == [9]
    assert {f"P{i}" for i in range(60)} <= R.r23_benford(lines_bad, findings)


def test_small_account_not_analyzed():
    from tests.helpers import make_lines
    few = [dict(je=f"P{i}", lines=[("820", 9_500_000, 0), ("253", 0, 9_500_000)]) for i in range(10)]
    assert R.benford_findings(make_lines(few)).empty        # 50줄 미만은 분석하지 않음


def test_missing_reference_data_marks_rules_not_applied():
    result, info = R.apply_rules(with_background(expense("JE1")))
    assert set(info["not_applied"]) == {"R16", "R17", "R21", "R22", "R23"}
