"""
inquiry_drafter.py — 질의 문안 에이전트 [LLM 호출 + PY 검증·채우기]

대상
  - 선별 기준으로 선별된 전표 (jet_rules.apply_rules 의 selected)
  - AI 적요 검토에서 의심으로 분류된 전표 (output/narrative_<지침서>_<데이터>.csv, 검증 통과분)
  참고 목록(약한 기준 하나만)은 감사인이 먼저 훑어본 뒤 필요한 것만 질의하므로 여기서는 만들지 않는다.

q3 부터: AI 에는 선별 기준 이름과 적요 검토 판단을 보내지 않는다
  Python 이 기준을 '회사에 물어볼 사실'(config.RULE_TOPICS)로 바꿔 topics 로 보낸다.
  "입력이 드문 사용자"와 "임원 직접 입력"은 둘 다 "입력한 담당자와 입력하게 된 경위"가 되므로,
  AI 는 어떤 기준이었는지 알 수 없고, 따라서 질문에 드러낼 수도 없다.
  기준과 사실의 연결은 결과 파일(criteria, topics 열)에 남겨 조서에 쓴다.

원칙: AI 는 문장만 쓰고, 숫자는 Python 이 채운다
  AI 에게는 금액·날짜·전표번호를 주지 않고 자리표시자({전표번호} {금액} {전기일} {입력일})로 쓰게 한다.
  Python 이 검사를 통과한 질문에만 실제 값을 채운다 → AI 가 금액을 지어내거나 다른 전표 번호를 쓸 수 없다.

Python 검사 (통과 못 하면 "직접 작성 필요")
  - 보낸 전표마다 질문이 정확히 하나
  - 걸린 기준을 빠짐없이 다뤘나 (covers ⊇ criteria), 적요 의심이 있으면 '적요 검토'도 다뤘나
  - 자리표시자 밖에 숫자가 없나 (적요에 원래 있던 숫자의 인용은 허용), 모르는 자리표시자가 없나, {전표번호} 가 있나
  - 요청 증빙이 정해진 목록 안에 있나
  - 단정하는 말(부정·위반 등)이 없나
  - (q2~) 선별 기준·감사 절차를 드러내는 말("선별", "라운드", "승인 한도" 등)이 없나

실행 (API 비용 발생):
  python inquiry_drafter.py --max-batches 1
  python inquiry_drafter.py                          ← 개발용 데이터, 적요 검토 결과 n3 사용
  python inquiry_drafter.py --data data_test2
"""

from datetime import datetime
from pathlib import Path
import argparse
import json
import re

import pandas as pd
from dotenv import load_dotenv

import config
from jet_rules import apply_rules, RULE_NAMES
from ledger_data import load_lines, load_users, load_counterparties, to_entries
from masking import Masker, unmask
from narrative_review import result_path as narrative_result_path, is_blank
from prompts import (INQUIRY_PROMPTS, DEFAULT_INQUIRY_PROMPT, DEFAULT_NARRATIVE_PROMPT, REQUIRES_LEAK_CHECK,
                     TOPIC_PROMPTS)

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
load_dotenv(ROOT / ".env")

NARRATIVE_LABEL = "적요 검토"
BLANK_SENTENCE = "거래 내용을 설명해 주시기 바랍니다"   # 지침서가 요구하는 문장 (검사는 핵심어로)
RESULT_COLUMNS = ["je_id", "criteria", "narrative_category", "topics", "status", "question", "question_filled",
                  "requested_evidence", "covers", "check_note", "prompt", "model", "drafted_at"]


def result_path(prompt_name, output_dir=OUTPUT):
    return output_dir / f"inquiries_{prompt_name}_{config.DATA_DIR}.csv"


# ===== 대상 =====
def load_narrative_flags(narrative_prompt):
    """적요 검토에서 의심으로 분류된(검증 통과) 전표 → {je_id: {"category", "reason"}}. 파일이 없으면 빈 dict."""
    path = narrative_result_path(narrative_prompt)
    if not path.exists():
        return {}, None
    nr = pd.read_csv(path, dtype=str, keep_default_na=False)
    flagged = nr[(nr["status"] == "유효") & (nr["category"] != "정상")]
    return {r.je_id: {"category": r.category, "reason": r.reason} for r in flagged.itertuples()}, path


