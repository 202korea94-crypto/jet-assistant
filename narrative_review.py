"""
narrative_review.py — 적요 검토 에이전트 [LLM 호출 + PY 검증]

흐름
  1. 대상 고르기 : 당기 수기 전표 전체 (선별 기준으로는 안 잡히는 '적요로만 보이는 이상'을 찾기 위해)
  2. 가리기      : 거래처·사람 이름 → [거래처]/[인물]. 금액·날짜·입력자는 아예 보내지 않음
  3. AI 호출     : 40건씩 묶어서 지침서(prompts.py)와 함께 보냄
  4. Python 검증 : AI 답을 그대로 믿지 않는다
                   - 보낸 전표가 빠짐없이 한 번씩 왔나
                   - 분류가 정해진 5개 중 하나인가
                   - quote 가 그 전표 적요(가린 문장)에 글자 그대로 있나  ← 근거 날조 방지
                   - 결론 단어(부정·횡령 등)를 쓰지 않았나
                   - (n2~) 계정 불일치라면, '맞는 계정'으로 든 계정이 이미 전표에 쓰였나 ← 자기모순 차단
                   통과 못 한 결과는 "확인 불가"로 남기고, 빠진 전표는 한 번 더 물어본다
  5. 저장        : output/narrative_<지침서>_<데이터>.csv (결과), ..._log.jsonl (보낸 내용·받은 원문)

실행 (API 비용 발생):
  python narrative_review.py --max-batches 1                ← 처음엔 1묶음(40건)만 시험
  python narrative_review.py                                ← 개발용 데이터(data/), 지침서 n2
  python narrative_review.py --prompt n1 --data data_test   ← 평가용 데이터, 지침서 n1
"""

from datetime import datetime
from pathlib import Path
import argparse
import json

import pandas as pd
from dotenv import load_dotenv

import config
from ledger_data import load_lines, load_users, load_counterparties, to_entries
from masking import Masker
from prompts import NARRATIVE_PROMPTS, NARRATIVE_CATEGORIES, DEFAULT_NARRATIVE_PROMPT, REQUIRES_EXPECTED_ACCOUNT

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
load_dotenv(ROOT / ".env")

RESULT_COLUMNS = ["je_id", "description", "masked_description", "accounts", "status", "category",
                  "quote", "expected_account", "reason", "confidence", "check_note", "prompt", "model", "reviewed_at"]


def result_path(prompt_name, output_dir=OUTPUT):
    """결과 파일 이름에 지침서와 데이터 폴더를 함께 넣는다 (데이터가 바뀌면 전표번호가 달라지므로 섞이면 안 됨)."""
    return output_dir / f"narrative_{prompt_name}_{config.DATA_DIR}.csv"


# ===== 1~2. 대상과 보낼 내용 =====
def review_population(entries):
    """당기 수기 전표."""
    return entries[entries["in_fiscal_year"] & (entries["source"] == config.NARRATIVE_SCOPE)]


def build_payload(entries, lines, masker):
    """AI에 보낼 전표 목록. 금액·날짜·입력자는 넣지 않는다.
    반환: (payload, {전표: 가린 적요}, {전표: 사용된 계정명 집합})"""
    line_map = lines.groupby("je_id")
    payload, masked, account_names = [], {}, {}
    for _, e in entries.iterrows():
        g = line_map.get_group(e["je_id"])
        text, _ = masker.mask(e["description"])
        masked[e["je_id"]] = text
        account_names[e["je_id"]] = set(g["account_name"])
        payload.append({
            "entry_id": e["je_id"],
            "lines": [{"account_name": r["account_name"], "side": "차변" if r["debit"] > 0 else "대변"}
                      for _, r in g.iterrows()],
            "description": text,
            "source": e["source"],
        })
    return payload, masked, account_names


