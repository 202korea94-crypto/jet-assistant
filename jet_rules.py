"""
jet_rules.py — 전표 선별 기준과 위험 점수 [PY 전용, LLM 사용 없음]

원칙
  - 같은 데이터·같은 설정(config.py)·같은 규칙 버전이면 항상 같은 결과 (감사 재수행 가능성)
  - 기준마다 함수 하나. 각 함수는 "걸린 전표번호 집합"을 돌려준다 → 테스트하기 쉽고, 조서에 기준별 건수를 그대로 남길 수 있다
  - 판단 기준값(중요성, 한도, 계정 분류)은 전부 config.py 에서 가져온다. 여기에는 숫자를 직접 쓰지 않는다

모집단
  당기(전기일 2025년) 전표. 단, R10(기초 역분개)은 후속기간 전표도 함께 본다.

외부 자료가 필요한 기준
  R16·R17 은 사용자 목록, R21·R22 는 거래처 목록, R23 은 분개 줄 전체가 필요하다.
  자료가 없으면 그 기준은 '미적용'으로 기록하고 건너뛴다 (없는 자료로 판단하지 않음).
"""

from datetime import timedelta

import numpy as np
import pandas as pd

import config

RULES_VERSION = "j2"

RULE_NAMES = {
    "R01": "결산일 이후 입력", "R02": "주말·공휴일 입력", "R03": "심야 입력", "R04": "라운드 금액",
    "R05": "입력자=승인자 또는 미승인", "R06": "드문 계정 조합(매출)", "R07": "입력이 드문 사용자",
    "R08": "수행중요성 초과", "R09": "적요 없음·짧음", "R10": "기말 매출 후 기초 역분개",
    "R11": "소급 입력", "R12": "기말 집중 고액", "R13": "승인 한도 바로 아래", "R14": "중복 전표",
    "R15": "끝자리 반복 금액", "R16": "퇴사자·권한 없는 ID", "R17": "임원 직접 입력",
    "R18": "수기 전표", "R19": "가계정·잡계정", "R20": "추정 계정 조정",
    "R21": "특수관계자 거래", "R22": "신규 거래처 고액", "R23": "벤포드 이탈 계정",
}

MANUAL = "수기"


def _ids(df):
    return set(df["je_id"])


def _flag(series, fn):
    """series 의 각 값에 fn 을 적용한 참/거짓 목록.
    .map() 결과를 그대로 쓰면, 대상이 0건일 때 pandas 가 빈 목록을 '열 이름 목록'으로 오해해 오류가 난다.
    그래서 항상 bool 로 바꿔 '행 고르기' 조건임을 분명히 한다."""
    return series.map(fn).astype(bool)


# ===== A. 시점 =====
def r01_after_year_end(e):
    """전기일은 당기인데 결산일 이후에 입력 (결산 조정 포함 — 정상 결산 전표도 걸리므로 다른 기준과 함께 본다)."""
    return _ids(e[(e["posting_date"] <= config.FISCAL_YEAR_END) & (e["entry_date"] > config.FISCAL_YEAR_END)])


def r02_weekend_holiday(e):
    """주말·공휴일 입력. 시스템 자동 전표(매일 밤 일괄 반영)는 사람의 입력이 아니므로 제외."""
    day = e["entry_date"]
    off = _flag(day, lambda d: d.weekday() >= 5 or d in config.HOLIDAYS)
    return _ids(e[off & (e["source"] == MANUAL)])


def r03_late_night(e):
    """심야 입력 (수기만 — 자동 일괄 반영 시각은 사람의 근무 시간이 아님)."""
    hour = e["entry_datetime"].dt.hour
    night = (hour >= config.LATE_NIGHT_START) | (hour < config.LATE_NIGHT_END)
    return _ids(e[night & (e["source"] == MANUAL)])


def r10_period_end_reversal(e_all):
    """당기 마지막 달 매출이 후속기간에 같은 거래처·같은 금액으로 취소된 경우. 원 전표와 취소 전표 둘 다 표시."""
    fye = config.FISCAL_YEAR_END
    sales = e_all[_flag(e_all["credit_accounts"], lambda a: a & config.REVENUE_ACCOUNTS)
                  & (e_all["posting_date"] > fye - timedelta(days=31)) & (e_all["posting_date"] <= fye)]
    reversals = e_all[_flag(e_all["debit_accounts"], lambda a: a & config.REVENUE_ACCOUNTS)
                      & (e_all["posting_date"] > fye) & (e_all["posting_date"] <= fye + timedelta(days=60))]
    hits = set()
    for _, r in reversals.iterrows():
        match = sales[(sales["counterparty_id"] == r["counterparty_id"]) & (sales["amount"] == r["amount"])]
        if not match.empty:
            hits |= _ids(match) | {r["je_id"]}
    return hits


