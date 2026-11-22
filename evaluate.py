"""
evaluate.py — 선별 결과를 정답지(심어 둔 이상 전표)와 비교한다 [개발용, 실제 감사에서는 정답지가 없음]

무엇을 재나?
  - 찾음/놓침: 심어 둔 이상 전표가 선별되었나 (적요로만 보이는 이상은 기준으로 잡히지 않는 것이 정상 → 따로 집계)
  - 선별 건수: 감사인이 실제로 봐야 하는 전표 수 (적을수록 좋지만, 놓치면 안 됨)
  - 기준별 건수: 어느 기준이 건수를 많이 만드는지 (가중치·기준 조정의 근거)

실행:
  python evaluate.py
"""

import pandas as pd

import config
from integrity import reconcile, print_report
from jet_rules import apply_rules, RULE_NAMES, RULES_VERSION
from ledger_data import FOLDER, load_lines, load_trial_balance, load_users, load_counterparties, to_entries


def load_answer_key():
    ak = pd.read_csv(FOLDER / "answer_key.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")
    # 한 전표가 여러 유형에 해당할 수 있어 전표 단위로 묶는다
    return ak.groupby("je_id").agg(
        anomaly_type=("anomaly_type", " / ".join),
        expected_rules=("expected_rules", lambda s: sorted({r for v in s for r in v.split(";") if r})),
        expected_narrative=("expected_narrative", lambda s: next((v for v in s if v), "")),
    ).reset_index()


def evaluate(result, answer_key):
    merged = answer_key.merge(result[["je_id", "rules", "score", "selected", "reference"]], on="je_id", how="left")
    merged["rules"] = merged["rules"].map(lambda v: v if isinstance(v, list) else [])
    merged["selected"] = merged["selected"].fillna(False).astype(bool)
    merged["rule_based"] = merged["expected_rules"].map(bool)    # 기준으로 잡혀야 하는 이상
    planted = set(answer_key["je_id"])
    selected = result[result["selected"]]
    reference = result[result["reference"]]
    return {
        "merged": merged,
        "selected_total": len(selected),
        "selected_planted": int(selected["je_id"].isin(planted).sum()),
        "selected_other": int((~selected["je_id"].isin(planted)).sum()),
        "rule_based_total": int(merged["rule_based"].sum()),
        "rule_based_found": int((merged["rule_based"] & merged["selected"]).sum()),
        "rule_based_listed": int((merged["rule_based"] & (merged["selected"] | (merged["reference"] == True))).sum()),
        "narrative_total": int((~merged["rule_based"]).sum()),
        "narrative_found": int((~merged["rule_based"] & merged["selected"]).sum()),
        "reference_total": len(reference),
        "reference_planted": int(reference["je_id"].isin(planted).sum()),
    }


def main():
    lines, tb = load_lines(), load_trial_balance()
    report = reconcile(lines, tb)
    print_report(report)
    if report["status"] != "PASS":
        print("\n완전성 대사가 맞지 않아 선별을 진행하지 않습니다.")
        return

    entries = to_entries(lines)
    result, info = apply_rules(entries, lines, load_users(), load_counterparties())
    rule_counts = info["rule_counts"]
    ev = evaluate(result, load_answer_key())

    population = int((result["population"] == "당기").sum())
    print(f"\n[선별 결과] 규칙 {RULES_VERSION} — 단독 기준 {sorted(config.STANDALONE_RULES)} 또는 "
          f"점수 {config.SELECTION_MIN_SCORE}점 이상")
    print(f"  모집단(당기 전표)             : {population:,}건")
    print(f"  선별                          : {ev['selected_total']}건 "
          f"(심은 이상 {ev['selected_planted']} + 그 외 {ev['selected_other']})")
    print(f"  참고 목록 (약한 기준 하나만)  : {ev['reference_total']}건 (심은 이상 {ev['reference_planted']})")
    print(f"  기준으로 잡혀야 하는 이상     : {ev['rule_based_found']}/{ev['rule_based_total']} 선별, "
          f"선별 또는 참고 목록 {ev['rule_based_listed']}/{ev['rule_based_total']}")
    print(f"  적요로만 보이는 이상 (참고)   : {ev['narrative_found']}/{ev['narrative_total']} "
          "← 기준으로는 원래 안 잡힘, AI 적요 검토 대상")

    if not info["benford"].empty:
        print("\n[벤포드 이탈 계정] (첫 자리 숫자가 기대보다 유의하게 많음)")
        for _, b in info["benford"].iterrows():
            print(f"  {b['account_code']} {b['account_name']} — 숫자 {b['digit']}: "
                  f"관측 {b['observed']:.1%} / 기대 {b['expected']:.1%} (Z {b['z']}, MAD {b['mad']}, 분개 {b['lines']}줄)")
    if info["not_applied"]:
        print("\n[미적용 기준] 자료 없음:", info["not_applied"])

    print("\n[기준별 해당 건수]")
    for code, n in rule_counts.items():
        print(f"  {code} {RULE_NAMES[code]:<16} {n:>5}건  (가중치 {config.RULE_WEIGHTS.get(code, 0)})")

    missed = ev["merged"][ev["merged"]["rule_based"] & ~ev["merged"]["selected"]]
    if len(missed):
        print("\n[놓친 이상 전표]")
        for _, m in missed.iterrows():
            where = "참고 목록" if m["reference"] is True else "목록에 없음"
            print(f"  {m['je_id']} {m['anomaly_type']} | 기대 {m['expected_rules']} | 실제 {m['rules']} "
                  f"점수 {m['score']} → {where}")


if __name__ == "__main__":
    main()