def inquiry_targets(result, flags):
    """선별 전표 + 적요 의심 전표. 반환: 대상 DataFrame (criteria 열 추가)."""
    targets = result[result["selected"] | result["je_id"].isin(set(flags))].copy()
    targets["criteria"] = targets["scored_rules"].map(lambda rs: [RULE_NAMES[r] for r in rs])
    targets["topics"] = [to_topics(rs, flags.get(je)) for rs, je in zip(targets["scored_rules"], targets["je_id"])]
    return targets


def to_topics(rule_codes, narrative_flag):
    """선별 기준·적요 검토 결과 → 회사에 물어볼 사실 목록 (중복 제거, 순서 유지)."""
    topics = [config.RULE_TOPICS[r] for r in rule_codes if r in config.RULE_TOPICS]
    if narrative_flag:
        topics.append(config.NARRATIVE_TOPICS.get(narrative_flag["category"], "거래 내용"))
    topics = list(dict.fromkeys(topics))
    # 다른 주제 안에 이미 들어 있는 주제는 뺀다
    # 예: "거래 내용"은 "이 계정으로 처리한 사유와 거래 내용"에 포함 → 질문에 같은 말이 두 번 나오는 것 방지
    topics = [t for t in topics if not any(t != o and t in o for o in topics)]
    return topics or ["거래 내용"]


def build_payload(targets, lines, masker, flags, prompt_name="q1"):
    """q1·q2: 기준 이름과 적요 검토 결과를 보냄 / q3: 물어볼 사실(topics)만 보냄."""
    line_map = lines.groupby("je_id")
    payload, masked = [], {}
    for _, t in targets.iterrows():
        g = line_map.get_group(t["je_id"])
        text, _ = masker.mask(t["description"])
        masked[t["je_id"]] = text
        item = {"entry_id": t["je_id"]}
        if prompt_name in TOPIC_PROMPTS:
            item["topics"] = t["topics"]
        else:
            item["criteria"] = t["criteria"]
            item["narrative_flag"] = flags.get(t["je_id"])
        item["lines"] = [{"account_name": r["account_name"], "side": "차변" if r["debit"] > 0 else "대변"}
                         for _, r in g.iterrows()]
        item["description"] = text
        payload.append(item)
    return payload, masked


# ===== AI 호출 =====
def call_llm(payload, prompt_name, client=None):
    if client is None:
        from openai import OpenAI
        client = OpenAI()
    response = client.responses.create(
        model=config.LLM_MODEL,
        instructions=INQUIRY_PROMPTS[prompt_name],
        input="다음 선별 전표들의 질의 문안을 JSON으로 작성하세요.\n\n" + json.dumps(payload, ensure_ascii=False),
        text={"format": {"type": "json_object"}},
    )
    usage = getattr(response, "usage", None)
    tokens = {"input_tokens": getattr(usage, "input_tokens", None),
              "output_tokens": getattr(usage, "output_tokens", None)}
    try:
        data = json.loads(response.output_text)
    except json.JSONDecodeError:
        data = {}
    return data, response.output_text, tokens


# ===== Python 검사 =====
def leaked_words(question):
    """질문에 들어 있는, 감사 절차를 드러내는 표현 목록."""
    return [w for w in config.INQUIRY_LEAK_WORDS if w in question]


