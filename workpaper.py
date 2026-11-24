"""
workpaper.py — 전표 테스트 결과를 Excel 감사조서로 만든다 [PY, AI 호출 없음]

표 내용은 review_view.py 가 만들고, 이 파일은 "엑셀에 어떻게 보이게 할지"(서식)만 맡는다.
→ 나중에 Streamlit 화면을 만들어도 같은 review_view 함수를 쓰므로 조서와 화면 내용이 같다.

시트
  0 읽는 법      처음 보는 사람용 설명·색 범례 (화면 설명과 같은 문구)
  1 개요         무엇을 어떤 버전·설정으로 돌렸나 (재수행 가능성)
  2 완전성 대사  분개장 ↔ 시산표 (맞지 않으면 나머지 시트를 만들지 않음)
  3 선별 기준표  기준별 가중치·단독 여부·건수·회사에 물어볼 사실
  4 선별 목록 / 5 참고 목록 / 6 AI 적요 검토
  7 질의 검토    한 줄 = 왜 물었나(감사인 전용) → 회사 발송 문안 → 감사인 판단
  8 벤포드       이탈 계정 (있을 때만)

실행:
  python workpaper.py --data data_test2
  → output/JET_workpaper_data_test2.xlsx  (.gitignore 의 *.xlsx 로 저장소에 올라가지 않음)
"""

import argparse
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import config
import review_view as V
from prompts import DEFAULT_NARRATIVE_PROMPT, DEFAULT_INQUIRY_PROMPT

OUTPUT = Path("output")

# 색 규칙 (화면 app.py 도 같은 색을 씀) — 역할이 다른 요소는 다르게 보이게
FILL = {
    "header": PatternFill("solid", fgColor="D9D9D9"),         # 일반 결과 표 머리글
    "auditor_only": PatternFill("solid", fgColor="EDEDED"),   # 회색: 감사인 전용(내부용)
    "client": PatternFill("solid", fgColor="DDEBF7"),         # 파랑: 회사 발송
    "input": PatternFill("solid", fgColor="FFF2CC"),          # 노랑: 감사인이 할 일
    "must": PatternFill("solid", fgColor="FADBD8"),           # 연한 장미: ⚠ 통제 우회·유용 의심
    "setting": PatternFill("solid", fgColor="E2EFDA"),        # 연한 초록: 기준표·설정값
}
MUST_FONT = Font(bold=True, color="9B2C2C")
GROUP_TITLE = {
    "auditor_only": "감사인 전용 (내부용) — 회사 전달 금지",
    "client": "회사 발송 (이 칸만 회사로 나감)",
    "input": "👤 감사인이 할 일",
}
THIN = Border(*(Side(style="thin", color="BFBFBF"),) * 4)
COL_WIDTH = {"금액": 16, "입력일시": 19, "전기일": 12}   # 줄바꿈 없이 넓이만
WIDE_COLS = {"위험 종류": 20, "통제 우회·유용 근거": 24, "설명": 100, "적요": 30, "선별 기준": 30, "선별 사유": 24, "AI 판단 이유": 36, "물어볼 사실": 34,
             "회사 발송 문안": 60, "수정 문안": 40, "회사 회신": 40, "내용": 60, "값": 50,
             "회사에 물어볼 사실": 36, "걸린 기준": 36, "AI 인용 문구": 28, "검증 메모": 30, "안내": 60}


