"""
api_connection_test.py — OpenAI API 키·연결 확인 (비용 드는 실행 전에 먼저)

실행: python api_connection_test.py
"""
from pathlib import Path

from dotenv import load_dotenv

import config

load_dotenv(Path(__file__).resolve().parent / ".env")

try:
    from openai import OpenAI
    response = OpenAI().responses.create(model=config.LLM_MODEL, input="연결 확인입니다. '연결됨'이라고만 답하세요.")
    print("연결 성공:", response.output_text.strip(), f"(모델 {config.LLM_MODEL})")
except Exception as e:
    print(f"연결 실패: {type(e).__name__}: {e}")
    print(".env 파일에 OPENAI_API_KEY=... 가 있는지, 키가 유효한지 확인하세요.")
