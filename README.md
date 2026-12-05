# Claude 사용량 위젯 (Windows / Linux)

테두리 없이 바탕화면에 떠 있는 작은 위젯입니다. 로컬 토큰은 1분마다, 구독 한도는 15분마다(이 PC에서 Claude Code 사용 중이면 5분마다) 갱신합니다.

- **구독 한도 %**: 5시간 / 주간 사용률과 초기화 시각 (Claude Code의 `/usage`와 같은 정보). 값 옆에 조회 시점(`· 3분 전`)을 표시
- **로컬 토큰**: Claude Code 로그(`~/.claude/projects`)를 집계한 현재 5시간 블록 / 오늘 / 7일 토큰

조작: 드래그로 이동(위치 기억) · 우클릭 메뉴(새로고침, 한도 표시 켜기/끄기, 항상 위, 종료)

우클릭 → **지금 새로고침**은 캐시를 무시하고 한도를 즉시 조회합니다(429 대기 중에는 대기 후 조회).

## Linux (CachyOS/Arch)
```sh
sudo pacman -S tk          # tkinter용 Tk 라이브러리
./install_linux.sh         # 자동 시작 등록 + 바로 실행
```

## Windows
1. Python 3 설치 (python.org, "Add python.exe to PATH" 체크 — tkinter 기본 포함)
2. 이 폴더를 PC에 복사 후 `install_windows.bat` 더블클릭
3. Claude Code에 로그인되어 있어야 합니다 (`%USERPROFILE%\.claude\.credentials.json`)

## 참고
- 구독 한도는 Claude Code가 저장한 OAuth 토큰으로 `api.anthropic.com/api/oauth/usage`를 조회합니다.
  공식 문서화된 API가 아니라 바뀔 수 있으며, 원하지 않으면 우클릭 메뉴에서 끄면 됩니다(로컬 집계만 표시).
- 이 API는 호출 빈도 제한이 있어 결과를 15분간 캐시합니다. 마지막 조회 이후 이 PC의 Claude Code 사용 기록이 생기면 5분으로 줄입니다
  (웹/앱에서만 쓰는 사용량은 감지하지 못하므로 15분 주기를 따릅니다). `429 Too Many Requests` 등 오류가 나면
  2분→4분→…최대 30분까지 늘려 가며(서버 `Retry-After`가 더 길면 그 값) 재시도하고, 그동안 마지막 값을 경고와 함께 표시합니다.
  (캐시: Linux `~/.cache/claude-usage-widget.json`, Windows `%USERPROFILE%\.cache\claude-usage-widget.json`)
- 로컬 토큰은 **그 PC의 Claude Code 사용분만** 셉니다. 한도 %는 계정 전체(웹/앱/다른 PC 포함) 기준입니다.
- 설정 파일: Linux `~/.config/claude-usage-widget/config.json`, Windows `%APPDATA%\claude-usage-widget\config.json`
- 터미널 확인용: `python3 claude_usage.py --api` (캐시 무시: `--api --force`)
