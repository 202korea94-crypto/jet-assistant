"""테스트용 작은 분개장을 손으로 만드는 도구. 가상 데이터 생성기와 독립적으로 규칙을 확인하기 위해 쓴다."""
from datetime import date, datetime

import pandas as pd

from ledger_data import to_entries


def make_lines(entries):
    """entries: [dict(je, posting, entered, preparer, approver, source, desc, cp, lines=[(code, dr, cr)])]"""
    rows = []
    for e in entries:
        for n, (code, dr, cr) in enumerate(e["lines"], 1):
            rows.append({
                "je_id": e["je"], "line_no": n, "posting_date": e.get("posting", date(2025, 6, 10)),
                "entry_datetime": pd.Timestamp(e.get("entered", datetime(2025, 6, 10, 10, 0))),
                "preparer_id": e.get("preparer", "U01"), "approver_id": e.get("approver", "U05"),
                "source": e.get("source", "수기"), "account_code": code, "account_name": code,
                "debit": dr, "credit": cr, "counterparty_id": e.get("cp", ""),
                "description": e.get("desc", "사무용품 구입"),
            })
    return pd.DataFrame(rows)


def make_entries(entries):
    return to_entries(make_lines(entries))


def expense(je, amount=1_234_560, **kw):
    """평범한 경비 전표 (기본값은 어떤 기준에도 걸리지 않게)."""
    return dict(je=je, lines=[("830", amount, 0), ("253", 0, amount)], **kw)
