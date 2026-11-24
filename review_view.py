"""
review_view.py — 감사인 검토 화면에 보여 줄 표를 만든다 (화면 종류와 무관)

왜 따로 두나?
  Excel 감사조서(workpaper.py)와 나중에 만들 Streamlit 화면이 **같은 함수**로 표를 만들게 하려고.
  표를 만드는 곳이 두 군데면, 한쪽만 고쳐서 조서와 화면 내용이 달라지는 사고가 생긴다.
  → 이 파일: "무엇을 보여 줄지" (pandas 표)
  → workpaper.py / app.py(예정): "어떻게 보여 줄지" (엑셀 서식 / 웹 화면)

열 묶음 (질의 시트·질의 화면 공통)
  감사인 전용  : 왜 이 전표를 골랐나, AI가 적요에서 무엇을 봤나 → 회사에 전달 금지
  회사 발송    : 회사에 보내는 문안과 요청 증빙 → 이 칸만 회사로 나간다
  감사인 작성  : 검토 결과, 회신, 결론 → 사람이 채운다
"""

from datetime import datetime

import pandas as pd

import config
from integrity import reconcile
from jet_rules import apply_rules, RULE_NAMES, RULES_VERSION
from ledger_data import load_lines, load_trial_balance, load_users, load_counterparties, to_entries
import inquiry_drafter
import narrative_review
from masking import Masker, unmask
from prompts import DEFAULT_NARRATIVE_PROMPT, DEFAULT_INQUIRY_PROMPT

NO_DATA = "데이터 없음"

# ===== 열 묶음 (Excel 색칠·Streamlit 화면 배치에 같이 쓴다) =====
AUDITOR_ONLY_COLS = ["선별 기준", "선별 사유", "AI 적요 분류", "AI 인용 문구", "AI 제시 계정", "AI 판단 이유",
                     "물어볼 사실"]
CLIENT_COLS = ["회사 발송 문안", "요청 증빙"]
AUDITOR_INPUT_COLS = ["검토 결과", "수정 문안", "회사 회신", "감사인 결론", "검토자"]
REVIEW_CHOICES = ("발송", "수정 후 발송", "보류")                      # 검토 결과 선택지
CONCLUSION_CHOICES = ("이상 없음", "추가 절차 필요", "수정 사항 있음")  # 감사인 결론 선택지

ENTRY_COLS = ["전표번호", "전기일", "입력일시", "입력자", "승인자", "구분", "금액", "적요"]


# ===== 입력 모으기 =====
def load_inputs(narrative_prompt=DEFAULT_NARRATIVE_PROMPT, inquiry_prompt=DEFAULT_INQUIRY_PROMPT):
    """조서에 필요한 결과를 한 번에 모은다. AI 결과 파일이 없으면 None (→ 표에 '데이터 없음')."""
    lines, tb = load_lines(), load_trial_balance()
    report = reconcile(lines, tb)
    inputs = {"data_dir": config.DATA_DIR, "reconcile": report, "lines": lines,
              "narrative_prompt": narrative_prompt, "inquiry_prompt": inquiry_prompt,
              "result": None, "info": None, "narrative": None, "inquiries": None,
              "masker": Masker.from_reference(load_counterparties(), load_users())}
    if report["status"] != "PASS":
        return inputs        # 완전성이 안 맞으면 선별 결과를 만들지 않는다 (조서에는 대사 결과만)
    entries = to_entries(lines)
    inputs["result"], inputs["info"] = apply_rules(entries, lines, load_users(), load_counterparties())
    inputs["narrative"] = _read_csv(narrative_review.result_path(narrative_prompt))
    inputs["inquiries"] = _read_csv(inquiry_drafter.result_path(inquiry_prompt))
    return inputs


def _read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() else None