def r11_backdated(e):
    """전기일보다 한참 늦게 입력 (결산 조정은 R01이 따로 보므로, 결산일 이후 입력분은 제외)."""
    lag = (pd.to_datetime(e["entry_date"]) - pd.to_datetime(e["posting_date"])).dt.days
    return _ids(e[(lag >= config.BACKDATE_DAYS) & (e["entry_date"] <= config.FISCAL_YEAR_END)])


def r12_period_end_large(e):
    """기말 마지막 N일에 전기된 고액 손익 전표 (수익·비용 계정 사용)."""
    fye = config.FISCAL_YEAR_END
    near = e["posting_date"] > fye - timedelta(days=config.PERIOD_END_DAYS)
    pl = _flag(e["accounts"], lambda a: any(code[0] in "4589" for code in a))   # 4·5·8·9로 시작 = 손익 계정
    return _ids(e[near & pl & (e["amount"] >= config.PERIOD_END_MIN_AMOUNT)])


# ===== B. 금액 =====
def r04_round_amount(e):
    a = e["amount"]
    return _ids(e[(a >= config.ROUND_AMOUNT_MIN) & (a % config.ROUND_AMOUNT_UNIT == 0)])


def r08_over_performance_materiality(e):
    return _ids(e[e["amount"] > config.PERFORMANCE_MATERIALITY])


def r13_just_below_limit(e):
    """수기 전표 금액이 승인 한도의 95% 이상 ~ 한도 이하."""
    hits = set()
    manual = e[e["source"] == MANUAL]
    for limit in config.APPROVAL_LIMITS.values():
        if limit is None:
            continue
        low = limit * (1 - config.JUST_BELOW_LIMIT_RATIO)
        hits |= _ids(manual[(manual["amount"] >= low) & (manual["amount"] <= limit)])
    return hits


def r14_duplicates(e):
    """같은 전기일·같은 계정 조합·같은 금액 전표가 2건 이상 (수기 — 자동 전표는 시스템이 건별로 만든다)."""
    manual = e[e["source"] == MANUAL].copy()
    manual["key"] = list(zip(manual["posting_date"], [tuple(sorted(a)) for a in manual["accounts"]], manual["amount"]))
    dup = manual[manual.duplicated("key", keep=False)]
    return _ids(dup)


def r15_repeated_digits(e):
    """끝의 0을 뗀 금액의 마지막 5자리가 모두 같은 숫자 (예: 9,999,990 → 999999, 33,333,330 → 3333333)."""
    def repeated(amount):
        s = str(int(amount)).rstrip("0")
        return len(s) >= 5 and len(set(s[-5:])) == 1
    return _ids(e[_flag(e["amount"], repeated)])


# ===== C. 사용자·통제 =====
def r05_self_or_no_approval(e):
    manual = e[e["source"] == MANUAL]
    return _ids(manual[(manual["approver_id"] == "") | (manual["approver_id"] == manual["preparer_id"])])


def r07_rare_user(e):
    """연간 수기 전표 입력이 N건 이하인 사용자의 전표."""
    manual = e[e["source"] == MANUAL]
    counts = manual["preparer_id"].value_counts()
    rare = set(counts[counts <= config.RARE_USER_MAX_ENTRIES].index)
    return _ids(manual[manual["preparer_id"].isin(rare)])


def r18_manual(e):
    return _ids(e[e["source"] == MANUAL])


def r16_unauthorized_user(e, users):
    """입력자·승인자가 (1) 사용자 목록에 없거나 (2) 입사 전·퇴사 후에 입력했거나 (3) 승인 권한 없이 승인한 경우."""
    u = users.set_index("user_id")
    hits = set()
    for _, row in e.iterrows():
        for role, uid in (("입력", row["preparer_id"]), ("승인", row["approver_id"])):
            if not uid:
                continue
            if uid not in u.index:
                hits.add(row["je_id"])
                continue
            info = u.loc[uid]
            day = row["entry_date"]
            if (pd.notna(info["leave_date"]) and day > info["leave_date"]) or \
               (pd.notna(info["hire_date"]) and day < info["hire_date"]):
                hits.add(row["je_id"])
            if role == "승인" and config.APPROVER_ROLE_KEYWORD not in info["role"]:
                hits.add(row["je_id"])
    return hits