def validate(item, sent, prompt_name="q1"):
    """질의 한 건 검사. sent: 보낸 payload 항목. 반환: (통과 여부, 메모)."""
    question = (item.get("question") or "").strip()
    evidence = item.get("requested_evidence") or []
    covers = set(item.get("covers") or [])
    if not question:
        return False, "질문 없음"
    if "{전표번호}" not in question:
        return False, "{전표번호} 자리표시자 없음"
    rest = question
    for p in config.PLACEHOLDERS:
        rest = rest.replace(p, "")
    if re.search(r"\{[^}]*\}", rest):
        return False, f"모르는 자리표시자: {re.findall(r'{[^}]*}', rest)}"
    # 적요에 원래 있던 숫자(예: "12월 매출 조정"의 12)는 인용으로 허용, 그 외 숫자는 AI가 만든 것으로 본다
    allowed = set(re.findall(r"\d[\d,]*", sent["description"]))
    invented = [n for n in re.findall(r"\d[\d,]*", rest) if n not in allowed]
    if invented:
        return False, f"자리표시자 밖에 숫자가 있음 (금액·날짜를 직접 씀): {invented}"
    if any(w in question for w in config.INQUIRY_FORBIDDEN_WORDS):
        return False, "단정하는 말 사용"
    if prompt_name in REQUIRES_LEAK_CHECK and leaked_words(question):
        return False, f"감사 절차를 드러내는 표현: {leaked_words(question)}"
    if not isinstance(evidence, list) or not evidence or not set(evidence) <= set(config.EVIDENCE_TYPES):
        return False, f"요청 증빙이 목록 밖이거나 없음: {evidence}"
    if "topics" in sent:                               # q3: 보낸 사실을 모두 다뤘나
        missing = set(sent["topics"]) - covers
        if missing:
            return False, f"다루지 않은 사실: {sorted(missing)}"
    else:                                              # q1·q2: 걸린 기준을 모두 다뤘나
        missing = set(sent["criteria"]) - covers
        if missing:
            return False, f"다루지 않은 기준: {sorted(missing)}"
        if sent["narrative_flag"] and NARRATIVE_LABEL not in covers:
            return False, "적요 검토 결과를 다루지 않음"
    # 문장 그대로가 아니라 핵심어로 확인 (q1 실행에서 "거래 내용을 자세히 설명해 주시고"가 막혔던 문제)
    if is_blank(sent["description"]) and not ("거래 내용" in question and "설명" in question):
        return False, "적요가 없는데 거래 내용 설명 요청이 없음"
    return True, ""


def fill(question, entry, masker=None):
    """검사를 통과한 질문에 실제 값을 채운다 (값은 분개장에서 Python 이 가져옴).

    masker 를 주면 AI가 인용한 '[거래처]' 같은 가린 표시도 원래 이름으로 되돌린다 (회사에 보낼 문장이므로).
    """
    values = {"{전표번호}": entry["je_id"], "{금액}": f"{int(entry['amount']):,}원",
              "{전기일}": str(entry["posting_date"]), "{입력일}": str(entry["entry_date"])}
    for k, v in values.items():
        question = question.replace(k, v)
    if masker is not None:
        question, _ = unmask(question, entry["description"], masker)
    return question


def draft_batch(payload, prompt_name, client=None):
    data, raw, tokens = call_llm(payload, prompt_name, client)
    sent = {p["entry_id"]: p for p in payload}
    results, twice = {}, set()
    items = data.get("inquiries", []) if isinstance(data, dict) else []
    for item in items:
        je = item.get("entry_id") if isinstance(item, dict) else None
        if je not in sent:
            continue
        if je in results:
            twice.add(je)
            continue
        ok, note = validate(item, sent[je], prompt_name)
        results[je] = {"status": "초안" if ok else "직접 작성 필요", "question": item.get("question", "") or "",
                       "requested_evidence": item.get("requested_evidence") or [],
                       "covers": item.get("covers") or [], "check_note": note}
    for je in twice:
        results[je].update(status="직접 작성 필요", check_note="같은 전표에 질문이 2개")
    missing = sorted(set(sent) - set(results))
    return results, missing, {"sent": payload, "raw": raw, **tokens, "missing": missing}


