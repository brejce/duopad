# ly 登录界面下屏键盘（duopad --drm）接线

## 安装

```sh
sudo install -m 755 duopad-drm-start.sh duopad-release.sh duopad-session-up.sh /usr/local/bin/
```

## ly 配置（ly 1.4.1）

`/etc/ly/config.ini`：

```ini
login_cmd = /usr/local/bin/duopad-release.sh
logout_cmd = /usr/local/bin/duopad-drm-start.sh
```

`/etc/ly/startup.sh` 末尾（ly 启动时先起一次，开机自动登录时会被 `login_cmd` 立刻收掉）：

```sh
if [ -x /usr/local/bin/duopad-drm-start.sh ]; then
    /usr/local/bin/duopad-drm-start.sh >/dev/null 2>&1
fi
```

前提：运行用户（默认 `brejce`，脚本里写死 `/home/brejce/duopad`）在 `video`、`input` 组，
`/dev/uinput` udev 规则已装（见 `scripts/install-device.sh`）；`DSI-2` 在 DRM 里没有用途冲突。

## 注意

- 一张 DRM 卡只有一个 master：登录前 `duopad-release.sh` 必须等 `duopad --drm` 退出
  （`drmDropMaster`）再 `exec "$@"`，否则 niri 拿不到 master 起不来。
- `duopad-drm-start.sh` 会先 `systemctl --user stop duopad.service` 并等 wayland 版进程退出，
  否则它占着触摸 `EVIOCGRAB` 和 uinput，`--drm` 的触摸会打不开。
- `duopad-session-up.sh` 由 `login_cmd` 在登录时后台调用：等 `wayland-1` 出现后
  `reset-failed` + 显式 start `duo-session.service/graphical-session.target/dms/duopad`，
  解决「注销→登录间隔短、user manager 复用、`duo-boot` oneshot 不重跑」时 duopad 不回来的问题，
  以及 ly 阶段 dms 反复重启撞 `start-limit-hit` 后登录时起不来的问题（上屏灰屏）。
- `niri` 的朝向 = 内核 `panel orientation` + 配置 `transform`。DSI-1 面板已自带 90°，
  `config-duo.kdl` 写 `transform "normal"`；在 DMS 设置里改旋转会叠加成 180/270 乱转。
