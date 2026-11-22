"""완전성 대사 테스트 — 맞는 자료는 PASS, 하나라도 어긋나면 FAIL."""
import pandas as pd

from integrity import reconcile
from tests.helpers import make_lines, expense


def tb_from(lines, opening=None):
    opening = opening or {}
    rows = []
    for code in sorted(set(lines["account_code"]) | set(opening)):
        part = lines[lines["account_code"] == code]
        o = opening.get(code, 0)
        dr, cr = int(part["debit"].sum()), int(part["credit"].sum())
        rows.append({"account_code": code, "opening": o, "debit": dr, "credit": cr, "closing": o + dr - cr})
    return pd.DataFrame(rows)


def test_clean_data_passes():
    lines = make_lines([expense("JE000001"), expense("JE000002")])
    report = reconcile(lines, tb_from(lines))
    assert report["status"] == "PASS"


def test_unbalanced_entry_fails():
    lines = make_lines([dict(je="JE000001", lines=[("830", 100, 0), ("253", 0, 90)])])
    assert reconcile(lines, tb_from(lines))["status"] == "FAIL"


def test_missing_lines_vs_trial_balance_fails():
    # 분개장 일부가 빠진 채로 받은 경우: 시산표와 합계가 맞지 않아야 한다
    full = make_lines([expense("JE000001"), expense("JE000002")])
    tb = tb_from(full)
    partial = full[full["je_id"] == "JE000001"]
    report = reconcile(partial, tb)
    assert report["status"] == "FAIL"
    assert any(c["code"] == "C4" and c["result"] == "FAIL" for c in report["checks"])


def test_unknown_account_fails():
    lines = make_lines([expense("JE000001")])
    tb = tb_from(lines)
    tb = tb[tb["account_code"] != "830"]
    assert reconcile(lines, tb)["status"] == "FAIL"


def test_number_gap_is_warning_not_fail():
    lines = make_lines([expense("JE000001"), expense("JE000003")])
    report = reconcile(lines, tb_from(lines))
    assert report["status"] == "PASS"
    assert any(c["code"] == "C7" and c["result"] == "WARN" for c in report["checks"])
