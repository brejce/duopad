#!/bin/sh
# 登录后重新拉起会话栈：注销时 duopad-drm-start.sh 会 systemctl --user stop duopad.service；
# 若这次登录落在还没被 logind 回收的同一个 user manager 里（注销→登录间隔很短、
# 或还有别的 session 如 ssh），duo-boot.service（oneshot）不会重跑、
# graphical-session.target 也一直 active，duopad 不会被拉起（dms 也常因此耗尽 start-limit）。
# 本脚本由 duopad-release.sh 在登录时 setsid 后台调用：等 niri 的 wayland socket
# 出现后 reset-failed 再显式 start 会话栈（已 active 时都是 no-op）。
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
S=/usr/bin/systemctl
i=0
while [ "$i" -lt 300 ]; do
    [ -S "$XDG_RUNTIME_DIR/wayland-1" ] && break
    sleep 0.1
    i=$((i + 1))
done
[ -S "$XDG_RUNTIME_DIR/wayland-1" ] || exit 0
# ly 阶段 dms/duopad 反复重启可能已经撞到 start-limit-hit，先清掉再拉
$S --user reset-failed dms.service duopad.service >/dev/null 2>&1
for i in 1 2 3 4 5 6 7 8; do
    $S --user start duo-session.service graphical-session.target >/dev/null 2>&1
    $S --user start dms.service duopad.service >/dev/null 2>&1
    if $S --user is-active --quiet duopad.service && $S --user is-active --quiet dms.service; then
        break
    fi
    $S --user reset-failed dms.service duopad.service >/dev/null 2>&1
    sleep 0.5
done
exit 0
