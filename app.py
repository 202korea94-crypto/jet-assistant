"""
app.py — 질의 검토 화면 (Streamlit) [AI 호출 없음]

설계: docs/SCREEN_DESIGN.md
  - 표는 review_view.py 가 만든다 (Excel 조서와 같은 함수 → 화면과 조서 내용이 같음)
  - 역할이 다른 요소는 다르게 보인다 (색 규칙은 workpaper.FILL 과 같음)
      ⚠ 통제 우회·유용 의심(장미) / 👤 감사인이 할 일(노랑) / 내부용(회색) / 회사 발송(파랑) / 📘 기준표·설정값(초록)
  - 처음 보는 사람용 설명은 탭마다 접힌 상자(❓)로 — 문구는 review_view.GUIDE (조서 '0 읽는 법'과 같음)
  - 감사인 입력은 output/review_decisions_{데이터}.csv 에 저장 → workpaper.py 가 조서 노란 칸에 넣음
  - 회사 원자료는 읽기만 한다

실행:
  streamlit run app.py
"""

import html
import io
import re

import streamlit as st

import config
import review_view as V
from prompts import DEFAULT_NARRATIVE_PROMPT, DEFAULT_INQUIRY_PROMPT
from workpaper import build_workbook, FILL

COLOR = {k: "#" + f.fgColor.rgb[-6:] for k, f in FILL.items()}      # 엑셀과 같은 색
BORDER = {"auditor_only": "#A6A6A6", "client": "#5B9BD5", "input": "#E0A800", "must": "#C0504D", "setting": "#70AD47"}
DATA_CHOICES = ["data_test2", "data_test", "data"]

st.set_page_config(page_title="JET 질의 검토", layout="wide")


# ===== 데이터 읽기 =====
@st.cache_resource(show_spinner="전표를 읽고 선별 기준을 적용하는 중…")
def get_inputs(data_dir, narrative_prompt, inquiry_prompt):
    """대사·선별은 시간이 걸리므로 한 번만 계산 (데이터·지침서가 바뀌면 다시)."""
    config.DATA_DIR = data_dir
    return V.load_inputs(narrative_prompt, inquiry_prompt)


# ===== 화면 부품 (역할별로 모양을 다르게) =====
def box(kind, title, body_html=""):
    """색 상자. 왼쪽 굵은 선으로 역할을 한눈에 구분 (배경색만으로는 비슷해 보일 수 있어서)."""
    st.markdown(
        f'<div style="background:{COLOR[kind]};border-left:6px solid {BORDER[kind]};'
        f'padding:10px 14px;border-radius:6px;margin:6px 0">'
        f'<b>{html.escape(title)}</b>{body_html}</div>', unsafe_allow_html=True)


def line(label, value):
    value = value if str(value).strip() else "—"
    return f'<div style="margin-top:4px"><span style="color:#595959">{html.escape(label)}</span> ' \
           f'{html.escape(str(value))}</div>'


def guide(key, expanded=False):
    """❓ 처음 보는 분을 위한 설명 (접힌 상자)."""
    title, body = V.GUIDE[key]
    with st.expander(f"❓ {title}", expanded=expanded):
        # 마크다운은 줄바꿈 한 번을 무시하므로, 한 번짜리 줄바꿈은 강제 줄바꿈("  \n")으로
        st.markdown(re.sub(r"(?<!\n)\n(?!\n)", "  \n", body))


def todo(key):
    """👤 감사인이 할 일 (노란 상자) — 사람이 꼭 해야 하는 일."""
    box("input", "👤 감사인이 할 일", f'<div style="margin-top:4px">{html.escape(V.TODO[key])}</div>')


