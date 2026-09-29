# privacy_filter — 엑셀 개인정보 가명 변환

엑셀(.xlsx/.xls)의 상호명·이름·주소·전화번호·이메일·주민번호·계좌번호·금액 열을 가명으로 변환하는 FastAPI 웹앱.
스펙은 `plans/` 디렉토리와 Plane 프로젝트(PRIVACYFIL) 참고.

## 실행

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --port 8471
```

## 테스트

```bash
.venv/bin/python -m pytest tests/ -q
```

## 구조

- `app/detector.py` — 파일 시그니처/암호화 판별 (xlsx/xls/암호화/손상/비엑셀)
- `app/excel_io.py` — openpyxl·msoffcrypto·xlrd 로딩, .xls→.xlsx 변환
- `app/fields.py` — 열 자동 선별 (S = 0.6·헤더 + 0.4·값, 추천/검토/모호함)
- `app/masking.py` — 변환 전 마스킹 미리보기
- `app/pseudonyms.py` — 작업 묶음 단위 일관 가명 생성
- `app/jobs.py` — 잡 상태·제한·변환·ZIP, 메모리 전용(디스크 미보관)
- `app/main.py` — FastAPI 라우트, `app/static/index.html` — 단일 페이지 UI

## 확정된 정책

- 전화번호: 완전 가상 번호 (마지막 4자리 미보존)
- 상호명/주소: 법인·업종 접미어와 시·도는 보존
- .xls: 읽기만 지원, 결과는 .xlsx. 암호화 .xls는 미지원 안내
- 로그에 파일명·셀 값·암호·매핑표를 남기지 않는다
