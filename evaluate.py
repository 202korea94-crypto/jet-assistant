"""
evaluate.py — 선별 결과를 정답지(심어 둔 이상 전표)와 비교한다 [개발용, 실제 감사에서는 정답지가 없음]

무엇을 재나?
  - 찾음/놓침: 심어 둔 이상 전표가 선별되었나 (적요로만 보이는 이상은 기준으로 잡히지 않는 것이 정상 → 따로 집계)
  - 선별 건수: 감사인이 실제로 봐야 하는 전표 수 (적을수록 좋지만, 놓치면 안 됨)
  - 기준별 건수: 어느 기준이 건수를 많이 만드는지 (가중치·기준 조정의 근거)

실행:
  python evaluate.py               ← 선별 기준 측정
  python evaluate.py --narrative --prompt n2                  ← 개발용 데이터, AI 적요 검토(n2)까지
  python evaluate.py --narrative --prompt n1 --data data_test ← 평가용 데이터
  python evaluate.py --data data_test2 --inquiry q2           ← 질의 문안 측정
"""

import argparse

from pathlib import Path

import pandas as pd

import config
from integrity import reconcile, print_report
from jet_rules import apply_rules, RULE_NAMES, RULES_VERSION
from ledger_data import data_folder, load_lines, load_trial_balance, load_users, load_counterparties, to_entries


def load_answer_key():
    ak = pd.read_csv(data_folder() / "answer_key.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")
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


def evaluate_narrative(result, answer_key, narrative_path):
    """AI 적요 검토 결과 측정: 적요로만 보이는 이상을 몇 건 찾았나, 정상 전표를 몇 건 의심했나."""
    nr = pd.read_csv(narrative_path, dtype=str, keep_default_na=False)
    planted = answer_key.set_index("je_id")
    flagged = nr[(nr["status"] == "유효") & (nr["category"] != "정상")]
    invalid = nr[nr["status"] != "유효"]

    print(f"\n[AI 적요 검토] {narrative_path.name} — 검토 {len(nr):,}건")
    print(f"  의심으로 분류(검증 통과)       : {len(flagged)}건")
    print(f"  확인 불가(Python 검증 실패·누락): {len(invalid)}건")
    if len(invalid):
        for note, n in invalid["check_note"].value_counts().items():
            print(f"    - {note}: {n}건")

    narrative_only = answer_key[~answer_key["expected_rules"].map(bool)]
    found = narrative_only["je_id"].isin(set(flagged["je_id"]))
    print(f"  적요로만 보이는 이상           : {int(found.sum())}/{len(narrative_only)} 찾음")
    for _, a in narrative_only.iterrows():
        hit = flagged[flagged["je_id"] == a["je_id"]]
        got = f"{hit['category'].iloc[0]} — \"{hit['quote'].iloc[0]}\"" if len(hit) else "못 찾음"
        print(f"    {a['je_id']} 기대 {a['expected_narrative']:<8} → {got}")

    others_expected = answer_key[answer_key["expected_rules"].map(bool) & (answer_key["expected_narrative"] != "")]
    reviewed = others_expected[others_expected["je_id"].isin(set(nr["je_id"]))]
    hit = reviewed["je_id"].isin(set(flagged["je_id"]))
    print(f"  기준으로도 잡히고 적요도 이상한 것: {int(hit.sum())}/{len(reviewed)} 의심 분류 (검토 대상에 포함된 것 기준)")

    normal_flags = flagged[~flagged["je_id"].isin(set(planted.index))]
    print(f"  심지 않은 전표를 의심 (오탐)   : {len(normal_flags)}건 / 검토한 정상 전표 "
          f"{int((~nr['je_id'].isin(set(planted.index))).sum()):,}건")
    for cat, n in normal_flags["category"].value_counts().items():
        print(f"    - {cat}: {n}건")
    if len(normal_flags):
        print("    예시:", "; ".join(f"{r.je_id} \"{r.description}\" ({r.category})"
                                    for r in normal_flags.head(8).itertuples()))

    # 기준 선별 + 참고 목록 + AI 의심을 합치면 심은 이상을 몇 건 볼 수 있나
    listed = set(result.loc[result["selected"] | result["reference"], "je_id"]) | set(flagged["je_id"])
    print(f"\n[합계] 선별·참고 목록·AI 의심 중 하나에 들어간 심은 이상: "
          f"{int(answer_key['je_id'].isin(listed).sum())}/{len(answer_key)}")


def evaluate_inquiries(path):
    """질의 문안 결과 측정: 초안/직접 작성 필요 건수, 감사 절차를 드러내는 표현이 들어간 초안 수."""
    from inquiry_drafter import leaked_words
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    drafts = df[df["status"] == "초안"]
    leaks = drafts["question"].map(leaked_words)
    print(f"\n[질의 문안] {path.name} — 대상 {len(df)}건")
    print(f"  초안 {len(drafts)}건 / 직접 작성 필요 {len(df) - len(drafts)}건")
    for note, n in df.loc[df["status"] != "초안", "check_note"].value_counts().items():
        print(f"    - {note}: {n}건")
    print(f"  초안 중 감사 절차를 드러내는 표현이 있는 것: {int(leaks.map(bool).sum())}건")
    words = pd.Series([w for ws in leaks for w in ws]).value_counts()
    if len(words):
        print("    표현별:", ", ".join(f"{w} {n}" for w, n in words.items()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--narrative", action="store_true", help="AI 적요 검토 결과까지 측정")
    parser.add_argument("--inquiry", default=None, help="질의 문안 결과 측정 (지침서 버전, 예: q2)")
    parser.add_argument("--prompt", default="n3", help="적요 검토 지침서 버전 (결과 파일 이름)")
    parser.add_argument("--data", default=config.DATA_DIR, help="데이터 폴더: data(개발용) | data_test | data_test2(평가용)")
    args = parser.parse_args()
    config.DATA_DIR = args.data
    print(f"데이터: {config.DATA_DIR}")

    lines, tb = load_lines(), load_trial_balance()
    report = reconcile(lines, tb)
    print_report(report)
    if report["status"] != "PASS":
        print("\n완전성 대사가 맞지 않아 선별을 진행하지 않습니다.")
        return

    entries = to_entries(lines)
    result, info = apply_rules(entries, lines, load_users(), load_counterparties())
    answer_key = load_answer_key()
    rule_counts = info["rule_counts"]
    ev = evaluate(result, answer_key)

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

    if args.narrative:
        from narrative_review import result_path
        path = result_path(args.prompt)
        if not path.exists():
            print(f"\n{path.name} 이 없습니다. python narrative_review.py 를 먼저 실행하세요.")
        else:
            evaluate_narrative(result, answer_key, path)

    if args.inquiry:
        from inquiry_drafter import result_path as inquiry_path
        path = inquiry_path(args.inquiry)
        if not path.exists():
            print(f"\n{path.name} 이 없습니다. python inquiry_drafter.py 를 먼저 실행하세요.")
        else:
            evaluate_inquiries(path)


if __name__ == "__main__":
    main()
