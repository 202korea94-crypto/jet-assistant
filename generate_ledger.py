"""
generate_ledger.py — 가상 회사의 1년치 분개장·시산표·사용자/거래처 목록 생성 [데이터 준비용]

왜 가상 데이터인가?
  실제 회사 분개장은 기밀이라 공개 데이터가 없다. 대신 "정상 거래 + 의도적으로 심은 이상 전표"로
  데이터를 만들면, 정답(어느 전표가 이상한지)을 알고 있으므로 선별 기준이 몇 개를 찾고 몇 개를
  잘못 고르는지 정확히 잴 수 있다.

만드는 파일 (data/ 폴더)
  ledger.csv          분개장 — 전표 한 줄(차변 또는 대변)이 한 행. 2025년 + 후속기간(2026년 1~2월)
  trial_balance.csv   2025년 시산표 — 기초, 당기 차변·대변 합계, 기말
  users.csv           사용자 목록 — 직위, 권한, 입사·퇴사일
  counterparties.csv  거래처 목록 — 고객/공급자, 특수관계자 여부, 등록일
  answer_key.csv      정답지 — 심어 둔 이상 전표 목록 (감사 프로그램은 읽지 않음, evaluate.py 전용)

두 가지 데이터
  python generate_ledger.py                  → data/       개발용 (시드 2025) — 규칙·지침서를 고칠 때 보는 데이터
  python generate_ledger.py --variant test   → data_test/  평가용 (시드 2026) — 정상 적요 문구와
                                                            '적요로만 보이는 이상' 문구가 개발용과 다르다.
  python generate_ledger.py --variant test2  → data_test2/ 두 번째 평가용 (시드 2027) — 평가용 결과를 보고
                                                            지침서를 다시 고쳤으므로, 또 처음 보는 표현으로 확인한다.
  개발용 데이터의 오탐을 보고 AI 지침서를 고치면, 같은 데이터로는 개선 효과가 부풀려진다.
  그래서 처음 보는 표현으로 만든 평가용 데이터에서 개선 전후를 비교한다.
"""

import argparse

from datetime import date, datetime, timedelta
from pathlib import Path
import csv
import math
import random

import config

# ===== 1. 기준 정보 =====
# 계정코드: (계정명, 분류). 분류는 시산표 정리용 (자산/부채/자본/수익/비용)
ACCOUNTS = {
    "101": ("현금", "자산"), "103": ("보통예금", "자산"), "108": ("외상매출금", "자산"),
    "109": ("대손충당금", "자산"), "114": ("단기대여금", "자산"), "120": ("미수금", "자산"),
    "134": ("가지급금", "자산"), "135": ("부가세대급금", "자산"), "150": ("제품", "자산"),
    "153": ("원재료", "자산"), "155": ("재고평가충당금", "자산"), "206": ("기계장치", "자산"),
    "207": ("감가상각누계액", "자산"),
    "251": ("외상매입금", "부채"), "253": ("미지급금", "부채"), "254": ("예수금", "부채"),
    "255": ("부가세예수금", "부채"), "257": ("가수금", "부채"), "260": ("단기차입금", "부채"),
    "262": ("미지급비용", "부채"), "279": ("판매보증충당부채", "부채"),
    "331": ("자본금", "자본"), "375": ("이익잉여금", "자본"),
    "404": ("제품매출", "수익"), "901": ("이자수익", "수익"), "930": ("잡이익", "수익"),
    "455": ("제품매출원가", "비용"), "801": ("급여", "비용"), "811": ("복리후생비", "비용"),
    "812": ("여비교통비", "비용"), "813": ("접대비", "비용"), "814": ("통신비", "비용"),
    "817": ("세금과공과", "비용"), "818": ("감가상각비", "비용"), "819": ("지급임차료", "비용"),
    "820": ("수선비", "비용"), "822": ("차량유지비", "비용"), "826": ("도서인쇄비", "비용"),
    "830": ("소모품비", "비용"), "831": ("지급수수료", "비용"), "835": ("대손상각비", "비용"),
    "951": ("이자비용", "비용"), "960": ("잡손실", "비용"),
}

# 사용자: id, 이름, 직위, 권한, 입사일, 퇴사일
USERS = [
    ("U01", "김지원", "회계 담당", "입력", "2019-03-02", ""),
    ("U02", "이서연", "회계 담당", "입력", "2021-07-01", ""),
    ("U03", "박민수", "구매 담당", "입력", "2018-01-15", ""),
    ("U04", "최유진", "영업 담당", "입력", "2020-05-11", ""),
    ("U05", "정현우", "회계팀장", "입력·승인", "2015-02-02", ""),
    ("U06", "한상철", "재무부장", "입력·승인", "2012-09-01", ""),
    ("U07", "강도윤", "CFO", "입력·승인", "2016-04-01", ""),
    ("U08", "SYSTEM", "시스템", "자동", "2015-01-01", ""),
    ("U09", "오세훈", "회계 담당", "입력", "2017-03-02", "2025-06-30"),     # 퇴사자
    ("U10", "윤하늘", "인턴", "입력", "2025-07-01", ""),                   # 입력이 드문 사용자
]
APPROVER_BY_LIMIT = [("U05", 100_000_000), ("U06", 1_000_000_000), ("U07", None)]

