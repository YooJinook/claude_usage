#!/bin/sh
# 로그인 시 위젯 자동 실행 등록 (KDE/GNOME 등 XDG autostart)
DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/claude-usage-widget.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Claude Usage Widget
Exec=python3 "$DIR/widget.py"
Icon=utilities-system-monitor
X-GNOME-Autostart-enabled=true
DESK
echo "자동 시작 등록 완료: ~/.config/autostart/claude-usage-widget.desktop"
nohup python3 "$DIR/widget.py" >/dev/null 2>&1 &