# ===== 3. AI 호출 =====
def call_llm(payload, prompt_name, client=None):
    """[LLM] 전표 묶음 → (파싱된 dict, 원문, 사용량). client 를 넘기면 그것을 쓴다 (테스트용 가짜)."""
    if client is None:
        from openai import OpenAI    # 실제 호출할 때만 불러온다
        client = OpenAI()
    response = client.responses.create(
        model=config.LLM_MODEL,
        instructions=NARRATIVE_PROMPTS[prompt_name],
        input="다음 전표들의 적요를 검토해 JSON으로 답하세요.\n\n" + json.dumps(payload, ensure_ascii=False),
        text={"format": {"type": "json_object"}},
    )
    raw = response.output_text
    usage = getattr(response, "usage", None)
    tokens = {"input_tokens": getattr(usage, "input_tokens", None),
              "output_tokens": getattr(usage, "output_tokens", None)}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    return data, raw, tokens


# ===== 4. Python 검증 =====
def is_blank(masked_text):
    """적요가 비었거나 가림 표시뿐인가."""
    rest = masked_text.replace("[거래처]", "").replace("[인물]", "").strip()
    return not rest


def validate(item, masked_text, account_names=None, prompt_name="n1"):
    """AI 결과 한 건 검사. 반환: (통과 여부, 검사 메모)."""
    category = item.get("category")
    quote = item.get("quote") or ""
    reason = item.get("reason") or ""
    if category not in NARRATIVE_CATEGORIES:
        return False, f"분류 값이 목록에 없음: {category!r}"
    if item.get("confidence") not in ("high", "medium", "low"):
        return False, f"confidence 값이 목록에 없음: {item.get('confidence')!r}"
    if any(word in reason for word in config.FORBIDDEN_WORDS):
        return False, "결론 단어 사용"
    if category != "정상":
        if quote:
            if quote not in masked_text:
                return False, f"인용 문구가 적요에 없음: {quote!r}"
        elif not is_blank(masked_text):
            return False, "의심 분류인데 인용 문구가 없음"
    if category == "계정 불일치" and prompt_name in REQUIRES_EXPECTED_ACCOUNT:
        expected = (item.get("expected_account") or "").strip()
        if not expected:
            return False, "계정 불일치인데 맞는 계정을 쓰지 않음"
        if account_names and expected in account_names:
            return False, f"자기모순: 맞다는 계정({expected})이 이미 전표에 있음"
    return True, ""


def review_batch(payload, masked, prompt_name, client=None, account_names=None):
    """한 묶음 검토 + 검증. 반환: (전표별 결과 dict, 빠진 전표 목록, 로그 dict)."""
    data, raw, tokens = call_llm(payload, prompt_name, client)
    sent = {p["entry_id"] for p in payload}
    results, seen_twice = {}, set()
    for item in data.get("results", []) if isinstance(data, dict) else []:
        je = item.get("entry_id") if isinstance(item, dict) else None
        if je not in sent:
            continue                                   # 보내지 않은 전표 → 무시 (AI가 만들어낸 ID)
        if je in results:
            seen_twice.add(je)
            continue
        ok, note = validate(item, masked[je], (account_names or {}).get(je), prompt_name)
        results[je] = {
            "status": "유효" if ok else "확인 불가",
            "category": item.get("category", ""), "quote": item.get("quote", "") or "",
            "expected_account": item.get("expected_account", "") or "",
            "reason": item.get("reason", "") or "", "confidence": item.get("confidence", ""),
            "check_note": note,
        }
    for je in seen_twice:                              # 같은 전표에 답이 둘 → 어느 쪽도 믿지 않음
        results[je].update(status="확인 불가", check_note="같은 전표에 답이 2개")
    missing = sorted(sent - set(results))
    log = {"sent": payload, "raw": raw, **tokens, "missing": missing}
    return results, missing, log