def result_table(df, key=None):
    """결과 표 (정렬·필터 가능). 위험 종류가 ⚠ 인 줄은 연한 장미색, 금액은 쉼표 (숫자는 유지해 정렬 가능).
    key 를 주면 줄을 고를 수 있고, 고른 줄의 전표 상세를 표 아래에 보여 준다."""
    style = df.style
    if V.RISK_COL in df.columns:
        style = style.apply(lambda r: [f"background-color:{COLOR['must']}" if str(r[V.RISK_COL]).startswith("⚠")
                                       else ""] * len(r), axis=1)
    money = {c: "{:,.0f}" for c in ("금액", "차변", "대변") if c in df.columns}
    if money:
        style = style.format(money)
    if key is None:
        st.dataframe(style, hide_index=True)
        return
    st.caption("👉 줄 왼쪽 칸을 누르면 아래에 전표 상세(분개·기준의 뜻·입력자·승인자)가 열립니다.")
    event = st.dataframe(style, hide_index=True, on_select="rerun", selection_mode="single-row", key=key)
    rows = event.selection.rows
    if rows and "전표번호" in df.columns:
        show_detail(df.iloc[rows[0]]["전표번호"], key)


def show_detail(je, key):
    """🔎 전표 상세: 표에서 고른 전표를 파고든다 (분개 줄, 기준의 뜻, 위험 종류, 입력자·승인자)."""
    d = V.entry_detail(je, inputs)
    e = d["entry"]
    with st.container(border=True):
        st.markdown(f"### 🔎 전표 상세 — {je} · {d['score']}점 · {d['status']}")
        if d["risk"] == V.OVERRIDE:
            box("must", f"{V.OVERRIDE} — {d['reason']}",
                '<div style="margin-top:4px">신호가 하나여도, 사실이면 그 자체로 통제가 뚫린 것입니다. 점수와 상관없이 먼저 검토하세요.</div>')
        elif d["risk"]:
            st.caption(f"위험 종류: {d['risk']}")
        st.markdown(f"{e['posting_date']} 전기 · {e['entry_datetime']} 입력 · {e['source']} · **{int(e['amount']):,}원** · "
                    f"적요: **{e['description'] or '(없음)'}**")

        c1, c2 = st.columns([1.8, 1], gap="large")
        with c1:
            st.markdown("**분개**")
            result_table(d["journal"])
            st.markdown("**걸린 기준과 뜻**")
            if len(d["rules"]):
                result_table(d["rules"].rename(columns={"위험 종류": V.RISK_COL}))
            else:
                st.caption("걸린 기준 없음")
            if d["ai"]:
                box("auditor_only", "AI 적요 판단 (내부용)",
                    line("분류", d["ai"]["category"]) + line("인용 (AI가 본 가린 적요)", d["ai"]["quote"])
                    + line("제시 계정", d["ai"]["expected_account"]) + line("판단 이유", d["ai"]["reason"]))
        with c2:
            for p in d["people"]:
                body = (line("이름 · 직위", f"{p['이름']} · {p['직위']} ({p['ID']})") + line("권한", p["권한"])
                        + line("퇴사일", p["퇴사일"])
                        + line("올해 입력 전표", f"{p['올해 입력 전표']:,}건 (수기 {p['그중 수기']:,} · 선별 {p['그중 선별']})")
                        + line("올해 승인 전표", f"{p['올해 승인 전표']:,}건")
                        + line("이 사람이 입력한 선별 전표", ", ".join(p["선별된 입력 전표"][:8])
                               + (" …" if len(p["선별된 입력 전표"]) > 8 else "")))
                if p["주의"]:
                    box("must", f"👤 {p['역할']} — ⚠ {p['주의']}", body)
                else:
                    box("auditor_only", f"👤 {p['역할']}", body)

        in_review = "전표번호" in review.columns and je in set(review["전표번호"])
        if in_review:
            if st.button("질의 검토 탭에서 이 전표 고르기", key=f"go_{key}_{je}"):
                st.session_state["selected_je"] = je
                st.toast(f"{je} 를 골라 두었습니다. '질의 검토' 탭을 누르세요.")
                st.rerun()      # 탭 전환은 화면을 다시 그리지 않으므로, 질의 목록에 선택을 반영하려면 지금 다시 그림
        else:
            st.caption("질의 대상이 아닌 전표입니다 (참고 목록 또는 기준 해당 없음).")