def write_table(ws, df, start_row=1, group_of=None, header="header"):
    """표를 시트에 쓴다.
    group_of: 열 이름 → 묶음 (질의 시트에서 열 색을 다르게 칠할 때)
    header  : 머리글 색 ("setting" = 기준표·설정값처럼 결과가 아닌 표)
    '위험 종류'가 ⚠ 인 줄은 전표번호·위험 종류·근거 칸을 장미색으로 강조한다.
    """
    group_of = group_of or {}
    cols = list(df.columns)
    must_col = cols.index(V.RISK_COL) if V.RISK_COL in cols else None
    paint = [1] + [cols.index(c) + 1 for c in (V.RISK_COL, V.REASON_COL) if c in cols]
    for c, name in enumerate(df.columns, 1):
        cell = ws.cell(row=start_row, column=c, value=name)
        cell.font = Font(bold=True)
        cell.fill = FILL[group_of[name]] if name in group_of else FILL[header]
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell.border = THIN
        ws.column_dimensions[get_column_letter(c)].width = WIDE_COLS.get(name, COL_WIDTH.get(name, max(10, len(str(name)) * 2)))
    for r, row in enumerate(df.itertuples(index=False), start_row + 1):
        for c, (name, value) in enumerate(zip(df.columns, row), 1):
            cell = ws.cell(row=r, column=c, value=_plain(value))
            cell.alignment = Alignment(wrap_text=name in WIDE_COLS, vertical="top")
            cell.border = THIN
            if name == "금액":
                cell.number_format = "#,##0"
            if name in group_of:
                cell.fill = FILL[group_of[name]]
        if must_col is not None and str(row[must_col]).startswith("⚠"):
            for c in paint:
                ws.cell(row=r, column=c).fill = FILL["must"]
                ws.cell(row=r, column=c).font = MUST_FONT
    ws.freeze_panes = ws.cell(row=start_row + 1, column=2)
    if len(df):
        ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(df.columns))}{start_row + len(df)}"


def _plain(v):
    """엑셀이 받을 수 있는 값으로 (numpy 숫자·목록 등)."""
    if hasattr(v, "item"):
        return v.item()
    if isinstance(v, (list, set, frozenset)):
        return ", ".join(map(str, sorted(v)))
    return v


def add_group_row(ws, columns, group_of):
    """질의 시트 맨 위 줄: 열 묶음 제목을 합친 칸으로 표시."""
    c = 1
    while c <= len(columns):
        g = group_of.get(columns[c - 1])
        end = c
        while end < len(columns) and group_of.get(columns[end]) == g:
            end += 1
        if g:
            ws.merge_cells(start_row=1, start_column=c, end_row=1, end_column=end)
            cell = ws.cell(row=1, column=c, value=GROUP_TITLE[g])
            cell.fill, cell.font = FILL[g], Font(bold=True)
            cell.alignment = Alignment(horizontal="center")
        c = end + 1


def add_choices(ws, column_index, choices, first_row, last_row):
    """감사인이 고를 칸에 드롭다운 (자유 입력 대신 정해진 값 → 나중에 집계 가능)."""
    dv = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True)
    col = get_column_letter(column_index)
    dv.add(f"{col}{first_row}:{col}{max(first_row, last_row)}")
    ws.add_data_validation(dv)


