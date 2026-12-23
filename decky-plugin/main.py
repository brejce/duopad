import asyncio
import math
import os
import subprocess
import time

import decky

# Decky's backend runs as root, so $HOME is not the handheld user's home.
DEVICE_HOME = "/var/home/armada"
DUOPAD_BIN = DEVICE_HOME + "/.local/bin/duopad"
CONF_PATH = DEVICE_HOME + "/.config/duopad.conf"
UNIT_PATH = DEVICE_HOME + "/.config/systemd/user/duopad.service"
RUN_DIR = "/run/user/1000"
DBUS_ADDRESS = "unix:path=/run/user/1000/bus"
SERVICE = "duopad.service"
# systemctl --user may block on dbus; 15s is enough for start/stop/restart here.
SYSTEMCTL_TIMEOUT = 15
# systemd flips is-active before duopad owns its window; one settle read is enough.
SWITCH_SETTLE_SECONDS = 1.5
JOURNAL_LINES = "40"

# spawns duopad from the systemd user manager: a Popen child of the Decky backend
# inherits its empty supplementary groups, so it gets no input group and cannot
# open the touchscreen or the backlight.
UNIT_CONTENT = """[Unit]
Description=duopad bottom-screen touchpad/keyboard
After=armada-bottom-gamescope.service
Wants=armada-bottom-gamescope.service
StartLimitIntervalSec=0

[Service]
Type=simple
EnvironmentFile=-/run/user/1000/armada-bottom-env
Environment=DUOPAD_TOUCH_NAME=bottom_touchscreen
ExecStart=/var/home/armada/.local/bin/duopad --x11
Restart=on-failure
RestartSec=2
TimeoutStopSec=5

[Install]
WantedBy=gamescope-session-plus@steam.service
"""

PARAM_ORDER = ("bright", "dim_bright", "speed", "accel", "wheel", "tap",
               "inertia", "haptic", "dim", "off")
# key -> (min, max, step); duopad's own sliders only move by step.
PARAM_SPEC = {
    "bright": (10, 100, 5),
    "dim_bright": (0, 100, 5),
    "speed": (0.5, 2.5, 0.1),
    "accel": (1.0, 8.0, 0.5),
    "wheel": (10, 80, 5),
    "tap": (150, 600, 10),
    "haptic": (0, 120, 5),
    "dim": (0, 300, 5),
    "off": (0, 600, 10),
}
DEFAULT_PARAMS = {
    "bright": 100,
    "dim_bright": 15,
    "speed": 1.0,
    "accel": 4.0,
    "wheel": 40,
    "tap": 320,
    "inertia": 1,
    "haptic": 45,
    "dim": 30,
    "off": 60,
}
INT_PARAMS = ("bright", "dim_bright", "wheel", "tap", "inertia", "haptic", "dim", "off")
INERTIA_TRUE = ("1", "true", "yes", "on")
INERTIA_FALSE = ("0", "false", "no", "off")


def _error_text(exc):
    return "{}: {}".format(type(exc).__name__, exc)


def _user_env():
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", RUN_DIR)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", DBUS_ADDRESS)
    return env


def _systemctl(*args):
    """Never raises: a missing or failed systemctl shows up as a bad returncode."""
    argv = ["systemctl", "--user"] + list(args)
    try:
        return subprocess.run(argv, capture_output=True, text=True,
                              timeout=SYSTEMCTL_TIMEOUT, env=_user_env())
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(args=argv, returncode=1, stdout="",
                                           stderr=_error_text(exc))


def _is_active():
    return (_systemctl("is-active", SERVICE).stdout or "").strip() == "active"


def _is_enabled():
    # is-enabled exits 1 for "disabled", so only the word counts.
    return (_systemctl("is-enabled", SERVICE).stdout or "").strip() == "enabled"


def _detail(proc):
    return " ".join((proc.stderr or proc.stdout or "").split())[:300]


def _journalctl():
    argv = ["journalctl", "--user", "-u", SERVICE, "-n", JOURNAL_LINES, "--no-pager"]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=SYSTEMCTL_TIMEOUT, env=_user_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout or ""


def _touch_health():
    log = _journalctl()
    if not log:
        return {"grabbed": None, "warning": None}
    warning = None
    if "Permission denied" in log or "只能退出" in log:
        warning = "触摸没抓到，可能没有 input 组"
    return {"grabbed": "独占触摸" in log, "warning": warning}


