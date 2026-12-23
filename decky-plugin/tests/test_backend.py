"""Backend tests against a fake systemctl/journalctl: no device, no duopad spawned."""

import asyncio
import importlib.util
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_main():
    decky_stub = types.ModuleType("decky")
    decky_stub.DeckyPlugin = type("DeckyPlugin", (), {})
    sys.modules["decky"] = decky_stub
    spec = importlib.util.spec_from_file_location("armada_duopad_main", ROOT / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ok(condition, message):
    if not condition:
        raise AssertionError(message)
    print("  PASS  " + message)


class World:
    """Stands in for the systemd user manager plus the journal."""

    def __init__(self):
        self.active = False
        self.enabled = False
        self.journal = ""
        self.start_works = True
        self.stop_works = True
        self.enable_works = True
        self.restart_works = True
        self.reloads = 0
        self.calls = []

    def run(self, cmd, capture_output=None, text=None, timeout=None, env=None):
        self.calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env or {})})
        if cmd[0] == "journalctl":
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=self.journal, stderr="")
        assert cmd[0] == "systemctl" and cmd[1] == "--user", cmd
        result = self.dispatch(cmd[2:])
        return subprocess.CompletedProcess(args=cmd, returncode=result["returncode"],
                                           stdout=result["stdout"], stderr=result["stderr"])

    def dispatch(self, args):
        verb = args[0]
        if verb == "is-active":
            return {"returncode": 0 if self.active else 3,
                    "stdout": "active\n" if self.active else "inactive\n", "stderr": ""}
        if verb == "is-enabled":
            return {"returncode": 0 if self.enabled else 1,
                    "stdout": ("enabled\n" if self.enabled else "disabled\n"), "stderr": ""}
        if verb == "start":
            if self.start_works:
                self.active = True
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if verb == "stop":
            if self.stop_works:
                self.active = False
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if verb == "restart":
            # a failing restart leaves nothing running
            self.active = self.restart_works
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if verb == "enable":
            if self.enable_works:
                self.enabled = True
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if verb == "disable":
            self.enabled = False
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if verb == "daemon-reload":
            self.reloads += 1
            return {"returncode": 0, "stdout": "", "stderr": ""}
        raise AssertionError("unexpected systemctl verb: " + repr(args))

    def verbs(self):
        return [c["cmd"][2] for c in self.calls if c["cmd"][0] == "systemctl"]