def write_guide(ws):
    """'0 읽는 법' 시트: 처음 보는 사람용 설명 + 색 범례 (화면 설명과 같은 문구)."""
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 110
    ws.cell(row=1, column=1, value="JET 감사조서 — 읽는 법").font = Font(bold=True, size=14)
    r = 3
    ws.cell(row=r, column=1, value="색의 뜻").font = Font(bold=True)
    for key, text in (("must", "⚠ 통제 우회·유용 의심 — 점수와 상관없이 먼저 검토"), ("input", "👤 감사인이 할 일 — 사람이 입력·판단"),
                      ("auditor_only", "감사인 전용(내부용) — 회사 전달 금지"), ("client", "회사 발송 — 이 칸만 회사로 나감"),
                      ("setting", "📘 기준표·설정값 — 결과가 아니라 감사인이 정한 값")):
        r += 1
        ws.cell(row=r, column=1).fill = FILL[key]
        ws.cell(row=r, column=2, value=text)
    for title, body in V.GUIDE.values():
        r += 2
        head = ws.cell(row=r, column=1, value=title)
        head.font, head.alignment = Font(bold=True), Alignment(vertical="top", wrap_text=True)
        text = body.replace("**", "").replace("`", "")
        ws.cell(row=r, column=2, value=text).alignment = Alignment(wrap_text=True, vertical="top")
        # 줄 수 = 줄바꿈 + 긴 줄이 접히는 수 (한글은 영문보다 넓어 한 줄에 약 60자)
        n_lines = sum(1 + len(part) // 60 for part in text.split("\n"))
        ws.row_dimensions[r].height = 16 * n_lines + 6
    r += 2
    ws.cell(row=r, column=1, value="👤 감사인이 할 일").font = Font(bold=True)
    for text in V.TODO.values():
        ws.cell(row=r, column=2, value=text).fill = FILL["input"]
        r += 1


def build_workbook(inputs):
    wb = Workbook()
    write_guide(wb.active)
    wb.active.title = "0 읽는 법"
    ws = wb.create_sheet("1 개요")
    write_table(ws, V.overview_table(inputs))
    write_table(ws, V.settings_table(), start_row=len(V.overview_table(inputs)) + 3, header="setting")
    write_table(wb.create_sheet("2 완전성 대사"), V.reconcile_table(inputs))

    result = inputs["result"]
    if result is None:        # 완전성 대사 실패 → 선별하지 않은 상태 그대로 조서에 남김
        return wb

    write_table(wb.create_sheet("3 선별 기준표"), V.criteria_table(inputs["info"]), header="setting")
    write_table(wb.create_sheet("4 선별 목록"), V.selection_table(result))
    write_table(wb.create_sheet("5 참고 목록"), V.selection_table(result, reference=True))
    write_table(wb.create_sheet("6 AI 적요 검토"), V.narrative_table(inputs["narrative"], result))

    # 질의 검토: 1행 묶음 제목, 2행 열 이름, 3행부터 전표
    q = V.inquiry_table(inputs["inquiries"], inputs["narrative"], result, inputs["masker"])
    q = V.apply_decisions(q, inputs.get("decisions"))      # 화면에서 저장한 감사인 입력 → 노란 칸
    ws = wb.create_sheet("7 질의 검토")
    group_of = {**{c: "auditor_only" for c in V.AUDITOR_ONLY_COLS},
                **{c: "client" for c in V.CLIENT_COLS},
                **{c: "input" for c in V.AUDITOR_INPUT_COLS}}
    group_of = {c: g for c, g in group_of.items() if c in q.columns}
    add_group_row(ws, list(q.columns), group_of)
    write_table(ws, q, start_row=2, group_of=group_of)
    ws.freeze_panes = "B3"
    if "검토 결과" in q.columns:
        cols = list(q.columns)
        add_choices(ws, cols.index("검토 결과") + 1, V.REVIEW_CHOICES, 3, len(q) + 2)
        add_choices(ws, cols.index("감사인 결론") + 1, V.CONCLUSION_CHOICES, 3, len(q) + 2)

    benford = inputs["info"]["benford"]
    if len(benford):
        write_table(wb.create_sheet("8 벤포드"), benford)
    return wb


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=config.DATA_DIR, help="data | data_test | data_test2")
    parser.add_argument("--narrative-prompt", default=DEFAULT_NARRATIVE_PROMPT)
    parser.add_argument("--inquiry-prompt", default=DEFAULT_INQUIRY_PROMPT)
    args = parser.parse_args()
    config.DATA_DIR = args.data

    inputs = V.load_inputs(args.narrative_prompt, args.inquiry_prompt)
    wb = build_workbook(inputs)
    OUTPUT.mkdir(exist_ok=True)
    path = OUTPUT / f"JET_workpaper_{config.DATA_DIR}.xlsx"
    try:
        wb.save(path)
    except PermissionError:
        print(f"[중단] {path} 가 엑셀에서 열려 있어 저장할 수 없습니다. 파일을 닫고 다시 실행하세요.")
        return
    print(f"감사조서 저장: {path}  (시트 {len(wb.sheetnames)}개: {', '.join(wb.sheetnames)})")
    if inputs["result"] is None:
        print("완전성 대사가 맞지 않아 개요·대사 시트만 만들었습니다.")
    for name, key in (("적요 검토", "narrative"), ("질의 문안", "inquiries")):
        if inputs[key] is None:
            print(f"참고: {name} 결과 파일이 없어 해당 시트에 '데이터 없음'으로 표시했습니다.")


if __name__ == "__main__":
    main()
