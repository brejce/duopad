#!/bin/sh
# ly 的 login_cmd：认证成功后、会话 exec 之前，收掉 ly 阶段的 duopad --drm，
# 等它退干净（关 CRTC + drmDropMaster）再 exec "$@"（会话）；否则 niri 拿不到 DRM master。
# ly 约定：login_cmd 必须以 exec "$@" 结尾。
pkill -TERM -f 'duopad --drm' 2>/dev/null
i=0
while pgrep -f 'duopad --drm' >/dev/null 2>&1 && [ $i -lt 30 ]; do
    sleep 0.1
    i=$((i + 1))
done
if pgrep -f 'duopad --drm' >/dev/null 2>&1; then
    pkill -KILL -f 'duopad --drm' 2>/dev/null
    sleep 0.1
fi

# 会话起来后（wayland-1 出现）显式把 dms/duopad 拉起（处理 user manager 复用的情况）
if [ -x /usr/local/bin/duopad-session-up.sh ]; then
    setsid --fork /usr/local/bin/duopad-session-up.sh </dev/null >/dev/null 2>&1
fi
exec "$@"