# ===== 실행 =====
def run(prompt_name=DEFAULT_INQUIRY_PROMPT, narrative_prompt=DEFAULT_NARRATIVE_PROMPT, max_batches=None,
        client=None, output_dir=OUTPUT):
    output_dir.mkdir(exist_ok=True)
    out_path = result_path(prompt_name, output_dir)
    log_path = out_path.with_name(out_path.stem + "_log.jsonl")

    lines = load_lines()
    users, cps = load_users(), load_counterparties()
    result, _ = apply_rules(to_entries(lines), lines, users, cps)
    flags, flag_path = load_narrative_flags(narrative_prompt)
    if flag_path is None:
        print(f"적요 검토 결과(narrative_{narrative_prompt}_{config.DATA_DIR}.csv)가 없어 선별 전표만 질의합니다.")
    targets = inquiry_targets(result, flags)
    masker = Masker.from_reference(cps, users)

    done = pd.read_csv(out_path, dtype=str, keep_default_na=False) if out_path.exists() else \
        pd.DataFrame(columns=RESULT_COLUMNS)
    todo = targets[~targets["je_id"].isin(set(done["je_id"]))]
    print(f"질의 대상 {len(targets)}건 (선별 {int(targets['selected'].sum())} + 적요 의심만 "
          f"{int((~targets['selected']).sum())}), 완료 {len(done)}건, 남은 {len(todo)}건 (지침서 {prompt_name})")

    rows = done.to_dict("records")
    size = config.INQUIRY_BATCH_SIZE
    batches = [todo.iloc[i:i + size] for i in range(0, len(todo), size)]
    for n, batch in enumerate(batches, 1):
        if max_batches is not None and n > max_batches:
            break
        payload, _ = build_payload(batch, lines, masker, flags, prompt_name)
        try:
            results, missing, log = draft_batch(payload, prompt_name, client)
            if missing:
                retry = [p for p in payload if p["entry_id"] in set(missing)]
                more, missing, log["retry"] = draft_batch(retry, prompt_name, client)
                results.update(more)
        except Exception as e:
            if type(e).__name__ == "AuthenticationError":
                print("\n[중단] API 키 인증 실패. .env 의 OPENAI_API_KEY 를 확인하세요.")
                return
            print(f"  묶음 {n} 오류: {type(e).__name__}: {e} → 다음 실행 때 재시도")
            continue
        for je in missing:
            results[je] = {"status": "직접 작성 필요", "question": "", "requested_evidence": [], "covers": [],
                           "check_note": "AI 답에서 빠짐 (재시도 후에도)"}
        now = datetime.now().isoformat(timespec="seconds")
        for _, t in batch.iterrows():
            r = results[t["je_id"]]
            rows.append({"je_id": t["je_id"], "criteria": " / ".join(t["criteria"]),
                         "narrative_category": (flags.get(t["je_id"]) or {}).get("category", ""),
                         "topics": " / ".join(t["topics"]),
                         "status": r["status"], "question": r["question"],
                         "question_filled": fill(r["question"], t, masker) if r["status"] == "초안" else "",
                         "requested_evidence": ", ".join(r["requested_evidence"]) if isinstance(r["requested_evidence"], list) else "",
                         "covers": " / ".join(r["covers"]) if isinstance(r["covers"], list) else "",
                         "check_note": r["check_note"], "prompt": prompt_name, "model": config.LLM_MODEL,
                         "drafted_at": now})
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"batch": n, "at": now, "prompt": prompt_name, **log}, ensure_ascii=False) + "\n")
        pd.DataFrame(rows, columns=RESULT_COLUMNS).to_csv(out_path, index=False, encoding="utf-8-sig")
        bad = sum(1 for r in results.values() if r["status"] != "초안")
        print(f"  묶음 {n}/{len(batches)}: {len(batch)}건 → 초안 {len(batch) - bad}건, 직접 작성 필요 {bad}건")

    final = pd.DataFrame(rows, columns=RESULT_COLUMNS)
    if len(final):
        print(f"\n저장: {out_path}")
        print(f"초안 {int((final['status'] == '초안').sum())}건 / 직접 작성 필요 {int((final['status'] != '초안').sum())}건")
        for note, k in final.loc[final["status"] != "초안", "check_note"].value_counts().items():
            print(f"  - {note}: {k}건")
    return out_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default=DEFAULT_INQUIRY_PROMPT, choices=list(INQUIRY_PROMPTS))
    parser.add_argument("--narrative-prompt", default=DEFAULT_NARRATIVE_PROMPT, help="함께 쓸 적요 검토 결과의 지침서")
    parser.add_argument("--max-batches", type=int, default=None)
    parser.add_argument("--data", default=config.DATA_DIR, help="데이터 폴더: data | data_test | data_test2")
    args = parser.parse_args()
    config.DATA_DIR = args.data
    run(args.prompt, args.narrative_prompt, args.max_batches)


if __name__ == "__main__":
    main()