def _ensure_unit():
    """Writes the unit when it is missing; returns True when it was written."""
    if os.path.exists(UNIT_PATH):
        return False
    directory = os.path.dirname(UNIT_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(UNIT_PATH, "w", encoding="utf-8") as f:
        f.write(UNIT_CONTENT)
    _systemctl("daemon-reload")
    return True


def _coerce(key, raw):
    """One conf value, falling back to the default when the line is unparsable."""
    default = DEFAULT_PARAMS[key]
    text = str(raw).strip()
    if key == "inertia":
        lowered = text.lower()
        if lowered in INERTIA_TRUE:
            return 1
        if lowered in INERTIA_FALSE:
            return 0
        return default
    try:
        value = float(text)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return int(round(value)) if key in INT_PARAMS else value


def _clamp(key, value):
    low, high, step = PARAM_SPEC[key]
    value = min(max(value, low), high)
    if step:
        value = low + round((value - low) / step) * step
        value = min(max(value, low), high)
    if key in INT_PARAMS:
        return int(round(value))
    # %g keeps 1.2000000000000002 out of the conf.
    return round(value, 2)


def _params():
    params = dict(DEFAULT_PARAMS)
    try:
        with open(CONF_PATH, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return params
    for line in lines:
        parts = line.split(None, 1)
        if len(parts) != 2 or parts[0] not in params:
            continue
        params[parts[0]] = _coerce(parts[0], parts[1])
    return params


def _write_params(params):
    directory = os.path.dirname(CONF_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    lines = ["{} {}".format(key, "%g" % params[key]) for key in PARAM_ORDER]
    with open(CONF_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _state():
    return {
        "ok": True,
        "running": _is_active(),
        "autostart": _is_enabled(),
        "installed": os.path.exists(DUOPAD_BIN),
        "params": _params(),
        "touch": _touch_health(),
    }


def _start_sync():
    _ensure_unit()
    proc = _systemctl("start", SERVICE)
    time.sleep(SWITCH_SETTLE_SECONDS)
    if not _is_active():
        return {"ok": False, "error": "切换失败：启动后服务不是 active\n" + _detail(proc)}
    return {"ok": True}


def _stop_sync():
    proc = _systemctl("stop", SERVICE)
    time.sleep(SWITCH_SETTLE_SECONDS)
    if _is_active():
        return {"ok": False, "error": "切换失败：服务仍在运行\n" + _detail(proc)}
    return {"ok": True}


def _set_autostart_sync(enabled):
    wanted = "enabled" if enabled else "disabled"
    proc = _systemctl("enable" if enabled else "disable", SERVICE)
    current = (_systemctl("is-enabled", SERVICE).stdout or "").strip()
    if current != wanted:
        return {"ok": False, "error": "切换失败：自启状态是 {}，不是 {}\n{}".format(
            current or "未知", wanted, _detail(proc))}
    return {"ok": True}


def _set_params_sync(patch):
    current = _params()
    for key, raw in (patch or {}).items():
        if key == "inertia":
            current["inertia"] = _coerce("inertia", 1 if raw else 0)
        elif key in PARAM_SPEC:
            try:
                current[key] = _clamp(key, float(raw))
            except (TypeError, ValueError):
                return {"ok": False, "error": "参数无效: {}".format(key)}
    _write_params(current)
    saved = _params()
    if saved != current:
        return {"ok": False, "error": "写入后回读不一致", "params": saved, "restarted": False}
    if not _is_active():
        return {"ok": True, "params": saved, "restarted": False}
    # duopad reads the conf once at startup, so live values need a restart.
    proc = _systemctl("restart", SERVICE)
    time.sleep(SWITCH_SETTLE_SECONDS)
    if not _is_active():
        return {
            "ok": False,
            "error": "参数已保存，但重启 duopad 失败\n" + _detail(proc),
            "params": saved,
            "restarted": False,
        }
    return {"ok": True, "params": saved, "restarted": True}


class Plugin:
    async def get_state(self):
        try:
            return await asyncio.to_thread(_state)
        except Exception as e:
            return {"ok": False, "error": _error_text(e)}

    async def start(self):
        try:
            return await asyncio.to_thread(_start_sync)
        except Exception as e:
            return {"ok": False, "error": _error_text(e)}

    async def stop(self):
        try:
            return await asyncio.to_thread(_stop_sync)
        except Exception as e:
            return {"ok": False, "error": _error_text(e)}

    async def set_autostart(self, enabled=False):
        try:
            return await asyncio.to_thread(_set_autostart_sync, bool(enabled))
        except Exception as e:
            return {"ok": False, "error": _error_text(e)}

    async def set_params(self, patch=None):
        try:
            return await asyncio.to_thread(_set_params_sync, patch if isinstance(patch, dict) else {})
        except Exception as e:
            return {"ok": False, "error": _error_text(e)}