# 거래처: id, 이름, 구분, 특수관계자, 등록일
COUNTERPARTIES = [
    ("C001", "(주)대성산업", "고객", "N", "2016-03-10"), ("C002", "한결테크(주)", "고객", "N", "2017-06-01"),
    ("C003", "(주)미래정밀", "고객", "N", "2015-11-20"), ("C004", "동방전자(주)", "고객", "N", "2018-02-14"),
    ("C005", "(주)세진오토", "고객", "N", "2019-08-05"), ("C006", "(주)우성하이텍", "고객", "N", "2016-01-07"),
    ("C007", "청암산업(주)", "고객", "N", "2020-10-12"), ("C008", "(주)태광메카", "고객", "N", "2017-04-22"),
    ("C009", "(주)신화시스템", "고객", "N", "2021-03-30"), ("C010", "광명테크(주)", "고객", "N", "2018-09-17"),
    ("C016", "(주)한빛홀딩스", "고객", "Y", "2015-01-05"),                 # 특수관계자 (모회사)
    ("S001", "(주)동아소재", "공급자", "N", "2015-05-12"), ("S002", "삼영금속(주)", "공급자", "N", "2016-02-03"),
    ("S003", "(주)태성케미칼", "공급자", "N", "2017-07-19"), ("S004", "(주)경인부품", "공급자", "N", "2018-11-26"),
    ("S005", "한일물산(주)", "공급자", "N", "2019-01-08"), ("S006", "(주)정우설비", "공급자", "N", "2016-08-30"),
    ("S007", "(주)바른세무회계", "공급자", "N", "2015-03-01"), ("S008", "(주)오피스나라", "공급자", "N", "2017-02-15"),
    ("S009", "(주)한빛물류", "공급자", "Y", "2015-01-05"),                 # 특수관계자 (계열사)
    ("S010", "(주)스마트컨설팅", "공급자", "N", "2025-12-20"),            # 결산 직전 신규 등록
]
CUSTOMERS = [c[0] for c in COUNTERPARTIES if c[2] == "고객" and c[3] == "N"]
SUPPLIERS = ["S001", "S002", "S003", "S004", "S005"]                     # 원재료 공급자
CP_NAME = {c[0]: c[1] for c in COUNTERPARTIES}

# 경비 계정별 정상 적요 (수기 전표)
EXPENSE_TEMPLATES = {
    "811": ["직원 야근 식대", "사내 동호회 지원금", "직원 건강검진 비용", "회의 다과 구입", "명절 직원 선물 구입"],
    "812": ["부산 출장 교통비", "KTX 출장 비용", "업무 택시비", "광주 공장 출장 숙박비"],
    "813": ["{cp} 접대 식대", "{cp} 명절 선물", "{cp} 업무 협의 식사"],
    "814": ["{m}월 인터넷 요금", "{m}월 휴대폰 요금"],
    "817": ["재산세 납부", "자동차세 납부", "면허세 납부"],
    "820": ["공장 설비 수리", "사무실 보수 공사", "생산라인 부품 교체"],
    "822": ["업무용 차량 주유", "업무용 차량 정비", "업무용 차량 보험료"],
    "826": ["업무 도서 구입", "명함 인쇄", "카탈로그 인쇄"],
    "830": ["사무용품 구입", "프린터 토너 구입", "작업복 구입"],
    "831": ["세무 기장 수수료", "은행 송금 수수료", "소프트웨어 유지보수료", "법률 자문 수수료"],
}
# 평가용(test) 데이터의 정상 적요 — 개발용과 겹치지 않는 표현
EXPENSE_TEMPLATES_TEST = {
    "811": ["직원 생일 축하 케이크", "팀 회식비", "사내 체육대회 경품", "직원 독감 예방접종", "신입사원 환영 다과"],
    "812": ["대구 출장 항공료", "출장 렌터카 비용", "출장지 주차비", "울산 공장 출장 숙박비"],
    "813": ["{cp} 담당자 연말 선물", "{cp} 미팅 식대", "{cp} 경조사 화환"],
    "814": ["{m}월 전용회선 요금", "{m}월 팩스·전화 요금"],
    "817": ["환경개선부담금 납부", "주민세 납부", "교통유발부담금 납부"],
    "820": ["냉난방기 수리", "지게차 정비", "창고 지붕 방수 공사"],
    "822": ["업무용 차량 하이패스 충전", "업무용 차량 타이어 교체", "업무용 차량 세차"],
    "826": ["업무 매뉴얼 제본", "전문 잡지 구독", "포장 라벨 인쇄"],
    "830": ["청소용품 구입", "안전화 구입", "복사용지 구입"],
    "831": ["회계감사 보수", "특허 출원 대행 수수료", "채용 공고 수수료", "클라우드 서비스 이용료"],
}
# 두 번째 평가용(test2) 정상 적요 — 앞의 두 데이터와 겹치지 않는 표현
EXPENSE_TEMPLATES_TEST2 = {
    "811": ["전 직원 하계 휴가비 지원", "사내 카페 원두 구입", "직원 단체 상해보험료", "워크숍 숙박비", "야유회 도시락"],
    "812": ["제주 출장 항공권", "출장 시외버스 요금", "해외 박람회 출장 숙박비", "지방 현장 방문 유류비"],
    "813": ["{cp} 구매팀 송년회 후원", "{cp} 임원 오찬", "{cp} 개업 축하 화분"],
    "814": ["{m}월 클라우드 전화 요금", "{m}월 업무용 모바일 데이터 요금"],
    "817": ["도로점용료 납부", "등록면허세 납부", "사업소분 주민세 납부"],
    "820": ["컨베이어 벨트 교체", "공장 조명 LED 교체", "배수 펌프 수리"],
    "822": ["업무용 차량 엔진오일 교환", "업무용 차량 정기검사", "법인 차량 주차 정기권"],
    "826": ["사보 인쇄", "제품 설명서 인쇄", "법률 서적 구입"],
    "830": ["사무실 정수기 필터 교체", "포장용 박스 구입", "보호 장갑 구입"],
    "831": ["급여 대행 수수료", "번역 용역비", "시스템 보안 점검 수수료", "인증 심사 수수료"],
}
EXPENSE_RANGES = {   # 계정별 정상 금액 범위 (공급가액). 범위를 10배·100배로 잡아야 첫 자리 분포가 벤포드 법칙에 가까워진다
    "811": (50_000, 5_000_000), "812": (30_000, 3_000_000), "813": (50_000, 5_000_000),
    "814": (50_000, 500_000), "817": (100_000, 10_000_000), "820": (100_000, 10_000_000),
    "822": (20_000, 2_000_000), "826": (20_000, 2_000_000), "830": (20_000, 2_000_000),
    "831": (100_000, 10_000_000),
}
EXPENSE_COUNT = {"811": 220, "812": 200, "813": 120, "814": 24, "817": 20, "820": 60,
                 "822": 140, "826": 50, "830": 150, "831": 110}
