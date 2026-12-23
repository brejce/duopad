#!/bin/sh
# duopad 下屏键盘（DRM/KMS 直出）：ly 登录界面阶段占 DSI-2。
# 由 ly 的 start_cmd（/etc/ly/startup.sh）和 logout_cmd（root）调用；
# 后台启动后立即返回（ly 会等调用它的命令退出）。
set -u
LOG=/tmp/duopad-drm.log

# 重复触发时先收掉旧的
pkill -TERM -f 'duopad --drm' 2>/dev/null

# 会话里 wayland 版的 duopad（~/.config/systemd/user/duopad.service）也会占触摸/uinput，
# niri 退出后它可能还活一小会儿：先让用户服务停掉，再等进程消失（最多 5 秒）
runuser -u brejce -- env XDG_RUNTIME_DIR=/run/user/1000 \
    systemctl --user stop duopad.service >/dev/null 2>&1
i=0
while pgrep -f '/home/brejce/duopad --output' >/dev/null 2>&1 && [ $i -lt 20 ]; do
    sleep 0.25
    i=$((i + 1))
done
# 给 niri 退出/释放 DRM master 一点时间（正常 logout_cmd 跑到这里时已经退完）
sleep 0.3

# 以 brejce 身份后台起；setsid 脱离 ly 的进程组
setsid --fork setpriv --reuid=brejce --regid=brejce --init-groups \
    env HOME=/home/brejce USER=brejce LOGNAME=brejce \
    /home/brejce/duopad --drm >> "$LOG" 2>&1 < /dev/null
exit 0
