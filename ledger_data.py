"""
ledger_data.py — 회사에서 받은 자료(CSV)를 읽어 분석하기 좋은 형태로 바꾼다 [PY]

왜 따로 두나?
  완전성 대사, 선별 기준, 조서가 모두 같은 데이터를 쓴다. 읽는 방법(형 변환, 날짜 처리)을
  한곳에 두면 파일마다 다르게 읽어서 생기는 오류를 막을 수 있다.

두 가지 단위
  lines   : 분개 한 줄 = 한 행 (원본 그대로)
  entries : 전표 한 건 = 한 행 (선별 기준은 전표 단위로 판단)
"""

from pathlib import Path

import pandas as pd

import config

ROOT = Path(__file__).resolve().parent


def data_folder():
    """지금 쓰는 데이터 폴더. 스크립트의 --data 옵션이 config.DATA_DIR 를 바꾸면 그 폴더를 쓴다."""
    return ROOT / config.DATA_DIR

LEDGER_COLUMNS = ["je_id", "line_no", "posting_date", "entry_datetime", "preparer_id", "approver_id",
                  "source", "account_code", "account_name", "debit", "credit", "counterparty_id", "description"]


def load_lines(path=None):
    """분개장 원본. 문자열로 읽은 뒤 필요한 열만 형 변환한다 (계정코드 앞자리 0 보존 등)."""
    path = Path(path) if path else data_folder() / "ledger.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} 가 없습니다. python generate_ledger.py 를 먼저 실행하세요.")
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in LEDGER_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"분개장에 필요한 열이 없습니다: {missing}")
    df["line_no"] = df["line_no"].astype(int)
    df["debit"] = pd.to_numeric(df["debit"], errors="coerce")
    df["credit"] = pd.to_numeric(df["credit"], errors="coerce")
    df["posting_date"] = pd.to_datetime(df["posting_date"], errors="coerce").dt.date
    df["entry_datetime"] = pd.to_datetime(df["entry_datetime"], errors="coerce")
    return df


def load_trial_balance(path=None):
    path = Path(path) if path else data_folder() / "trial_balance.csv"
    df = pd.read_csv(path, dtype={"account_code": str}, encoding="utf-8-sig")
    return df


def load_users(path=None):
    path = Path(path) if path else data_folder() / "users.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df["leave_date"] = pd.to_datetime(df["leave_date"], errors="coerce").dt.date
    df["hire_date"] = pd.to_datetime(df["hire_date"], errors="coerce").dt.date
    return df


def load_counterparties(path=None):
    path = Path(path) if path else data_folder() / "counterparties.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df["registered_date"] = pd.to_datetime(df["registered_date"], errors="coerce").dt.date
    return df


def to_entries(lines):
    """분개 줄 → 전표 단위 요약. 금액은 차변 합계(= 대변 합계)로 본다."""
    g = lines.groupby("je_id", sort=False)
    entries = g.agg(
        posting_date=("posting_date", "first"),
        entry_datetime=("entry_datetime", "first"),
        preparer_id=("preparer_id", "first"),
        approver_id=("approver_id", "first"),
        source=("source", "first"),
        description=("description", "first"),
        amount=("debit", "sum"),
        line_count=("line_no", "count"),
    ).reset_index()
    # 계정·거래처 목록은 집합으로 (기준 판단에 쓰기 쉽게)
    entries["debit_accounts"] = g.apply(lambda x: frozenset(x.loc[x["debit"] > 0, "account_code"]),
                                        include_groups=False).values
    entries["credit_accounts"] = g.apply(lambda x: frozenset(x.loc[x["credit"] > 0, "account_code"]),
                                         include_groups=False).values
    entries["accounts"] = [d | c for d, c in zip(entries["debit_accounts"], entries["credit_accounts"])]
    entries["counterparty_id"] = g["counterparty_id"].agg(lambda s: next((v for v in s if v), "")).values
    entries["entry_date"] = entries["entry_datetime"].dt.date
    entries["in_fiscal_year"] = entries["posting_date"].between(config.FISCAL_YEAR_START, config.FISCAL_YEAR_END)
    return entries