# ===== 표 만들기 =====
def overview_table(inputs):
    """조서 첫 장: 무엇을, 어떤 버전으로, 언제 돌렸나 (재수행 가능성)."""
    def model_of(df):
        return df["model"].iloc[0] if df is not None and len(df) else NO_DATA
    r = inputs["result"]
    rows = [
        ("작성 시각", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("데이터 폴더", inputs["data_dir"]),
        ("회계기간", f"{config.FISCAL_YEAR_START} ~ {config.FISCAL_YEAR_END}"),
        ("완전성 대사", inputs["reconcile"]["status"]),
        ("선별 기준 버전", RULES_VERSION),
        ("적요 검토 지침서", inputs["narrative_prompt"] if inputs["narrative"] is not None else NO_DATA),
        ("질의 문안 지침서", inputs["inquiry_prompt"] if inputs["inquiries"] is not None else NO_DATA),
        ("AI 모델 (적요 / 질의)", f"{model_of(inputs['narrative'])} / {model_of(inputs['inquiries'])}"),
        ("당기 전표 수", NO_DATA if r is None else int((r["population"] == "당기").sum())),
        ("선별 전표", NO_DATA if r is None else int(r["selected"].sum())),
        ("참고 목록", NO_DATA if r is None else int(r["reference"].sum())),
        ("AI 적요 의심", NO_DATA if inputs["narrative"] is None else len(narrative_flags(inputs["narrative"]))),
        ("질의 대상", NO_DATA if inputs["inquiries"] is None else len(inputs["inquiries"])),
        ("주의", "AI 결과는 감사인이 확인하기 전까지 초안이다. 결론은 감사인이 내린다."),
    ]
    return pd.DataFrame(rows, columns=["항목", "값"])


def reconcile_table(inputs):
    return pd.DataFrame([{"코드": c["code"], "검사": c["name"], "결과": c["result"], "내용": c["detail"]}
                         for c in inputs["reconcile"]["checks"]])


def criteria_table(info=None):
    """선별 기준과 감사인이 정한 값 (가중치, 단독 여부, 회사에 물어볼 사실, 건수)."""
    counts = (info or {}).get("rule_counts", {})
    not_applied = set((info or {}).get("not_applied", []))
    rows = []
    for code, name in RULE_NAMES.items():
        rows.append({
            "코드": code, "기준": name,
            "가중치": config.RULE_WEIGHTS.get(code, 0),
            "단독 기준": "예" if code in config.STANDALONE_RULES else "",
            "해당 건수": "미적용" if code in not_applied else counts.get(code, 0),
            "회사에 물어볼 사실": config.RULE_TOPICS.get(code, ""),
        })
    return pd.DataFrame(rows)


def settings_table():
    """조서에 남길 판단 값. 값이 바뀌면 결과가 바뀌므로 함께 기록한다."""
    rows = [
        ("전체 중요성", config.OVERALL_MATERIALITY), ("수행중요성", config.PERFORMANCE_MATERIALITY),
        ("선별 점수 기준", config.SELECTION_MIN_SCORE),
        ("승인 한도", ", ".join(f"{k} {'무제한' if v is None else f'{v:,.0f}'}" for k, v in config.APPROVAL_LIMITS.items())),
        ("한도 바로 아래 비율", config.JUST_BELOW_LIMIT_RATIO),
        ("라운드 금액 단위", config.ROUND_AMOUNT_UNIT), ("드문 사용자 (연간 수기 전표 이하)", config.RARE_USER_MAX_ENTRIES),
        ("신규 거래처 (등록 후 일수 / 최소 금액)", f"{config.NEW_COUNTERPARTY_DAYS}일 / {config.NEW_COUNTERPARTY_MIN_AMOUNT:,.0f}"),
        ("벤포드 (최소 줄 수 / Z / MAD)", f"{config.BENFORD_MIN_LINES} / {config.BENFORD_Z} / {config.BENFORD_MAD}"),
    ]
    return pd.DataFrame(rows, columns=["설정", "값"])


def _entry_cols(df):
    out = pd.DataFrame({
        "전표번호": df["je_id"], "전기일": df["posting_date"].astype(str),
        "입력일시": df["entry_datetime"].astype(str), "입력자": df["preparer_id"], "승인자": df["approver_id"],
        "구분": df["source"], "금액": df["amount"], "적요": df["description"],
    })
    return out.reset_index(drop=True)


def _rule_names(codes):
    return " / ".join(RULE_NAMES[c] for c in codes)


def selection_table(result, reference=False):
    """선별 목록(reference=False) 또는 참고 목록(True)."""
    df = result[result["reference"]] if reference else result[result["selected"]]
    out = _entry_cols(df)
    out["걸린 기준"] = df["rules"].map(_rule_names).values
    out["점수"] = df["score"].values
    if not reference:
        out["선별 사유"] = df["selection_reason"].values
    return out


def narrative_flags(narrative):
    """AI 가 의심으로 분류했고 Python 검증(인용 대조 등)을 통과한 것만."""
    return narrative[(narrative["status"] == "유효") & (narrative["category"] != "정상")]


def narrative_table(narrative, result):
    """AI 적요 의심 목록 + 검증 실패(사람이 직접 봐야 하는 것)."""
    if narrative is None:
        return pd.DataFrame({"안내": [f"적요 검토 결과 {NO_DATA} — narrative_review.py 를 먼저 실행"]})
    df = narrative[(narrative["status"] != "유효") | (narrative["category"] != "정상")].copy()
    selected = set(result.loc[result["selected"], "je_id"])
    return pd.DataFrame({
        "전표번호": df["je_id"], "적요": df["description"],
        "AI 분류": df["category"].where(df["status"] == "유효", "확인 불가"),
        "AI 인용 문구": df["quote"], "AI 제시 계정": df["expected_account"], "AI 판단 이유": df["reason"],
        "확신도": df["confidence"], "검증 메모": df["check_note"],
        "기준 선별에도 포함": df["je_id"].map(lambda j: "예" if j in selected else ""),
    }).reset_index(drop=True)


def inquiry_table(inquiries, narrative, result, masker=None):
    """질의 검토표: 한 줄에 '왜 물었나(감사인 전용) → 무엇을 보내나(회사 발송) → 감사인 판단'.

    질의 파일에는 AI 적요 분류 이름만 있으므로, 인용 문구·이유는 적요 검토 결과에서 전표번호로 붙인다.
    """
    if inquiries is None:
        return pd.DataFrame({"안내": [f"질의 문안 {NO_DATA} — inquiry_drafter.py 를 먼저 실행"]})
    q = inquiries.copy()
    flags = (narrative_flags(narrative).set_index("je_id") if narrative is not None
             else pd.DataFrame(columns=["quote", "expected_account", "reason"]))
    reason_of = result.set_index("je_id")["selection_reason"]

    def flag(j, col):
        return flags.at[j, col] if j in flags.index else ""

    out = pd.DataFrame({"전표번호": q["je_id"]})
    out = out.merge(_entry_cols(result[result["je_id"].isin(set(q["je_id"]))]), on="전표번호", how="left")
    # --- 감사인 전용 ---
    out["선별 기준"] = q["criteria"].values
    out["선별 사유"] = q["je_id"].map(lambda j: reason_of.get(j, "") or "AI 적요 의심만").values
    out["AI 적요 분류"] = q["narrative_category"].values
    out["AI 인용 문구"] = q["je_id"].map(lambda j: flag(j, "quote")).values
    out["AI 제시 계정"] = q["je_id"].map(lambda j: flag(j, "expected_account")).values
    out["AI 판단 이유"] = q["je_id"].map(lambda j: flag(j, "reason")).values
    out["물어볼 사실"] = q["topics"].values
    # --- 회사 발송 ---
    # 초안이 아니면(검증 실패) 문안을 비우고 이유를 남긴다 → 감사인이 직접 작성
    is_draft = (q["status"] == "초안").values
    desc_of = result.set_index("je_id")["description"]
    texts = []
    for je, t, ok, note in zip(q["je_id"], q["question_filled"], is_draft, q["check_note"]):
        if not ok:
            texts.append(f"[직접 작성 필요: {note}]")
            continue
        # 예전에 만든 결과 파일에는 '[거래처]'가 남아 있을 수 있어 한 번 더 되돌린다
        left = 0
        if masker is not None:
            t, left = unmask(t, desc_of.get(je, ""), masker)
        texts.append(f"[가린 이름이 남아 있음 — 수정 후 발송] {t}" if left else t)
    out["회사 발송 문안"] = texts
    out["요청 증빙"] = q["requested_evidence"].values
    # --- 감사인 작성 (빈 칸) ---
    for c in AUDITOR_INPUT_COLS:
        out[c] = ""
    return out


def client_export(review):
    """회사에 보낼 파일: 전표번호 + 회사 발송 칸만.

    감사인 전용 칸을 '빼는' 방식이 아니라 회사 발송 칸만 '고르는' 방식이다.
    → 나중에 감사인 전용 칸을 새로 추가해도 실수로 회사에 나가지 않는다.
    검토 결과가 '보류'인 전표는 빼고, '수정 문안'이 있으면 그 문안을 보낸다.
    """
    out = review.copy()
    if "검토 결과" in out.columns:
        out = out[out["검토 결과"] != "보류"]
        edited = out["수정 문안"].fillna("").str.strip()
        out["회사 발송 문안"] = edited.where(edited != "", out["회사 발송 문안"])
    return out[["전표번호"] + CLIENT_COLS].reset_index(drop=True)