def main():
    module = _load_main()
    module.SWITCH_SETTLE_SECONDS = 0
    world = World()
    # Only run() is faked: argv, --user and the env stay under test.
    module.subprocess = types.SimpleNamespace(
        run=world.run, SubprocessError=subprocess.SubprocessError,
        CompletedProcess=subprocess.CompletedProcess)
    plugin = module.Plugin()

    tmp = Path(tempfile.mkdtemp())
    module.CONF_PATH = str(tmp / "duopad.conf")
    module.UNIT_PATH = str(tmp / "systemd" / "user" / "duopad.service")

    def reset():
        world.active = False
        world.enabled = False
        world.journal = ""
        world.start_works = True
        world.stop_works = True
        world.enable_works = True
        world.restart_works = True
        world.reloads = 0
        world.calls.clear()
        if Path(module.CONF_PATH).exists():
            Path(module.CONF_PATH).unlink()
        if Path(module.UNIT_PATH).exists():
            Path(module.UNIT_PATH).unlink()

    def call(name, *args):
        return asyncio.run(getattr(plugin, name)(*args))

    def assert_user_argv():
        systemctl_calls = [c for c in world.calls if c["cmd"][0] == "systemctl"]
        ok(systemctl_calls, "systemctl was called")
        ok(all(c["cmd"][:2] == ["systemctl", "--user"] for c in systemctl_calls),
           "every systemctl argv starts with: systemctl --user")
        ok(all("duopad.service" in c["cmd"] or c["cmd"][2:] == ["daemon-reload"]
               for c in systemctl_calls),
           "every systemctl argv names duopad.service (daemon-reload excepted)")
        ok(all(c["env"].get("XDG_RUNTIME_DIR") == "/run/user/1000" for c in systemctl_calls),
           "XDG_RUNTIME_DIR passed to systemctl")
        ok(all(c["env"].get("DBUS_SESSION_BUS_ADDRESS") == "unix:path=/run/user/1000/bus"
               for c in systemctl_calls), "DBUS_SESSION_BUS_ADDRESS passed to systemctl")
        ok(all(c["timeout"] == module.SYSTEMCTL_TIMEOUT for c in systemctl_calls),
           "systemctl gets the 15s timeout")

    print("[1] conf missing -> defaults")
    reset()
    params = module._params()
    ok(params == module.DEFAULT_PARAMS,
       "all defaults: " + json.dumps(params, sort_keys=True, default=str).replace(" ", ""))

    print("[2] conf with a bad line")
    reset()
    Path(module.CONF_PATH).write_text("speed 1.5\nwheel abc\ninertia 0\nbogus 7\ntap\n", encoding="utf-8")
    params = module._params()
    ok(params["speed"] == 1.5, "speed read from conf: 1.5")
    ok(params["wheel"] == 40, "bad wheel falls back to default 40")
    ok(params["inertia"] == 0, "inertia 0 respected")
    ok(params["accel"] == 4.0, "missing accel stays default 4")
    ok("bogus" not in params, "unknown key ignored")
    ok("tap" in params and params["tap"] == 320, "key-only line falls back to default")

    print("[3] get_state() follows is-active / is-enabled")
    reset()
    state = call("get_state")
    ok(state["ok"] is True, "state ok: " + json.dumps(state))
    ok(state["running"] is False, "is-active=inactive -> running False")
    ok(state["autostart"] is False, "is-enabled=disabled (exit 1) -> autostart False, not an error")
    ok(state["installed"] is False, "installed=False on this PC (no device binary)")
    ok(state["params"] == module.DEFAULT_PARAMS, "get_state carries params")
    ok(state["touch"] == {"grabbed": None, "warning": None}, "empty journal -> touch unknown")
    ok(state["running"] is not None and "pid" not in state, "no pid key anymore")
    assert_user_argv()
    world.active = True
    world.enabled = True
    state = call("get_state")
    ok(state["running"] is True, "is-active=active -> running True")
    ok(state["autostart"] is True, "is-enabled=enabled -> autostart True")

    print("[4] touch health from journalctl")
    reset()
    world.journal = "duopad[900]: 独占触摸 event5\n"
    ok(call("get_state")["touch"] == {"grabbed": True, "warning": None}, "独占触摸 -> grabbed True")
    journal_call = [c for c in world.calls if c["cmd"][0] == "journalctl"][0]
    ok(journal_call["cmd"] == ["journalctl", "--user", "-u", "duopad.service",
                               "-n", "40", "--no-pager"], "journalctl argv: " + repr(journal_call["cmd"]))
    ok(journal_call["env"]["XDG_RUNTIME_DIR"] == "/run/user/1000", "journalctl gets the user env")
    world.journal = "duopad[900]: 打不开 /dev/input/event5: Permission denied\n"
    touch = call("get_state")["touch"]
    ok(touch["warning"] is not None and "input 组" in touch["warning"], "Permission denied -> warning")
    world.journal = "duopad[900]: X11 后端没有 evdev 触摸，打不开只能退出\n"
    world.calls.clear()
    ok(call("get_state")["touch"]["warning"] is not None, "只能退出 -> warning")

    print("[5] start() checks is-active afterwards")
    reset()
    result = call("start")
    ok(result["ok"] is True, "start ok: " + json.dumps(result))
    ok(world.active is True, "the service is active after a good start")
    ok("start" in world.verbs() and "is-active" in world.verbs(), "start then is-active")
    assert_user_argv()

    print("[6] start() when the unit does not come up")
    reset()
    world.start_works = False
    result = call("start")
    ok(result["ok"] is False, "start reports failure")
    ok("切换失败" in result["error"], "error says 切换失败: " + repr(result["error"]))
    ok(call("get_state")["running"] is False, "state agrees it is not running")

    print("[7] stop() when the unit keeps running")
    reset()
    world.active = True
    world.stop_works = False
    result = call("stop")
    ok(result["ok"] is False, "stop reports failure")
    ok("切换失败" in result["error"], "stop error says 切换失败: " + repr(result["error"]))
    assert_user_argv()

    print("[8] stop() with a cooperative unit")
    reset()
    world.active = True
    result = call("stop")
    ok(result["ok"] is True, "stop ok")
    ok(world.active is False, "the service is inactive after stop")
    ok(world.verbs() == ["stop", "is-active"], "stop then is-active: " + repr(world.verbs()))
    assert_user_argv()

    print("[9] set_autostart()")
    reset()
    result = call("set_autostart", True)
    ok(result["ok"] is True, "enable ok: " + json.dumps(result))
    ok(world.enabled is True, "enabled after set_autostart(True)")
    ok(call("get_state")["autostart"] is True, "get_state agrees")
    result = call("set_autostart", False)
    ok(result["ok"] is True, "disable ok")
    ok(world.enabled is False, "disabled after set_autostart(False)")
    world.enable_works = False
    result = call("set_autostart", True)
    ok(result["ok"] is False, "still disabled -> ok False")
    ok("切换失败" in result["error"], "error says 切换失败: " + repr(result["error"]))
    assert_user_argv()

    print("[10] _ensure_unit() self-heal")
    reset()
    ok(module._ensure_unit() is True, "missing unit is written")
    unit_text = Path(module.UNIT_PATH).read_text(encoding="utf-8")
    ok("/var/home/armada/.local/bin/duopad --x11" in unit_text, "ExecStart is the device binary --x11")
    ok("ExecStart=" in unit_text, "unit carries an ExecStart line")
    ok("Environment=DUOPAD_TOUCH_NAME=bottom_touchscreen" in unit_text, "touch device name pinned")
    ok("EnvironmentFile=-/run/user/1000/armada-bottom-env" in unit_text,
       "EnvironmentFile is optional (- prefix)")
    ok("WantedBy=gamescope-session-plus@steam.service" in unit_text, "wanted by the bottom session")
    ok(world.reloads == 1, "daemon-reload ran once")
    ok("daemon-reload" in world.verbs(), "daemon-reload via systemctl --user")
    assert_user_argv()
    world.calls.clear()
    Path(module.UNIT_PATH).write_text("[Unit]\nDescription=hand edited\n", encoding="utf-8")
    ok(module._ensure_unit() is False, "existing unit reports not written")
    ok(Path(module.UNIT_PATH).read_text(encoding="utf-8") == "[Unit]\nDescription=hand edited\n",
       "existing unit is not overwritten")
    ok(world.calls == [], "no daemon-reload when the unit already exists")
    reset()

    print("[11] set_params() with the service stopped")
    reset()
    result = call("set_params", {"speed": 99, "wheel": 3, "inertia": False})
    ok(result["ok"] is True, "set_params ok: " + json.dumps(result, default=str))
    ok(result["params"]["speed"] == 2.5, "speed clamped to 2.5")
    ok(result["params"]["wheel"] == 10, "wheel clamped to 10")
    ok(result["params"]["inertia"] == 0, "inertia written as 0")
    ok(result["restarted"] is False, "nothing was running, so no restart")
    ok("restart" not in world.verbs(), "no systemctl restart while stopped")
    ok(module._params() == result["params"], "conf round-trips through _params()")
    conf_text = Path(module.CONF_PATH).read_text(encoding="utf-8")
    ok(conf_text.splitlines() == ["bright 100", "dim_bright 15", "speed 2.5", "accel 4", "wheel 10",
                                  "tap 320", "inertia 0", "haptic 45", "dim 30", "off 60"],
       "conf lines: " + repr(conf_text))
    assert_user_argv()

    print("[12] set_params() restarts a running duopad")
    reset()
    world.active = True
    result = call("set_params", {"bright": 50, "accel": 6.5, "dim": 35})
    ok(result["ok"] is True, "set_params ok")
    ok(result["restarted"] is True, "restarted True while running")
    ok("restart" in world.verbs(), "systemctl restart was called")
    ok(world.verbs().count("restart") == 1, "exactly one restart")
    ok(result["params"]["bright"] == 50, "bright 50 applied")
    ok(result["params"]["accel"] == 6.5 and result["params"]["dim"] == 35, "patch applied")
    ok("haptic 45" in Path(module.CONF_PATH).read_text(encoding="utf-8"), "other keys preserved")
    assert_user_argv()

    print("[13] set_params() when the restart fails")
    reset()
    world.active = True
    world.restart_works = False
    result = call("set_params", {"bright": 60})
    ok(result["ok"] is False, "restart failure reported")
    ok(result["restarted"] is False, "restarted False")
    ok(result["params"]["bright"] == 60, "params still returned after the failed restart")
    ok("重启 duopad 失败" in result["error"], "error explains: " + repr(result["error"]))

    print("[14] old conf without the brightness keys")
    reset()
    Path(module.CONF_PATH).write_text(
        "speed 1.5\naccel 3\nwheel 25\ntap 200\ninertia 0\nhaptic 0\ndim 0\noff 0\n", encoding="utf-8")
    state = call("get_state")
    params = state["params"]
    ok(state["ok"] is True, "old conf reads without error")
    ok(params["bright"] == 100 and params["dim_bright"] == 15, "brightness falls back to 100 / 15")
    ok((params["speed"], params["accel"], params["wheel"], params["tap"]) == (1.5, 3.0, 25, 200),
       "values from the old conf are kept")
    ok(params["inertia"] == 0, "inertia 0 from the old conf is kept")

    print("[15] brightness clamps")
    reset()
    result = call("set_params", {"bright": 999, "dim_bright": -5})
    ok(result["ok"] is True, "set_params ok: " + json.dumps(result, default=str))
    ok(result["params"]["bright"] == 100, "bright 999 -> 100")
    ok(result["params"]["dim_bright"] == 0, "dim_bright -5 -> 0")

    print("[16] step snapping")
    reset()
    result = call("set_params", {"speed": 1.23, "bright": 37, "tap": 203, "off": 603})
    ok(result["ok"] is True, "set_params ok")
    ok(result["params"]["speed"] == 1.2, "speed 1.23 -> 1.2 (0.1 step)")
    result = call("set_params", {"speed": 0.123})
    ok(result["params"]["speed"] == 0.5, "speed 0.123 clamps up to the 0.5 minimum, never below range")
    ok(result["params"]["bright"] == 35, "bright 37 -> 35")
    ok(result["params"]["tap"] == 200, "tap 203 -> 200")
    ok(result["params"]["off"] == 600, "off 603 -> 600 (clamped, then stepped)")

    print("[17] the written conf parses back to the same 10 values")
    reset()
    patch = {"bright": 60, "dim_bright": 5, "speed": 1.3, "accel": 2.5, "wheel": 55,
             "tap": 400, "inertia": True, "haptic": 25, "dim": 45, "off": 90}
    result = call("set_params", patch)
    ok(result["ok"] is True, "set_params ok")
    reread = module._params()
    ok(reread == result["params"], "conf round-trips: " + json.dumps(reread, sort_keys=True))
    ok(sorted(reread) == sorted(module.PARAM_ORDER), "all 10 keys present")
    ok(reread["inertia"] == 1, "inertia True written as 1")
    result = call("set_params", {"inertia": False})
    ok(result["params"]["inertia"] == 0 and "inertia 0" in Path(module.CONF_PATH).read_text(encoding="utf-8"),
       "inertia False written as 0")

    print("[18] a broken systemctl never raises")
    reset()

    def boom(cmd, **kwargs):
        world.calls.append({"cmd": list(cmd), "timeout": kwargs.get("timeout"),
                            "env": dict(kwargs.get("env") or {})})
        raise OSError("systemctl missing")

    module.subprocess = types.SimpleNamespace(
        run=boom, SubprocessError=subprocess.SubprocessError,
        CompletedProcess=subprocess.CompletedProcess)
    state = call("get_state")
    ok(state["ok"] is True and state["running"] is False, "missing systemctl -> running False, no crash")
    result = call("start")
    ok(result["ok"] is False and "切换失败" in result["error"], "start reports 切换失败")
    ok("systemctl missing" in result["error"], "OSError detail surfaces: " + repr(result["error"]))

    print("\nBACKEND TESTS PASSED")


if __name__ == "__main__":
    main()
