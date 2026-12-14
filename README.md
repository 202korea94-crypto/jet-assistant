# JET Assistant — 감사인을 위한 전표 테스트 도우미

> 분개장 전체에서 위험 전표를 **재수행 가능한 기준**으로 선별하고,
> AI는 **적요 읽기와 질의 문안 작성**만 돕는다. 결론은 감사인이 내린다.

교육·포트폴리오용 프로토타입입니다. 데이터는 모두 가상 회사의 가상 분개장입니다.

![JET Assistant 개요](docs/overview.svg)

## 1분 요약

| 결과 | 근거 (`docs/EXPERIMENT_LOG.md`) |
|---|---|
| 심은 이상 **51/51** 탐지 (선별·참고 목록·AI 의심 중 하나) | 두 번째 평가용 데이터, 지침서 n3 (4장) |
| 기준으로 잡혀야 하는 이상 **44/44** 가 선별 또는 참고 목록에 | 개발용: 모집단 6,002건 → 선별 38 + 참고 92 (2-2) |
| AI 적요 검토: 숨긴 이상 **7/7**, 오탐 5건 / 정상 1,105건 | 두 번째 평가용, n3 (3-6) |
| 회사 발송 문안의 감사 절차 노출 **30 → 14 → 0건** | 질의 문안 q1 → q2 → q3 (5장) |