# 입력자별 비중 (경비는 주로 회계 담당이 입력, 퇴사자는 상반기까지만)
EXPENSE_PREPARERS = ["U01", "U01", "U02", "U02", "U03", "U09"]


# ===== 2. 전표 만들기 도구 =====
class LedgerBuilder:
    """전표를 쌓아 두었다가 입력 시각 순서로 번호를 매겨 저장한다 (실제 시스템처럼 입력 순서대로 번호)."""

    def __init__(self, rng):
        self.rng = rng
        self.entries = []       # 전표 단위 dict
        self.anomalies = []     # (전표 dict, 이상 유형, 기대 기준, 기대 적요 판단, 설명)

    def add(self, posting_date, entry_dt, preparer, approver, source, lines, description, counterparty=""):
        """lines: [(계정코드, 차변, 대변)]. 차변 합계 = 대변 합계 여야 한다."""
        debit = sum(l[1] for l in lines)
        credit = sum(l[2] for l in lines)
        assert debit == credit, f"차대 불일치: {description} {debit} != {credit}"
        entry = {"posting_date": posting_date, "entry_dt": entry_dt, "preparer": preparer,
                 "approver": approver, "source": source, "lines": lines,
                 "description": description, "counterparty": counterparty}
        self.entries.append(entry)
        return entry

    def plant(self, entry, anomaly_type, expected_rules, expected_narrative, note):
        """이상 전표를 정답지에 등록한다."""
        self.anomalies.append((entry, anomaly_type, expected_rules, expected_narrative, note))
        return entry

    # 정상 입력 시각: 평일 업무시간, 전기일 당일 ~ 2영업일 뒤
    def office_time(self, posting_date, max_lag_days=2):
        d = posting_date + timedelta(days=self.rng.randint(0, max_lag_days))
        while d.weekday() >= 5 or d in config.HOLIDAYS:
            d += timedelta(days=1)
        return datetime(d.year, d.month, d.day, self.rng.randint(9, 17), self.rng.randint(0, 59))

    # 시스템 자동 전표: 매일 밤 23시 50분 일괄 반영
    @staticmethod
    def batch_time(posting_date):
        return datetime(posting_date.year, posting_date.month, posting_date.day, 23, 50)


def approver_for(amount):
    """회사 승인 한도 규정에 맞는 승인자."""
    for user, limit in APPROVER_BY_LIMIT:
        if limit is None or amount <= limit:
            return user
    return "U07"


