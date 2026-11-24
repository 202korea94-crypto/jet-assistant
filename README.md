# JET Assistant — 감사인을 위한 전표 테스트 도우미

> 분개장 전체에서 위험 전표를 **재수행 가능한 기준**으로 선별하고,
> AI는 **적요 읽기와 질의 문안 작성**만 돕는다. 결론은 감사인이 내린다.

교육·포트폴리오용 프로토타입입니다. 데이터는 모두 가상 회사의 가상 분개장입니다.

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
- [ ] 질의 검토 화면 (Streamlit) — 설계: `docs/SCREEN_DESIGN.md`, 표는 조서와 같은 `review_view.py` 사용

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
```