def setting_table(df, title):
    """📘 기준표·설정값: 결과 표와 다르게 정적인 표 + 초록 머리글 (결과가 아니라 감사인이 정한 값)."""
    head = "".join(f'<th style="background:{COLOR["setting"]};padding:6px 10px;text-align:left">'
                   f'{html.escape(str(c))}</th>' for c in df.columns)
    rows = "".join("<tr>" + "".join(f'<td style="padding:4px 10px;border-top:1px solid #E5E5E5">'
                                    f'{html.escape(str(v))}</td>' for v in r) + "</tr>"
                   for r in df.itertuples(index=False))
    st.markdown(
        f'<div style="border:1px solid {BORDER["setting"]};border-radius:6px;padding:10px 12px;margin:8px 0">'
        f'<div style="font-weight:600;margin-bottom:6px">📘 {html.escape(title)} '
        f'<span style="color:#595959;font-weight:400">— 결과가 아니라 감사인이 정한 값 (config.py)</span></div>'
        f'<table style="border-collapse:collapse;width:100%;font-size:0.9rem"><tr>{head}</tr>{rows}</table></div>',
        unsafe_allow_html=True)


# ===== 사이드바: 무엇을 볼지 + 색 범례 =====
with st.sidebar:
    st.header("JET 질의 검토")
    data_dir = st.selectbox("데이터 폴더", DATA_CHOICES, help="data_test2 = 두 번째 평가용 가상 데이터")
    narrative_prompt = st.text_input("적요 검토 지침서", DEFAULT_NARRATIVE_PROMPT)
    inquiry_prompt = st.text_input("질의 문안 지침서", DEFAULT_INQUIRY_PROMPT)
    st.markdown("**색의 뜻**")
    for kind, text in (("must", "⚠ 통제 우회·유용 의심"), ("input", "👤 감사인이 할 일"), ("auditor_only", "내부용 (회사 전달 금지)"),
                       ("client", "회사 발송"), ("setting", "📘 기준표·설정값")):
        st.markdown(f'<div style="background:{COLOR[kind]};border-left:6px solid {BORDER[kind]};'
                    f'padding:3px 8px;margin:3px 0;border-radius:4px;font-size:0.85rem">{text}</div>',
                    unsafe_allow_html=True)
    st.caption("AI 결과는 감사인이 확인하기 전까지 초안입니다. 결론은 감사인이 내립니다.")

try:
    inputs = get_inputs(data_dir, narrative_prompt, inquiry_prompt)
except FileNotFoundError as e:
    st.error(f"데이터 파일이 없습니다: {e}\n\n`python generate_ledger.py --variant test2` 로 먼저 만드세요.")
    st.stop()
config.DATA_DIR = data_dir            # 캐시를 거쳐도 저장 경로가 이 데이터 폴더를 가리키게

guide("overview")
if inputs["result"] is None:
    st.error("완전성 대사가 맞지 않아 선별을 진행하지 않았습니다.")
    result_table(V.reconcile_table(inputs))
    st.stop()

result = inputs["result"]
review = V.inquiry_table(inputs["inquiries"], inputs["narrative"], result, inputs["masker"])
review = V.apply_decisions(review, V.load_decisions())     # 저장된 입력은 매번 새로 읽음

n_sel, n_ref = int(result["selected"].sum()), int(result["reference"].sum())
tab_q, tab_sel, tab_nar, tab_info = st.tabs(["질의 검토", "선별 결과", "AI 적요 검토", "개요·대사"])

