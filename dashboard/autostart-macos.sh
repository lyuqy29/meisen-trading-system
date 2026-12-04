#!/usr/bin/env bash
# 看板 · macOS 登录自启（LaunchAgent）
#
# 用法：
#   bash autostart-macos.sh install      # 安装并立即启动（登录后自动运行）
#   bash autostart-macos.sh uninstall    # 卸载（停止并移除自启）
#   bash autostart-macos.sh status       # 查看状态
#   PORT=9000 bash autostart-macos.sh install   # 指定端口
set -euo pipefail

LABEL="com.quyang.liuliu-dashboard"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8777}"
LOG="$HOME/Library/Logs/liuliu-dashboard.log"

find_python() {
  if [ -n "${DSH_PYTHON:-}" ] && [ -x "$DSH_PYTHON" ]; then echo "$DSH_PYTHON"; return; fi
  for c in \
    "/Users/quyang/deepseek_harness/.runtime/python/bin/python3" \
    "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/primary-runtime/dependencies/python/bin/python3" \
    "$(command -v python3 || true)"; do
    [ -n "$c" ] && [ -x "$c" ] && { echo "$c"; return; }
  done
  echo ""
}

cmd="${1:-status}"
PY="$(find_python)"
[ -n "$PY" ] || { echo "找不到可用的 Python 3，请设置 DSH_PYTHON" >&2; exit 1; }

case "$cmd" in
  install)
    mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PORT</key><string>$PORT</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    launchctl enable "gui/$(id -u)/$LABEL" 2>/dev/null || true
    echo "✅ 已安装并启动：$LABEL"
    echo "   端口: $PORT   日志: $LOG"
    echo "   开机/登录后会自动运行；停止用 uninstall"
    sleep 2
    curl -sS -m 5 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 \
      && echo "   健康检查: OK" || echo "   健康检查: 还没起来，稍等几秒再看 status"
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "✅ 已卸载自启：$LABEL"
    ;;
  status)
    if [ -f "$PLIST" ]; then echo "plist: $PLIST"; else echo "plist: 未安装"; fi
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state|pid|program|port" | head -6 || echo "服务: 未加载"
    curl -sS -m 5 "http://127.0.0.1:$PORT/api/health" 2>/dev/null && echo || echo "HTTP: 未响应"
    ;;
  *)
    echo "用法: bash autostart-macos.sh install|uninstall|status" >&2; exit 2 ;;
esac
