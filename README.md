# Privacy Filter

엑셀의 상호명·이름·주소·전화번호·이메일·주민번호·계좌번호·금액을 가명으로 바꾸는 웹앱입니다.

기본 화면은 **브라우저 안에서 처리**합니다. 파일·파일명·셀 값·암호·변환 매핑을 서버로 전송하지 않으며, localStorage나 IndexedDB에도 저장하지 않습니다. 결과 파일은 다운로드를 선택했을 때 저장됩니다.

처음 접속하면 4단계 그림 사용법 애니메이션이 표시됩니다. 메인에서도 단계별 그림을 볼 수 있고, 상단 ‘사용법’에서 안내를 다시 열 수 있으며, 안내를 봤다는 설정 값 `1`만 localStorage에 저장합니다. 파일이나 작업 정보는 저장하지 않습니다.

## 실행

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/prepare_browser_runtime.py
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8471 --no-access-log
```

[http://localhost:8471](http://localhost:8471)을 엽니다. `prepare_browser_runtime.py`는 최초 설정 때 필요한 도구를 다운로드합니다. 생성된 `app/static/vendor/`는 Git에서 제외되며, Docker 빌드에서는 자동으로 준비됩니다.

브라우저가 앱에서 처리 도구 약 16MB를 불러온 뒤에는 파일 분석·암호 해제·가명 변환·ZIP 생성이 기기에서 실행됩니다. 사용 중 외부 CDN이나 패키지 레지스트리에 접속하지 않습니다. 웹페이지와 처리 도구를 불러오는 서버 연결은 필요합니다.

## 지원 범위

- 일반 `.xlsx`, `.xls`, 암호로 보호된 `.xlsx`를 처리합니다.
- 암호화된 `.xls`는 지원하지 않습니다. `.xls` 결과는 `.xlsx`이며 값 중심 변환입니다.
- 시트별 열 추천, 직접 선택, 마스킹 미리보기, 개별 다운로드와 ZIP 다운로드를 제공합니다.
- 같은 작업 묶음의 같은 필드 유형·원본 값은 같은 가명으로 변환합니다.
- 파일당 20MB, 작업당 20개·100MB, 시트당 20만 행이 상한입니다. 실제 처리 성능은 기기의 메모리와 CPU에 따라 달라집니다.
- 새 작업 시작 또는 탭 종료 시 작업 Worker를 종료해 메모리의 작업 데이터를 폐기합니다. 작업은 30분 후 만료됩니다.
- 가명 변환이며 완전한 익명화를 보장하지 않습니다.

## 구조

- `app/static/local-client.js`: 탭 내부 Worker 호출, 결과 다운로드와 작업 종료
- `app/static/local-worker.js`: 브라우저 Python 실행 도구와 엑셀 라이브러리 초기화
- `app/browser_bridge.py`: 브라우저에서 기존 Python 변환 모듈을 호출하는 어댑터
- `app/main.py`: 화면·처리 도구·선택된 변환 모듈 소스 제공
- `scripts/prepare_browser_runtime.py`: 버전을 고정한 실행 도구와 라이브러리 준비

기존 Python 엔진을 [Pyodide의 Web Worker](https://pyodide.org/en/stable/usage/webworker.html)에서 실행해 서버 처리와 같은 변환 규칙을 사용합니다. `/runtime/core.zip`은 선택된 애플리케이션 코드만 제공합니다. 기존 `/api/jobs` 경로는 호환성을 위해 남아 있으며, 기본 화면에서는 호출하지 않습니다.

## 테스트

```bash
.venv/bin/python -m pytest tests/ -q
```