# ===== 질의 검토 =====
with tab_q:
    guide("inquiry")
    if "회사 발송 문안" not in review.columns:
        st.warning(review.iloc[0, 0])
        st.stop()

    done = int((review["검토 결과"] != "").sum())
    must_left = int(((review[V.RISK_COL] == V.OVERRIDE) & (review["검토 결과"] == "")).sum())
    todo("inquiry")
    st.progress(done / len(review), text=f"검토 {done}/{len(review)}건 · ⚠ 통제 우회·유용 의심 중 미검토 {must_left}건")

    left, right = st.columns([1.25, 2.4], gap="large")
    with left:
        status = st.radio("검토 상태", ["전체", "미검토", *V.REVIEW_CHOICES], horizontal=True)
        kind = st.radio("위험 종류", ["전체", V.OVERRIDE, V.PATTERN, V.NARR], horizontal=True)
        view = review
        if status == "미검토":
            view = view[view["검토 결과"] == ""]
        elif status != "전체":
            view = view[view["검토 결과"] == status]
        if kind != "전체":
            view = view[view[V.RISK_COL] == kind]
        if view.empty:
            st.info("조건에 맞는 전표가 없습니다.")
            st.stop()
        # 목록: 상태 기호 + ⚠(통제 우회·유용 의심) + 전표번호 + 점수 + 금액 + AI(적요 의심으로만 대상)
        mark = {"": "○", "발송": "✔", "수정 후 발송": "✎", "보류": "⏸"}
        labels = {r["전표번호"]: f'{mark.get(r["검토 결과"], "○")} {"⚠ " if r[V.RISK_COL] == V.OVERRIDE else ""}'
                                 f'{r["전표번호"]} · {r["점수"]}점 · {int(r["금액"]):,}원'
                                 + (" · AI" if r["선별 사유"] == "AI 적요 의심만" else "")
                  for _, r in view.iterrows()}
        st.caption(f"{len(view)}건 · 순서: ⚠ 통제 우회·유용 의심 → 점수 → 금액 · ○ 미검토 ✔ 발송 ✎ 수정 후 발송 ⏸ 보류 · "
                   "AI = 적요 의심으로만 대상")
        # 선택한 전표를 따로 기억: 저장하면 목록 글자(○→✔)가 바뀌어 Streamlit 이 선택을 초기화하기 때문
        options = list(labels)
        keep = st.session_state.get("selected_je")
        with st.container(height=620):     # 목록을 고정 높이 칸에 → 오른쪽 상세가 화면 위에 그대로 보임
            je = st.radio("전표", options, format_func=labels.get, label_visibility="collapsed",
                          index=options.index(keep) if keep in options else 0)
        st.session_state["selected_je"] = je

    row = review.set_index("전표번호").loc[je]
    with right:
        st.subheader(f"{je} · {row['점수']}점")
        if row[V.RISK_COL] == V.OVERRIDE:
            box("must", f"{V.OVERRIDE} — {row[V.REASON_COL]}",
                '<div style="margin-top:4px">신호가 하나여도, 사실이면 그 자체로 통제가 뚫린 것입니다 '
                '(경영진 통제 무시·직무분리·권한·자산 유용). 점수와 상관없이 먼저 검토하세요.</div>')
        else:
            st.caption(f"위험 종류: {row[V.RISK_COL]} — "
                       + ("이상해 보이지만 정상적인 이유가 흔한 신호가 겹친 전표 (점수 순으로 검토)"
                          if row[V.RISK_COL] == V.PATTERN else "기준에는 안 걸리고 AI가 적요에서 이상을 본 전표"))
        st.markdown(f'{row["전기일"]} 전기 · {row["입력일시"]} 입력 · 입력자 {row["입력자"]} / 승인자 {row["승인자"]} '
                    f'· {row["구분"]} · **{int(row["금액"]):,}원**')
        st.markdown(f"적요: **{row['적요']}**")

        # ① 왜 묻나 — 내부용
        ai = ""
        if row["AI 적요 분류"]:
            ai = (line("AI 적요 분류", row["AI 적요 분류"]) + line("AI 인용 (AI가 본 가린 적요)", row["AI 인용 문구"])
                  + line("AI 제시 계정", row["AI 제시 계정"]) + line("AI 판단 이유", row["AI 판단 이유"]))
        box("auditor_only", "① 왜 묻나 — 감사인 전용 (내부용) · 회사 전달 금지",
            line("선별 사유", row["선별 사유"]) + line("선별 기준", row["선별 기준"]) + ai
            + line("물어볼 사실", row["물어볼 사실"]))

        # ② 회사에 보낼 문안 + ③ 감사인이 할 일 (한 번에 저장)
        box("client", "② 회사에 보낼 문안 — 이 칸만 회사로 나갑니다", line("요청 증빙", row["요청 증빙"]))
        with st.form(f"form_{je}"):
            draft = row["회사 발송 문안"]
            text = st.text_area("문안 (AI 초안 — 고치면 '수정 문안'으로 저장)", row["수정 문안"] or draft, height=110)
            if draft.startswith("["):
                st.error("AI 초안을 그대로 보낼 수 없습니다. 문안을 직접 작성하거나 고쳐 주세요.")
            box("input", "③ 👤 감사인이 할 일 — 검토 결과를 고르고 저장")
            c1, c2 = st.columns(2)
            choices = ["", *V.REVIEW_CHOICES]
            decision = c1.radio("검토 결과", choices, horizontal=True,
                                index=choices.index(row["검토 결과"]) if row["검토 결과"] in choices else 0,
                                format_func=lambda v: v or "미정")
            reviewer = c2.text_input("검토자", row["검토자"])
            reply = st.text_area("회사 회신", row["회사 회신"], height=70)
            conclusions = ["", *V.CONCLUSION_CHOICES]
            conclusion = st.selectbox("감사인 결론", conclusions,
                                      index=conclusions.index(row["감사인 결론"]) if row["감사인 결론"] in conclusions else 0,
                                      format_func=lambda v: v or "미정")
            if st.form_submit_button("저장", type="primary"):
                edited = text.strip() if text.strip() != draft.strip() else ""
                V.save_decision(je, {"검토 결과": decision, "수정 문안": edited, "회사 회신": reply,
                                     "감사인 결론": conclusion, "검토자": reviewer})
                st.toast(f"{je} 저장했습니다")
                st.rerun()

        blocker = V.send_blocker(row.to_dict())          # 저장된 상태 기준
        st.caption(f"회사 발송 파일 포함 여부: {'포함' if not blocker else '제외 — ' + blocker}")

    # 내보내기
    st.divider()
    export = V.client_export(review)
    c1, c2 = st.columns(2)
    c1.download_button(f"회사 발송 파일 내보내기 ({len(export)}건, CSV)",
                       export.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"inquiries_to_client_{data_dir}.csv", mime="text/csv",
                       disabled=export.empty,
                       help="'발송'·'수정 후 발송'으로 검토한 전표만, 전표번호·문안·요청 증빙 칸만 들어갑니다.")
    buf = io.BytesIO()
    build_workbook({**inputs, "decisions": V.load_decisions()}).save(buf)
    c2.download_button("감사조서 내려받기 (Excel)", buf.getvalue(), file_name=f"JET_workpaper_{data_dir}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ===== 선별 결과: 결과 표 2개와 기준표를 다른 탭·다른 모양으로 =====
with tab_sel:
    guide("selection")
    guide("must_check")
    todo("selection")
    s1, s2, s3 = st.tabs([f"선별 {n_sel}건 · 질의 대상", f"참고 목록 {n_ref}건 · 질의 안 함", "📘 선별 기준표 (설정값)"])
    with s1:
        st.caption("단독 기준에 해당하거나 점수 3점 이상. 장미색 = ⚠ 통제 우회·유용 의심(먼저 검토), "
                   "하얀색 = 이상 패턴(그다음, 점수 순). 순서: 위험 종류 → 점수 → 금액")
        result_table(V.selection_table(result), key="sel")
    with s2:
        st.caption("약한 기준만 걸려 1~2점인 전표. 질의하지 않지만 '봤다'는 근거로 조서에 남깁니다.")
        result_table(V.selection_table(result, reference=True), key="ref")
    with s3:
        setting_table(V.criteria_table(inputs["info"]), "선별 기준표")

with tab_nar:
    guide("narrative")
    todo("narrative")
    result_table(V.narrative_table(inputs["narrative"], result), key="nar")

with tab_info:
    guide("reconcile")
    todo("reconcile")
    rec = V.reconcile_table(inputs)
    rec.insert(1, V.RISK_COL, rec["결과"].map(lambda v: "" if v == "PASS" else "⚠ 확인 필요"))
    result_table(rec)
    st.markdown("**실행 정보 (버전·건수)**")
    result_table(V.overview_table(inputs))      # 결과 기록이므로 기준표(초록)와 구분
    setting_table(V.settings_table(), "판단 설정값")