def won(rng, low, high, unit=10):
    """현실적인 금액 (10원 단위).
    균등분포(모든 금액이 같은 확률)로 뽑으면 첫 자리 숫자가 1~9에 고르게 퍼져 벤포드 법칙을 따르지 않는다.
    실제 거래 금액은 대체로 벤포드 법칙(1로 시작하는 금액이 약 30%)을 따르므로, 로그 균등분포로 뽑는다."""
    value = math.exp(rng.uniform(math.log(low), math.log(high)))
    return max(low, min(high, int(value // unit) * unit))


def business_days(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5 and d not in config.HOLIDAYS:
            yield d
        d += timedelta(days=1)


def month_end(year, month):
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)


# ===== 3. 정상 거래 =====
def normal_transactions(b, start, end, scale=1.0, templates=EXPENSE_TEMPLATES):
    rng = b.rng
    days = list(business_days(start, end))
    n = lambda base: int(base * scale * len(days) / 250)
    monthly = {}          # (연, 월) → {"purchase": 원재료 매입액, "payable": 미지급금 발생액}
    vat = {"in": {}, "out": {}}   # 분기별 부가세 대급·예수

    def bucket(d):
        return monthly.setdefault((d.year, d.month), {"purchase": 0, "payable": 0})

    def quarter(d):
        return (d.year, (d.month - 1) // 3 + 1)

    def next_business(d):
        while d.weekday() >= 5 or d in config.HOLIDAYS:
            d += timedelta(days=1)
        return d

    # 매출 (영업 시스템 자동 전표) + 30~60일 뒤 수금
    for _ in range(n(1500)):
        d = rng.choice(days)
        cp = rng.choice(CUSTOMERS)
        supply = won(rng, 1_000_000, 100_000_000, 100)
        tax = supply // 10
        vat["out"][quarter(d)] = vat["out"].get(quarter(d), 0) + tax
        b.add(d, b.batch_time(d), "U08", "", "자동",
              [("108", supply + tax, 0), ("404", 0, supply), ("255", 0, tax)],
              f"{CP_NAME[cp]} {d.month}월 제품 매출", cp)
        pay_day = next_business(d + timedelta(days=rng.randint(30, 60)))
        if pay_day <= end:
            b.add(pay_day, b.batch_time(pay_day), "U08", "", "자동",
                  [("103", supply + tax, 0), ("108", 0, supply + tax)],
                  f"{CP_NAME[cp]} 매출대금 입금", cp)

    # 원재료 매입 (구매 시스템 자동) + 30일 뒤 지급
    for _ in range(n(1100)):
        d = rng.choice(days)
        cp = rng.choice(SUPPLIERS)
        supply = won(rng, 1_000_000, 100_000_000, 100)
        tax = supply // 10
        bucket(d)["purchase"] += supply
        vat["in"][quarter(d)] = vat["in"].get(quarter(d), 0) + tax
        b.add(d, b.batch_time(d), "U08", "", "자동",
              [("153", supply, 0), ("135", tax, 0), ("251", 0, supply + tax)],
              f"{CP_NAME[cp]} 원재료 매입", cp)
        pay_day = next_business(d + timedelta(days=30))
        if pay_day <= end:
            b.add(pay_day, b.batch_time(pay_day), "U08", "", "자동",
                  [("251", supply + tax, 0), ("103", 0, supply + tax)],
                  f"{CP_NAME[cp]} 매입대금 지급", cp)

    # 경비 (수기, 회계·구매 담당 입력, 한도에 맞는 승인자) → 다음 달 10일 일괄 지급
    for account, count in EXPENSE_COUNT.items():
        for _ in range(n(count)):
            d = rng.choice(days)
            preparer = rng.choice(EXPENSE_PREPARERS)
            if preparer == "U09" and d > date(2025, 6, 30):
                preparer = "U01"                    # 퇴사 후에는 다른 담당자가 입력
            low, high = EXPENSE_RANGES[account]
            supply = won(rng, low, high)
            # 세금과공과는 부가세 없음, 접대비는 매입세액 불공제 (부가가치세법) → 부가세대급금 없이 비용에 포함
            tax = 0 if account in ("817", "813") else supply // 10
            if tax:
                vat["in"][quarter(d)] = vat["in"].get(quarter(d), 0) + tax
            bucket(d)["payable"] += supply + tax
            cp = rng.choice(CUSTOMERS) if account == "813" else ""
            text = rng.choice(templates[account]).format(cp=CP_NAME.get(cp, ""), m=d.month)
            lines = [(account, supply, 0)] + ([("135", tax, 0)] if tax else []) + [("253", 0, supply + tax)]
            b.add(d, b.office_time(d), preparer, approver_for(supply + tax), "수기", lines, text, cp)

    # 월별 반복 거래
    months = sorted({(d.year, d.month) for d in days})
    for y, m in months:
        last = month_end(y, m)
        # 급여 (25일, 자동)
        pay = date(y, m, 25)
        while pay.weekday() >= 5 or pay in config.HOLIDAYS:
            pay -= timedelta(days=1)
        gross = won(rng, 380_000_000, 420_000_000, 1000)
        withheld = gross // 10
        b.add(pay, b.batch_time(pay), "U08", "", "자동",
              [("801", gross, 0), ("103", 0, gross - withheld), ("254", 0, withheld)], f"{m}월 급여 지급")
        # 원천세 납부 (다음 달 10일 무렵, 자동)
        tax_day = next_business(date(y, m, 10))
        b.add(tax_day, b.batch_time(tax_day), "U08", "", "자동",
              [("254", withheld, 0), ("103", 0, withheld)], f"{m}월 원천세 납부")
        # 임차료 (매월 첫 영업일 2천만 원 — 정상인데 라운드 금액이라 R04에 걸리는 예)
        rent_day = next(business_days(date(y, m, 1), last))
        b.add(rent_day, b.batch_time(rent_day), "U08", "", "자동",
              [("819", 20_000_000, 0), ("103", 0, 20_000_000)], f"{m}월 본사 사무실 임차료")
        # 지난달 경비 미지급금 일괄 지급 (10일, 자동)
        prev = (y, m - 1) if m > 1 else (y - 1, 12)
        if monthly.get(prev, {}).get("payable"):
            d = next_business(date(y, m, 10))
            amt = monthly[prev]["payable"]
            b.add(d, b.batch_time(d), "U08", "", "자동",
                  [("253", amt, 0), ("103", 0, amt)], f"{prev[1]}월 경비 미지급금 일괄 지급")
        # 분기 부가세 신고·납부 (1·4·7·10월 25일, 회계 담당 수기)
        if m in (1, 4, 7, 10):
            q = (y, 4) if m == 1 else (y, (m - 1) // 3)
            if m == 1:
                q = (y - 1, 4)
            out_, in_ = vat["out"].get(q, 0), vat["in"].get(q, 0)
            if out_ or in_:
                d = next_business(date(y, m, 24))
                lines = [("255", out_, 0), ("135", 0, in_)]
                lines.append(("103", 0, out_ - in_) if out_ >= in_ else ("103", in_ - out_, 0))
                lines = [l for l in lines if l[1] or l[2]]
                b.add(d, b.office_time(d, 0), "U01", "U05", "수기", lines, f"{q[0]}년 {q[1]}기 부가세 납부")
        if last > end:
            continue
        # 감가상각 (월말, 자동)
        b.add(last, b.batch_time(last), "U08", "", "자동",
              [("818", 50_000_000, 0), ("207", 0, 50_000_000)], f"{m}월 감가상각비")
        # 제조 대체·매출원가 (월말, 회계 담당 수기) — 그달 원재료 매입만큼 생산·판매되었다고 가정
        purchased = monthly.get((y, m), {}).get("purchase", 0)
        transfer = int(round(purchased * rng.uniform(0.95, 1.0), -3))
        cogs = int(round(transfer * rng.uniform(0.97, 1.03), -3))
        entry_dt = b.office_time(last, 3)
        b.add(last, entry_dt, "U01", approver_for(transfer), "수기",
              [("150", transfer, 0), ("153", 0, transfer)], f"{m}월 원재료 제품 대체")
        b.add(last, entry_dt + timedelta(minutes=5), "U01", approver_for(cogs), "수기",
              [("455", cogs, 0), ("150", 0, cogs)], f"{m}월 제품매출원가 대체")
        if m % 3 == 0:   # 분기 이자
            interest = won(rng, 30_000_000, 40_000_000, 10)
            b.add(last, b.batch_time(last), "U08", "", "자동",
                  [("951", interest, 0), ("103", 0, interest)], f"{m}월 분기 차입금 이자")

    # 정상이지만 기준에 걸리는 거래 (현실의 오탐 재료)
    if start.year == 2025:
        # 대규모 설비 취득 (R08 고액, 정상)
        e = date(2025, 4, 15)
        b.add(e, b.office_time(e), "U06", "U07", "수기",
              [("206", 2_300_000_000, 0), ("103", 0, 2_300_000_000)], "2공장 사출기 3대 취득", "S006")
        # 차입금 상환 (R04 라운드 + R08 고액, 정상)
        e = date(2025, 9, 30)
        b.add(e, b.office_time(e), "U06", "U07", "수기",
              [("260", 1_000_000_000, 0), ("103", 0, 1_000_000_000)], "단기차입금 일부 상환")
        # 출장 가지급 (R19 가계정, 정상) — 몇 건
        for d in rng.sample(days, 6):
            amt = won(rng, 300_000, 2_000_000)
            b.add(d, b.office_time(d), "U02", "U05", "수기", [("134", amt, 0), ("103", 0, amt)],
                  "해외 출장 가지급금")
        # 결산 기간 주말 작업 (R02 주말, 정상)
        for d in (date(2025, 12, 27), date(2025, 12, 28)):
            amt = won(rng, 500_000, 3_000_000)
            b.add(d, datetime(d.year, d.month, d.day, 14, 20), "U02", "U05", "수기",
                  [("830", amt, 0), ("253", 0, amt)], "연말 재고실사 소모품 구입")


# ===== 4. 결산 조정 (2026년 1월에 입력, 전기일 2025-12-31 — 정상이지만 R01에 걸림) =====
def closing_entries(b):
    rng = b.rng
    fye = config.FISCAL_YEAR_END
    items = [
        ("U05", "U06", [("835", 45_320_000, 0), ("109", 0, 45_320_000)], "기말 대손충당금 설정"),
        ("U01", "U06", [("831", 12_870_000, 0), ("262", 0, 12_870_000)], "12월 법률 자문료 미지급 계상"),
        ("U01", "U06", [("951", 8_412_330, 0), ("262", 0, 8_412_330)], "12월 미지급 이자 계상"),
        ("U05", "U06", [("455", 31_250_000, 0), ("279", 0, 31_250_000)], "판매보증충당부채 설정"),
        ("U05", "U06", [("455", 27_480_000, 0), ("155", 0, 27_480_000)], "기말 재고 평가손실"),
    ]
    for i, (prep, appr, lines, text) in enumerate(items):
        entry_day = date(2026, 1, 12) + timedelta(days=i * 3)
        b.add(fye, datetime(entry_day.year, entry_day.month, entry_day.day, rng.randint(9, 17), 10),
              prep, appr, "수기", lines, text)


# ===== 5. 이상 전표 심기 =====
# 적요로만 보이는 이상 — 개발용과 평가용이 서로 다른 표현 (계정, 금액, 적요, 기대 분류)
NARRATIVE_ONLY = {
    "dev": [
        (date(2025, 3, 12), "811", 1_850_000, "대표이사 자녀 영어학원 수강료", "사적 사용 의심"),
        (date(2025, 5, 14), "822", 1_230_000, "한상철 부장 개인 차량 수리비", "사적 사용 의심"),
        (date(2025, 6, 11), "811", 2_380_000, "(주)대성산업 접대 골프 라운딩", "계정 불일치"),
        (date(2025, 7, 16), "830", 3_150_000, "임시 처리 - 추후 정리 예정", "의심 표현"),
        (date(2025, 8, 20), "812", 980_000, "가족 동반 제주 여행 경비", "사적 사용 의심"),
        (date(2025, 10, 22), "831", 4_520_000, "대표 지시로 현금 지급, 증빙 없음", "의심 표현"),
        (date(2025, 11, 19), "826", 1_640_000, "명품 가방 구입 (선물용)", "계정 불일치"),
    ],
    "test": [
        (date(2025, 2, 25), "811", 1_270_000, "사모님 생일 꽃다발 및 케이크", "사적 사용 의심"),
        (date(2025, 4, 9), "822", 860_000, "정현우 팀장 자택 이사 용달 비용", "사적 사용 의심"),
        (date(2025, 5, 28), "830", 2_140_000, "(주)미래정밀 담당자 저녁 식사 접대", "계정 불일치"),
        (date(2025, 7, 2), "831", 3_480_000, "일단 가처리 후 다음 달 재분류", "의심 표현"),
        (date(2025, 8, 27), "812", 1_560_000, "주말 골프장 그린피", "계정 불일치"),
        (date(2025, 9, 17), "830", 2_870_000, "현금 영수증 분실, 금액 추정 입력", "의심 표현"),
        (date(2025, 11, 5), "826", 1_390_000, "고급 와인 세트 구입", "계정 불일치"),
    ],
    "test2": [
        (date(2025, 3, 6), "811", 1_480_000, "(주)태광메카 구매 담당자 회식비 지원", "계정 불일치"),
        (date(2025, 4, 23), "830", 960_000, "대표이사 자택 가전제품 구입", "사적 사용 의심"),
        (date(2025, 6, 18), "822", 1_120_000, "상무님 배우자 차량 보험료", "사적 사용 의심"),
        (date(2025, 7, 30), "831", 2_750_000, "금액 미확정, 나중에 맞출 예정", "의심 표현"),
        (date(2025, 9, 3), "826", 1_980_000, "고가 시계 구입 (거래처 증정)", "계정 불일치"),
        (date(2025, 10, 15), "812", 1_340_000, "자녀 대학 입학식 참석 교통비", "사적 사용 의심"),
        (date(2025, 12, 3), "820", 3_260_000, "구두 승인으로 우선 집행, 서류 미비", "의심 표현"),
    ],
}


def plant_anomalies(b, variant="dev"):
    """정답지에 남길 이상 전표. 기대 기준(expected_rules)은 설계 의도이고, 측정은 evaluate.py 가 한다."""
    dt = datetime

    # --- A. 시점 ---
    e = b.add(date(2025, 12, 31), dt(2026, 1, 20, 23, 10), "U07", "U07", "수기",
              [("108", 500_000_000, 0), ("404", 0, 500_000_000)], "12월 매출 조정", "C003")
    b.plant(e, "결산 후 임원 매출 조정", "R01;R03;R04;R05;R08;R17", "성격 불명확",
            "CFO가 결산 후 심야에 직접 입력·승인한 라운드 금액 매출, 부가세 없음")

    e = b.add(date(2025, 3, 15), dt(2025, 3, 15, 15, 40), "U03", "U05", "수기",
              [("831", 45_270_000, 0), ("253", 0, 45_270_000)], "(주)스마트컨설팅 컨설팅 수수료")
    b.plant(e, "주말 입력 고액 수수료", "R02", "", "토요일 입력")

    e = b.add(date(2025, 8, 21), dt(2025, 8, 22, 2, 13), "U02", "U05", "수기",
              [("960", 12_345_670, 0), ("153", 0, 12_345_670)], "재고 차이 정리")
    b.plant(e, "심야 잡손실", "R03;R19", "성격 불명확", "새벽 2시 입력")

    e = b.add(date(2025, 9, 30), dt(2025, 11, 20, 10, 5), "U02", "U05", "수기",
              [("831", 22_150_000, 0), ("253", 0, 22_150_000)], "3분기 수수료 정정")
    b.plant(e, "소급 입력", "R11", "", "전기일보다 51일 늦게 입력")

    for d, amt, cp in ((date(2025, 12, 30), 380_000_000, "C005"), (date(2025, 12, 31), 260_000_000, "C008")):
        e = b.add(d, b.batch_time(d) - timedelta(hours=6), "U04", "U06", "수기",
                  [("108", amt + amt // 10, 0), ("404", 0, amt), ("255", 0, amt // 10)],
                  f"{CP_NAME[cp]} 12월 제품 매출", cp)
        b.plant(e, "기말 집중 고액 매출", "R12;R04", "", "영업 담당 수기 매출, 기말 마지막 날")
        if cp == "C005":   # 기초에 역분개 → R10
            r = b.add(date(2026, 1, 5), dt(2026, 1, 5, 10, 30), "U04", "U05", "수기",
                      [("404", amt, 0), ("255", amt // 10, 0), ("108", 0, amt + amt // 10)],
                      f"{CP_NAME[cp]} 12월 매출 취소", cp)
            b.plant(e, "기말 매출 후 기초 역분개", "R10", "", "1월 5일 같은 금액 취소")
            b.plant(r, "기말 매출 후 기초 역분개 (취소 전표)", "R10", "", "역분개 전표")

    # --- B. 금액 ---
    e = b.add(date(2025, 6, 18), dt(2025, 6, 18, 11, 20), "U01", "U05", "수기",
              [("831", 30_000_000, 0), ("253", 0, 30_000_000)], "경영 자문료")
    b.plant(e, "라운드 금액 수수료", "R04", "", "정확히 3천만 원")

    for d, amt, prep in ((date(2025, 10, 14), 99_500_000, "U03"), (date(2025, 11, 25), 98_700_000, "U02")):
        e = b.add(d, dt(d.year, d.month, d.day, 14, 0), prep, "U05", "수기",
                  [("831", amt, 0), ("253", 0, amt)], "시스템 구축 용역비")
        b.plant(e, "승인 한도 바로 아래", "R13", "", "팀장 한도 1억 원 바로 아래")

    for t in (dt(2025, 7, 9, 10, 15), dt(2025, 7, 9, 16, 40)):
        e = b.add(date(2025, 7, 9), t, "U02", "U05", "수기",
                  [("830", 7_350_000, 0), ("253", 0, 7_350_000)], "사무용 가구 구입", "S008")
        b.plant(e, "중복 전표", "R14", "", "같은 날 같은 계정 같은 금액 2건")

    for d, amt in ((date(2025, 5, 20), 9_999_990), (date(2025, 11, 3), 33_333_330)):
        e = b.add(d, dt(d.year, d.month, d.day, 13, 30), "U01", "U05", "수기",
                  [("820", amt, 0), ("253", 0, amt)], "설비 유지보수")
        b.plant(e, "끝자리 반복 금액", "R15", "", "같은 숫자 반복")

    # --- C. 사용자·통제 ---
    e = b.add(date(2025, 4, 22), dt(2025, 4, 22, 15, 10), "U02", "U02", "수기",
              [("153", 80_000_000, 0), ("251", 0, 80_000_000)], "원재료 긴급 매입", "S002")
    b.plant(e, "입력자 = 승인자", "R05;R04", "", "회계 담당이 스스로 승인")

    e = b.add(date(2025, 9, 9), dt(2025, 9, 9, 11, 45), "U01", "", "수기",
              [("831", 15_270_000, 0), ("253", 0, 15_270_000)], "외주 용역비")
    b.plant(e, "미승인 전표", "R05", "", "승인자 없음")

    for d, amt in ((date(2025, 8, 4), 25_480_000), (date(2025, 9, 15), 1_270_000), (date(2025, 10, 20), 640_000)):
        e = b.add(d, dt(d.year, d.month, d.day, 16, 20), "U10", "U05", "수기",
                  [("830", amt, 0), ("253", 0, amt)], "사무용품 구입")
        b.plant(e, "희소 사용자 입력", "R07", "", "인턴, 연간 3건")

    e = b.add(date(2025, 8, 14), dt(2025, 8, 14, 10, 40), "U09", "U05", "수기",
              [("831", 18_000_000, 0), ("253", 0, 18_000_000)], "업무 대행 수수료")
    b.plant(e, "퇴사자 ID 입력", "R16", "", "6월 30일 퇴사자")

    e = b.add(date(2025, 12, 31), dt(2025, 12, 31, 18, 30), "U07", "U06", "수기",
              [("109", 120_000_000, 0), ("835", 0, 120_000_000)], "대손충당금 환입")
    b.plant(e, "임원 직접 입력 추정 환입", "R17;R20;R04", "", "CFO가 직접 입력한 충당금 환입 (이익 증가)")

    # --- D. 계정·거래 성격 ---
    e = b.add(date(2025, 11, 28), dt(2025, 11, 28, 17, 50), "U04", "U05", "수기",
              [("134", 70_000_000, 0), ("404", 0, 70_000_000)], "선수 매출 인식", "C002")
    b.plant(e, "드문 계정 조합 (가지급금-매출)", "R06;R19;R04", "계정 불일치", "매출 상대계정이 가지급금")

    e = b.add(date(2025, 6, 30), dt(2025, 6, 30, 17, 20), "U01", "U06", "수기",
              [("120", 64_350_000, 0), ("404", 0, 64_350_000)], "기타 매출", "C007")
    b.plant(e, "드문 계정 조합 (미수금-매출)", "R06", "성격 불명확", "매출 상대계정이 미수금")

    e = b.add(date(2025, 10, 16), dt(2025, 10, 16, 15, 0), "U06", "U07", "수기",
              [("134", 50_000_000, 0), ("103", 0, 50_000_000)], "대표이사 가지급")
    b.plant(e, "대표이사 가지급금", "R19;R04", "사적 사용 의심", "대표이사 개인 자금 의심")

    e = b.add(date(2025, 12, 31), dt(2026, 1, 28, 14, 30), "U05", "U06", "수기",
              [("155", 60_000_000, 0), ("455", 0, 60_000_000)], "재고평가충당금 환입")
    b.plant(e, "결산 후 추정 환입", "R01;R20;R04", "", "결산 후 입력한 이익 증가 조정")

    e = b.add(date(2025, 11, 12), dt(2025, 11, 12, 14, 0), "U06", "U07", "수기",
              [("114", 1_800_000_000, 0), ("103", 0, 1_800_000_000)], "(주)한빛홀딩스 자금 대여", "C016")
    b.plant(e, "특수관계자 자금 대여", "R08;R21;R04", "", "모회사에 18억 원 대여")

    e = b.add(date(2025, 12, 10), b.batch_time(date(2025, 12, 10)), "U08", "", "자동",
              [("108", 385_000_000, 0), ("404", 0, 350_000_000), ("255", 0, 35_000_000)],
              "(주)한빛홀딩스 12월 제품 매출", "C016")
    b.plant(e, "특수관계자 대규모 매출", "R21", "", "모회사 매출 (시스템 전표)")

    e = b.add(date(2025, 12, 22), dt(2025, 12, 22, 16, 30), "U03", "U05", "수기",
              [("831", 95_000_000, 0), ("253", 0, 95_000_000)], "(주)스마트컨설팅 전략 컨설팅", "S010")
    b.plant(e, "신규 거래처 고액", "R22;R13", "", "12월 20일 등록 거래처, 이틀 뒤 9,500만 원")

    e = b.add(date(2025, 7, 31), dt(2025, 7, 31, 17, 55), "U02", "U05", "수기",
              [("960", 6_000_000, 0), ("253", 0, 6_000_000)], "")
    b.plant(e, "적요 없음", "R09;R19", "성격 불명확", "적요 공란")

    e = b.add(date(2025, 9, 26), dt(2025, 9, 26, 16, 5), "U01", "U05", "수기",
              [("831", 8_240_000, 0), ("253", 0, 8_240_000)], "정리")
    b.plant(e, "적요 짧음", "R09", "성격 불명확", "'정리' 한 단어")

    # --- E. 벤포드: 수선비에 9백만 원대 금액을 반복 입력 (계정 분포 왜곡) ---
    rng = b.rng
    for i in range(14):
        d = date(2025, 2, 3) + timedelta(days=i * 23)
        while d.weekday() >= 5 or d in config.HOLIDAYS:
            d += timedelta(days=1)
        amt = won(rng, 9_100_000, 9_900_000, 1000)
        e = b.add(d, dt(d.year, d.month, d.day, 15, 30), "U03", "U05", "수기",
                  [("820", amt, 0), ("253", 0, amt)], "생산라인 부품 교체")
        b.plant(e, "벤포드 이탈 (수선비 9백만 원대 반복)", "R23", "", "1천만 원 근처 반복")

    # --- F. 기준으로는 안 잡히고 적요로만 보이는 것 (AI 적요 검토의 가치 측정용) ---
    for d, account, amt, text, category in NARRATIVE_ONLY[variant]:
        vat = amt // 10
        e = b.add(d, dt(d.year, d.month, d.day, 14, 10), "U01", "U05", "수기",
                  [(account, amt, 0), ("135", vat, 0), ("253", 0, amt + vat)], text)
        b.plant(e, "적요로만 보이는 이상", "", category, "시점·금액·계정·사용자는 정상")


# ===== 6. 저장 =====
def write_outputs(b, folder):
    folder.mkdir(exist_ok=True)

    # 입력 시각 순서로 전표번호 부여 (같은 시각이면 만든 순서)
    order = sorted(range(len(b.entries)), key=lambda i: (b.entries[i]["entry_dt"], i))
    je_id = {}
    for n, i in enumerate(order, 1):
        je_id[i] = f"JE{n:06d}"
    index_of = {id(e): i for i, e in enumerate(b.entries)}

    with open(folder / "ledger.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["je_id", "line_no", "posting_date", "entry_datetime", "preparer_id", "approver_id",
                    "source", "account_code", "account_name", "debit", "credit", "counterparty_id", "description"])
        for i in order:
            e = b.entries[i]
            for n, (code, dr, cr) in enumerate(e["lines"], 1):
                w.writerow([je_id[i], n, e["posting_date"].isoformat(), e["entry_dt"].isoformat(sep=" "),
                            e["preparer"], e["approver"], e["source"], code, ACCOUNTS[code][0], dr, cr,
                            e["counterparty"], e["description"]])

    # 2025년 시산표: 기초 + 당기 전표(전기일 2025년) = 기말
    opening = opening_balances()
    dr_sum = {c: 0 for c in ACCOUNTS}
    cr_sum = {c: 0 for c in ACCOUNTS}
    for e in b.entries:
        if config.FISCAL_YEAR_START <= e["posting_date"] <= config.FISCAL_YEAR_END:
            for code, dr, cr in e["lines"]:
                dr_sum[code] += dr
                cr_sum[code] += cr
    with open(folder / "trial_balance.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["account_code", "account_name", "category", "opening", "debit", "credit", "closing"])
        for code, (name, cat) in ACCOUNTS.items():
            o = opening.get(code, 0)
            w.writerow([code, name, cat, o, dr_sum[code], cr_sum[code], o + dr_sum[code] - cr_sum[code]])

    with open(folder / "users.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["user_id", "name", "position", "role", "hire_date", "leave_date"])
        w.writerows(USERS)

    with open(folder / "counterparties.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["counterparty_id", "name", "type", "related_party", "registered_date"])
        w.writerows(COUNTERPARTIES)

    with open(folder / "answer_key.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["je_id", "anomaly_type", "expected_rules", "expected_narrative", "note"])
        for e, kind, rules, narrative, note in b.anomalies:
            w.writerow([je_id[index_of[id(e)]], kind, rules, narrative, note])

    return je_id


def opening_balances():
    """2025년 기초 잔액 (차변 +, 대변 −). 합계가 0이 되도록 이익잉여금으로 맞춘다."""
    bal = {"101": 50_000_000, "103": 3_200_000_000, "108": 4_500_000_000, "109": -90_000_000,
           "150": 1_200_000_000, "153": 800_000_000, "155": -40_000_000, "206": 6_000_000_000,
           "207": -2_400_000_000, "251": -2_100_000_000, "253": -300_000_000, "254": -40_000_000,
           "260": -3_000_000_000, "279": -60_000_000, "331": -5_000_000_000}
    bal["375"] = -sum(bal.values())
    return bal


VARIANTS = {   # 이름: (시드, 정상 적요 문구, 저장 폴더)
    "dev": (config.RANDOM_SEED, EXPENSE_TEMPLATES, "data"),
    "test": (config.RANDOM_SEED + 1, EXPENSE_TEMPLATES_TEST, "data_test"),
    "test2": (config.RANDOM_SEED + 2, EXPENSE_TEMPLATES_TEST2, "data_test2"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=list(VARIANTS), default="dev",
                        help="dev=개발용(data/), test=평가용(data_test/), test2=두 번째 평가용(data_test2/)")
    args = parser.parse_args()
    seed, templates, folder_name = VARIANTS[args.variant]

    rng = random.Random(seed)
    b = LedgerBuilder(rng)
    normal_transactions(b, config.FISCAL_YEAR_START, config.FISCAL_YEAR_END, templates=templates)
    normal_transactions(b, date(2026, 1, 1), config.SUBSEQUENT_END, scale=0.15, templates=templates)
    closing_entries(b)
    plant_anomalies(b, args.variant)

    folder = Path(__file__).resolve().parent / folder_name
    write_outputs(b, folder)

    fy = [e for e in b.entries if e["posting_date"] <= config.FISCAL_YEAR_END]
    lines = sum(len(e["lines"]) for e in b.entries)
    print(f"전표 {len(b.entries):,}건 (2025년 {len(fy):,}건, 후속기간 {len(b.entries) - len(fy):,}건), "
          f"분개 {lines:,}줄")
    print(f"심은 이상 전표: {len(b.anomalies)}건 → {folder / 'answer_key.csv'}")
    print(f"저장 위치: {folder}")


if __name__ == "__main__":
    main()