def r17_executive_entry(e, users):
    """경영진(재무 책임자)이 직접 입력한 전표 — 경영진의 통제 무시 위험(KSA 240)의 핵심."""
    execs = set(users.loc[users["position"].isin(config.EXECUTIVE_POSITIONS), "user_id"])
    return _ids(e[e["preparer_id"].isin(execs)])


# ===== D. 계정·거래 성격 =====
def r06_unusual_revenue_pair(e):
    """매출 계정이 대변인데, 상대 차변 계정이 정상 목록(외상매출금·예금·현금)에 없는 경우."""
    rev = e[_flag(e["credit_accounts"], lambda a: a & config.REVENUE_ACCOUNTS)]
    odd = rev[_flag(rev["debit_accounts"], lambda a: not a <= config.NORMAL_REVENUE_COUNTER_ACCOUNTS)]
    return _ids(odd)


def r09_short_description(e):
    return _ids(e[e["description"].str.strip().str.len() <= 3])


def r19_suspense_accounts(e):
    return _ids(e[_flag(e["accounts"], lambda a: a & config.SUSPENSE_ACCOUNTS)])


def r20_estimate_accounts(e):
    return _ids(e[_flag(e["accounts"], lambda a: a & config.ESTIMATE_ACCOUNTS)])


def r21_related_party(e, counterparties):
    related = set(counterparties.loc[counterparties["related_party"] == "Y", "counterparty_id"])
    return _ids(e[e["counterparty_id"].isin(related)])


def r22_new_counterparty_large(e, counterparties):
    """거래처 등록 후 N일 이내의 고액 거래 (가공 거래처 위험)."""
    reg = counterparties.set_index("counterparty_id")["registered_date"]
    hits = set()
    for _, row in e[e["counterparty_id"] != ""].iterrows():
        registered = reg.get(row["counterparty_id"])
        if registered is None or pd.isna(registered):
            continue
        age = (row["posting_date"] - registered).days
        if 0 <= age <= config.NEW_COUNTERPARTY_DAYS and row["amount"] >= config.NEW_COUNTERPARTY_MIN_AMOUNT:
            hits.add(row["je_id"])
    return hits


# ===== E. 모집단 분석 =====
BENFORD = np.log10(1 + 1 / np.arange(1, 10))     # 첫 자리 1~9 의 기대 비율


def benford_findings(lines):
    """계정별 첫 자리 숫자 분포를 벤포드 법칙과 비교해, 기대보다 유의하게 많이 나온 (계정, 숫자)를 찾는다.

    Z = (|관측 비율 − 기대 비율| − 1/(2n)) / √(기대 × (1 − 기대) / n)   (Nigrini 의 첫 자리 검정)
    계정 전체 MAD 가 기준(0.015)을 넘는 계정에서만 숫자별 Z 검정을 본다.
    반환: DataFrame [account_code, account_name, lines, mad, digit, observed, expected, z]
    """
    amount = lines["debit"].where(lines["debit"] > 0, lines["credit"])
    data = lines.assign(amount=amount)
    data = data[data["amount"] >= 10]
    data = data.assign(first=data["amount"].astype("int64").astype(str).str[0].astype(int))
    rows = []
    for code, g in data.groupby("account_code"):
        n = len(g)
        if n < config.BENFORD_MIN_LINES:
            continue
        observed = g["first"].value_counts(normalize=True).reindex(range(1, 10), fill_value=0).to_numpy()
        mad = float(np.abs(observed - BENFORD).mean())
        if mad <= config.BENFORD_MAD:
            continue                 # 계정 전체로는 벤포드에 가까움 → 개별 숫자의 작은 차이는 보지 않음
        z = (np.abs(observed - BENFORD) - 1 / (2 * n)) / np.sqrt(BENFORD * (1 - BENFORD) / n)
        for k in range(9):
            if observed[k] > BENFORD[k] and z[k] > config.BENFORD_Z:
                rows.append({"account_code": code, "account_name": g["account_name"].iloc[0], "lines": n,
                             "mad": round(mad, 4),
                             "digit": k + 1, "observed": round(observed[k], 3),
                             "expected": round(BENFORD[k], 3), "z": round(float(z[k]), 1)})
    return pd.DataFrame(rows, columns=["account_code", "account_name", "lines", "mad", "digit", "observed", "expected", "z"])


