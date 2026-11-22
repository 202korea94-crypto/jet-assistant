"""
integrity.py — 완전성 대사: 받은 분개장이 시산표와 맞는지 먼저 확인한다 [PY]

왜 가장 먼저 하나?
  분개장이 일부만 왔거나(누락) 다른 자료와 섞였다면, 그 위에서 아무리 정교하게 선별해도
  "전체 전표를 테스트했다"고 말할 수 없다. 그래서 대사가 맞지 않으면 선별을 진행하지 않는다 (FAIL).

확인 항목
  C1 전표별 차변 합계 = 대변 합계
  C2 필수 값 (전표번호, 전기일, 입력일시, 계정코드, 금액) 결측·음수·차대 동시 입력 없음
  C3 분개장 계정이 모두 시산표에 있음
  C4 계정별 당기 차변·대변 합계 = 시산표 당기 차변·대변
  C5 계정별 기초 + 차변 − 대변 = 기말
  C6 시산표 기초·기말 합계가 각각 0 (차대 균형)
  C7 전표번호 연속성 (빠진 번호) — 경고만 (삭제된 전표가 있을 수 있어 질의 대상)
"""

import pandas as pd

import config


def _check(code, name, ok, detail="", severity="FAIL"):
    return {"code": code, "name": name, "result": "PASS" if ok else severity, "detail": detail}


def reconcile(lines, trial_balance):
    """대사 결과: {"status": "PASS" | "FAIL", "checks": [...]} — FAIL 이 하나라도 있으면 FAIL."""
    checks = []

    # C1 전표별 차대
    by_je = lines.groupby("je_id")[["debit", "credit"]].sum()
    unbalanced = by_je[by_je["debit"] != by_je["credit"]]
    checks.append(_check("C1", "전표별 차변 = 대변", unbalanced.empty,
                         f"불일치 전표 {len(unbalanced)}건: {list(unbalanced.index[:5])}" if len(unbalanced) else
                         f"전표 {len(by_je):,}건 모두 일치"))

    # C2 필수 값
    problems = []
    for col in ("je_id", "account_code"):
        n = (lines[col].astype(str).str.strip() == "").sum()
        if n:
            problems.append(f"{col} 공란 {n}줄")
    for col in ("posting_date", "entry_datetime", "debit", "credit"):
        n = lines[col].isna().sum()
        if n:
            problems.append(f"{col} 읽을 수 없음 {n}줄")
    neg = ((lines["debit"] < 0) | (lines["credit"] < 0)).sum()
    both = ((lines["debit"] > 0) & (lines["credit"] > 0)).sum()
    zero = ((lines["debit"] == 0) & (lines["credit"] == 0)).sum()
    for n, label in ((neg, "음수 금액"), (both, "차변·대변 동시 입력"), (zero, "금액 0")):
        if n:
            problems.append(f"{label} {n}줄")
    checks.append(_check("C2", "필수 값·금액 형식", not problems, " / ".join(problems) or "이상 없음"))

    # 당기분만 시산표와 비교 (후속기간 전표는 제외)
    fy = lines[lines["posting_date"].between(config.FISCAL_YEAR_START, config.FISCAL_YEAR_END)]
    tb = trial_balance.set_index("account_code")

    # C3 계정 존재
    unknown = sorted(set(lines["account_code"]) - set(tb.index))
    checks.append(_check("C3", "분개장 계정이 시산표에 있음", not unknown,
                         f"시산표에 없는 계정: {unknown}" if unknown else f"계정 {lines['account_code'].nunique()}개 확인"))

    # C4 계정별 당기 합계
    sums = fy.groupby("account_code")[["debit", "credit"]].sum().reindex(tb.index, fill_value=0)
    diff = sums.join(tb[["debit", "credit"]].add_suffix("_tb"))   # 시산표 쪽 열 이름에 _tb 를 붙여 구분
    mismatch = diff[(diff["debit"] != diff["debit_tb"]) | (diff["credit"] != diff["credit_tb"])]
    checks.append(_check("C4", "계정별 당기 차변·대변 합계 = 시산표", mismatch.empty,
                         f"불일치 계정 {list(mismatch.index)}" if len(mismatch) else
                         f"당기 분개 {len(fy):,}줄, 차변 합계 {fy['debit'].sum():,.0f}원"))

    # C5 기초 + 증감 = 기말
    roll = tb["opening"] + tb["debit"] - tb["credit"] - tb["closing"]
    bad = roll[roll != 0]
    checks.append(_check("C5", "기초 + 차변 − 대변 = 기말", bad.empty,
                         f"불일치 계정 {list(bad.index)}" if len(bad) else "모든 계정 일치"))

    # C6 시산표 균형
    o, c = tb["opening"].sum(), tb["closing"].sum()
    checks.append(_check("C6", "시산표 기초·기말 차대 균형", o == 0 and c == 0, f"기초 합계 {o:,} / 기말 합계 {c:,}"))

    # C7 전표번호 연속성 (경고)
    nums = sorted(int(j[2:]) for j in lines["je_id"].unique() if j[2:].isdigit())
    gaps = [n for a, b in zip(nums, nums[1:]) for n in range(a + 1, b)] if nums else []
    checks.append(_check("C7", "전표번호 연속성", not gaps,
                         f"빠진 번호 {len(gaps)}개: {gaps[:10]}" if gaps else f"JE{nums[0]:06d} ~ JE{nums[-1]:06d} 연속",
                         severity="WARN"))

    status = "FAIL" if any(c["result"] == "FAIL" for c in checks) else "PASS"
    return {"status": status, "checks": checks}


def print_report(report):
    print(f"\n[완전성 대사] {report['status']}")
    for c in report["checks"]:
        print(f"  {c['code']} {c['result']:<4} {c['name']} — {c['detail']}")


if __name__ == "__main__":
    from ledger_data import load_lines, load_trial_balance
    print_report(reconcile(load_lines(), load_trial_balance()))