**만들며 배운 것**
1. **"말하지 마" 지시보다 입력에서 빼는 것이 확실하다** — 지시문(q2)은 노출을 절반만 줄였고, 선별 기준 이름 대신 '물어볼 사실'만 보내자(q3) 0건
2. **지침서 비교는 같은 데이터에서 나란히** — 같은 지침서(n2)의 오탐이 데이터에 따라 16건 vs 5건. 새 데이터에서만 돌렸다면 개선을 잘못 해석했을 것
3. **모든 검사를 통과해도 사람이 읽어야 보이는 문제가 있다** — q1 은 검사를 다 통과했지만 회사에 감사 절차를 알려 주고 있었다
4. 외부 검증 ([ai-eval-framework](https://github.com/202korea94-crypto/ai-eval-framework) F6): 기준 설명대로 재수행하는 도메인 규칙이 기존 테스트 104개가 놓친 버그 6개(예: 금요일을 주말로 봄)를 잡음

**AI와 코드의 역할 분리**
- 코드: 완전성 대사, 기준 23개 선별·점수, AI 답의 인용 문구 대조, 질의 문안의 숫자 채우기
- AI: 적요가 계정·금액과 맞는지 읽기, 질의 문장 쓰기 — 이름·거래처를 가린 적요만 받음
- 감사인: 질의 검토(발송 / 수정 후 발송 / 보류), 결론. 회사로는 검토한 전표의 번호·문안·증빙 칸만 나감

---

# 상세

## 왜 만드나
감사기준(KSA 240)은 경영진의 통제 무시 위험에 대응해 모든 감사에서 전표 테스트를 요구합니다.
실무의 어려움은 (1) 선별 건수가 너무 많고 (2) 적요는 사람이 읽어야 하며 (3) 조서 정리에 시간이 든다는 점입니다.

## 사용자와 경계
- 사용자: 감사팀 스태프·시니어. 결론은 감사인이 내린다.
- 회사 데이터는 읽기만 한다 (회사 장부를 고치거나 회사 업무를 만들지 않음 — 독립성).
- AI에는 선별 전표의 적요·계정명만 보내고, 금액·거래처·사람 이름은 가린다.

## 진행 상황
- [x] 가상 데이터 생성기 (`generate_ledger.py`) — 전표 6,100건, 심은 이상 51건
- [x] 완전성 대사 (`integrity.py`) — 맞지 않으면 선별 중단
- [x] 선별 기준 1차 18개 + 위험 점수 + 단독 기준 + 참고 목록 (`jet_rules.py`)
- [x] 정답지 대비 성능 측정 (`evaluate.py`)
- [x] 선별 기준 2차 (퇴사자 ID, 임원 입력, 특수관계자, 신규 거래처, 벤포드 — Z 검정 + Nigrini MAD)
- [x] 적요 검토 에이전트 (`narrative_review.py`) — 가리기, 40건씩 호출, Python 검증(인용 문구 대조·결론 단어 금지·누락 재요청)
- [x] 지침서 n2 + 자기모순 검사 (계정 불일치에는 맞는 계정을 쓰게 하고, 그 계정이 이미 전표에 있으면 버림)
- [x] 평가용 데이터 (`--variant test`) — 처음 보는 적요 표현으로 n1·n2 비교
- [x] 지침서 n3 — 두 번째 평가용 데이터에서 숨긴 이상 7/7, 오탐 5건 / 정상 1,105건 (n2: 6/7, 5건) — `docs/EXPERIMENT_LOG.md`
- [x] 질의 문안 에이전트 (`inquiry_drafter.py`) — AI는 문장만, 숫자는 Python이 채움 (자리표시자 밖 숫자·기준 누락·단정 표현 차단)
- [x] 질의 문안 q3 — 선별 기준 이름 대신 "물어볼 사실"만 AI에 보내 감사 절차 노출 30건(q1) → 14건(q2) → 0건(q3) — `docs/EXPERIMENT_LOG.md` 5장
- [x] 회사 발송 문안의 가린 이름 복원 — AI용으로 가린 `[거래처]`가 회사 문장에 남던 문제 (9건) 수정
- [x] Excel 감사조서 (`workpaper.py`) — 질의 시트 한 줄에 "왜 묻나(감사인 전용) → 회사 발송 문안 → 감사인 판단"을 색으로 구분
- [x] 질의 검토 화면 (`app.py`, Streamlit) — 설계: `docs/SCREEN_DESIGN.md`, 표는 조서와 같은 `review_view.py` 사용

## 화면
색 규칙: ⚠ 통제 우회·유용 의심(장미) · 👤 감사인이 할 일(노랑) · 내부용(회색) · 회사 발송(파랑) · 📘 기준표·설정값(초록). 탭마다 ❓ 설명 상자가 있어 처음 보는 사람도 읽을 수 있다 (`docs/SCREEN_DESIGN.md`).

**질의 검토** — 목록은 위험 종류(⚠ 먼저) → 점수 → 금액 순. 전표 하나를 고르면 ⚠ 통제 우회·유용 근거, ① 왜 묻나(내부용) ② 회사에 보낼 문안 ③ 감사인이 할 일이 한 화면에 나온다.
회사 문장에는 선별 기준을 쓰지 않으므로, 감사인은 ①에서 이유를 확인하고 ②를 고친다.

![질의 검토 화면](docs/images/screen_inquiry.png)

**Excel 감사조서** (`7 질의 검토` 시트, 일부 열 숨김) — 화면과 같은 표, 같은 색. 화면에서 저장한 판단이 노란 칸에 들어간다.

![감사조서 질의 시트](docs/images/workpaper_inquiry.png)

**선별 결과** — 선별 / 참고 목록 / 📘 선별 기준표를 각각 다른 탭·다른 모양으로. ⚠ 통제 우회·유용 의심 줄은 장미색, 이상 패턴은 하얀색 (점수와 위험 종류는 다른 축 — `docs/SCREEN_DESIGN.md`)

![선별 목록 화면](docs/images/screen_selection.png)

**전표 상세** — 선별·참고·AI 적요 표에서 줄을 고르면 분개, 걸린 기준과 뜻, 입력자·승인자(올해 입력·승인 건수, 퇴사 후 처리 경고)가 열린다. 질의 대상이면 버튼 하나로 질의 검토 화면으로 넘긴다.

![전표 상세](docs/images/screen_detail.png)

회사로 나가는 파일은 감사인이 '발송'·'수정 후 발송'으로 검토한 전표의 **전표번호·문안·요청 증빙 칸만** 담는다 (`client_export()`).

## 선별 방식 (감사인 판단 — `config.py`)
- **단독 기준**: 그 자체로 위험이 큰 기준(입력자=승인자, 드문 매출 계정 조합, 기초 역분개, 소급 입력, 승인 한도 바로 아래, 중복, 입력이 드문 사용자 등)은 하나만 걸려도 선별
- **점수**: 나머지 기준은 가중치를 더해 3점 이상이면 선별
- **참고 목록**: 약한 기준 하나만 걸린 전표는 버리지 않고 조서에 남김

## 실행
```
python -m pip install -r requirements.txt
python generate_ledger.py                  # data/      개발용 가상 데이터 (규칙·지침서를 고칠 때 보는 데이터)
python generate_ledger.py --variant test   # data_test/ 평가용 (정상 적요와 숨긴 이상의 표현이 다름)
python generate_ledger.py --variant test2  # data_test2/ 두 번째 평가용
python evaluate.py               # 완전성 대사 → 선별 → 정답지 대비 측정
python -m pytest tests           # 자동 테스트 (API 비용 없음, 가짜 AI 사용)

# AI 적요 검토 (API 비용 발생, .env 에 OPENAI_API_KEY 필요)
python api_connection_test.py
python narrative_review.py --max-batches 1               # 40건만 시험 (개발용, 지침서 n2)
python narrative_review.py                               # 나머지 (이어서 진행)
python evaluate.py --narrative --prompt n2               # 개발용 측정
python narrative_review.py --prompt n1 --data data_test  # 평가용: 개선 전
python narrative_review.py --prompt n2 --data data_test  # 평가용: 개선 후
python evaluate.py --narrative --prompt n1 --data data_test
python evaluate.py --narrative --prompt n2 --data data_test

# 질의 문안 (API 비용 발생) — 선별 전표 + 적요 의심 전표
python inquiry_drafter.py --data data_test2 --max-batches 1   # 기본 지침서 q3
python inquiry_drafter.py --data data_test2
python evaluate.py --data data_test2 --inquiry q3            # 초안 수·노출 표현 수

# 감사조서 (AI 호출 없음) → output/JET_workpaper_data_test2.xlsx
python workpaper.py --data data_test2

# 질의 검토 화면 (AI 호출 없음) → 브라우저에서 http://localhost:8501
streamlit run app.py
```
