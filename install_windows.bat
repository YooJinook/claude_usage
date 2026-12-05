@echo off
rem 로그인 시 위젯 자동 실행 등록 (시작프로그램 폴더에 바로가기 생성)
chcp 65001 >nul
set "DIR=%~dp0"
where pythonw >nul 2>nul || (echo Python이 필요합니다: https://www.python.org/downloads/ ^(설치 시 "Add to PATH" 체크^) & pause & exit /b 1)
for /f "delims=" %%i in ('where pythonw') do (set "PYW=%%i" & goto found)
:found
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Claude Usage Widget.lnk'); $s.TargetPath='%PYW%'; $s.Arguments='\"%DIR%widget.py\"'; $s.WorkingDirectory='%DIR%'; $s.Save()"
echo 자동 시작 등록 완료
start "" "%PYW%" "%DIR%widget.py"