def r23_benford(lines, findings):
    """벤포드 이탈 (계정, 숫자)에 해당하는 분개 줄이 있는 전표."""
    if findings.empty:
        return set()
    amount = lines["debit"].where(lines["debit"] > 0, lines["credit"])
    first = amount.astype("int64").astype(str).str[0]
    hits = set()
    for _, f in findings.iterrows():
        mask = (lines["account_code"] == f["account_code"]) & (first == str(f["digit"]))
        hits |= set(lines.loc[mask, "je_id"])
    return hits


# ===== 실행 =====
FIRST_BATCH = {
    "R01": r01_after_year_end, "R02": r02_weekend_holiday, "R03": r03_late_night,
    "R04": r04_round_amount, "R05": r05_self_or_no_approval, "R06": r06_unusual_revenue_pair,
    "R07": r07_rare_user, "R08": r08_over_performance_materiality, "R09": r09_short_description,
    "R11": r11_backdated, "R12": r12_period_end_large, "R13": r13_just_below_limit,
    "R14": r14_duplicates, "R15": r15_repeated_digits, "R18": r18_manual,
    "R19": r19_suspense_accounts, "R20": r20_estimate_accounts,
}


def apply_rules(entries, lines=None, users=None, counterparties=None):
    """기준을 모두 적용해 전표별 걸린 기준·점수·선별 여부를 돌려준다.

    lines·users·counterparties 가 없으면 그 자료가 필요한 기준은 '미적용'으로 기록한다.
    반환: (result DataFrame, info dict)
      result: 당기 전표 전체 + R10 취소 전표(후속기간) / 열: je_id, rules(목록), score, selected, ...
      info  : {"rule_counts": 기준별 건수, "not_applied": [미적용 기준], "benford": 벤포드 이탈 표}
    """
    fy = entries[entries["in_fiscal_year"]]
    hits = {code: fn(fy) for code, fn in FIRST_BATCH.items()}
    hits["R10"] = r10_period_end_reversal(entries)
    not_applied = []
    if users is not None:
        hits["R16"] = r16_unauthorized_user(fy, users)
        hits["R17"] = r17_executive_entry(fy, users)
    else:
        not_applied += ["R16", "R17"]
    if counterparties is not None:
        hits["R21"] = r21_related_party(fy, counterparties)
        hits["R22"] = r22_new_counterparty_large(fy, counterparties)
    else:
        not_applied += ["R21", "R22"]
    benford = pd.DataFrame()
    if lines is not None:
        fy_lines = lines[lines["je_id"].isin(set(fy["je_id"]))]
        benford = benford_findings(fy_lines)
        hits["R23"] = r23_benford(fy_lines, benford)
    else:
        not_applied.append("R23")

    # 후속기간 전표는 R10 으로 걸린 것만 결과에 포함
    extra = entries[~entries["in_fiscal_year"] & entries["je_id"].isin(hits["R10"])]
    result = pd.concat([fy, extra], ignore_index=True)
    result["population"] = result["in_fiscal_year"].map({True: "당기", False: "후속기간(R10 연관)"})

    rules_of = {j: [] for j in result["je_id"]}
    for code in sorted(hits):
        for j in hits[code]:
            if j in rules_of:
                rules_of[j].append(code)
    result["rules"] = result["je_id"].map(rules_of)
    result["score"] = result["rules"].map(lambda rs: sum(config.RULE_WEIGHTS.get(r, 0) for r in rs))
    result["scored_rules"] = result["rules"].map(lambda rs: [r for r in rs if config.RULE_WEIGHTS.get(r, 0) > 0])
    # 선별 = 단독 기준에 해당하거나, 점수가 기준 이상
    standalone = result["rules"].map(lambda rs: sorted(set(rs) & config.STANDALONE_RULES))
    by_score = result["score"] >= config.SELECTION_MIN_SCORE
    result["selected"] = by_score | standalone.map(bool)
    result["selection_reason"] = [
        " + ".join(filter(None, [f"단독 기준 {', '.join(s)}" if s else "", f"점수 {sc}점" if ok else ""]))
        for s, sc, ok in zip(standalone, result["score"], by_score)
    ]
    # 참고 목록 = 선별되지 않았지만 점수가 있는 전표 (약한 기준 하나만 해당). 버리지 않고 조서에 남긴다
    result["reference"] = ~result["selected"] & (result["score"] > 0)
    result = result.sort_values(["selected", "score", "amount"], ascending=[False, False, False]).reset_index(drop=True)

    info = {"rule_counts": {code: len(hits[code]) for code in sorted(hits)},
            "not_applied": not_applied, "benford": benford}
    return result, info