# ===== 5. 실행 =====
def run(prompt_name=DEFAULT_NARRATIVE_PROMPT, max_batches=None, batch_size=None, client=None, output_dir=OUTPUT):
    output_dir.mkdir(exist_ok=True)
    out_path = result_path(prompt_name, output_dir)
    log_path = out_path.with_name(out_path.stem + "_log.jsonl")
    batch_size = batch_size or config.NARRATIVE_BATCH_SIZE

    lines = load_lines()
    entries = to_entries(lines)
    masker = Masker.from_reference(load_counterparties(), load_users())
    target = review_population(entries)

    done = pd.read_csv(out_path, dtype=str, keep_default_na=False) if out_path.exists() else \
        pd.DataFrame(columns=RESULT_COLUMNS)
    todo = target[~target["je_id"].isin(set(done["je_id"]))]
    print(f"적요 검토 대상 {len(target):,}건 중 완료 {len(done):,}건, 남은 {len(todo):,}건 "
          f"(지침서 {prompt_name}, 데이터 {config.DATA_DIR})")

    rows = done.to_dict("records")
    batches = [todo.iloc[i:i + batch_size] for i in range(0, len(todo), batch_size)]
    total_in = total_out = 0
    for n, batch in enumerate(batches, 1):
        if max_batches is not None and n > max_batches:
            break
        payload, masked, account_names = build_payload(batch, lines, masker)
        try:
            results, missing, log = review_batch(payload, masked, prompt_name, client, account_names)
            if missing:                                # 빠진 전표는 한 번 더
                retry = [p for p in payload if p["entry_id"] in set(missing)]
                more, missing, log2 = review_batch(retry, masked, prompt_name, client, account_names)
                results.update(more)
                log["retry"] = log2
        except Exception as e:
            if type(e).__name__ == "AuthenticationError":
                print("\n[중단] API 키 인증 실패. .env 의 OPENAI_API_KEY 를 확인하세요.")
                return
            print(f"  묶음 {n} 오류: {type(e).__name__}: {e} → 다음 실행 때 재시도")
            continue
        for je in missing:
            results[je] = {"status": "확인 불가", "category": "", "quote": "", "expected_account": "", "reason": "",
                           "confidence": "", "check_note": "AI 답에서 빠짐 (재시도 후에도)"}
        now = datetime.now().isoformat(timespec="seconds")
        for _, e in batch.iterrows():
            r = results[e["je_id"]]
            rows.append({"je_id": e["je_id"], "description": e["description"],
                         "masked_description": masked[e["je_id"]],
                         "accounts": ",".join(sorted(e["accounts"])), **r,
                         "prompt": prompt_name, "model": config.LLM_MODEL, "reviewed_at": now})
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"batch": n, "at": now, "prompt": prompt_name, "model": config.LLM_MODEL, **log},
                               ensure_ascii=False) + "\n")
        pd.DataFrame(rows, columns=RESULT_COLUMNS).to_csv(out_path, index=False, encoding="utf-8-sig")
        total_in += log.get("input_tokens") or 0
        total_out += log.get("output_tokens") or 0
        flagged = sum(1 for r in results.values() if r["status"] == "유효" and r["category"] != "정상")
        bad = sum(1 for r in results.values() if r["status"] != "유효")
        print(f"  묶음 {n}/{len(batches)}: {len(batch)}건 → 의심 {flagged}건, 확인 불가 {bad}건")

    print(f"\n저장: {out_path}\n토큰: 입력 {total_in:,} / 출력 {total_out:,}")
    return out_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default=DEFAULT_NARRATIVE_PROMPT, choices=list(NARRATIVE_PROMPTS))
    parser.add_argument("--max-batches", type=int, default=None, help="이번 실행에서 보낼 최대 묶음 수")
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--data", default=config.DATA_DIR, help="데이터 폴더: data(개발용) | data_test | data_test2(평가용)")
    args = parser.parse_args()
    config.DATA_DIR = args.data
    run(args.prompt, args.max_batches, args.batch_size)


if __name__ == "__main__":
    main()
