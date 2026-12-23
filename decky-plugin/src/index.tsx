import { useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow, SliderField, ToggleField } from "@decky/ui";
import { call, definePlugin } from "@decky/api";

type DuopadParams = {
  bright: number;
  dim_bright: number;
  speed: number;
  accel: number;
  wheel: number;
  tap: number;
  inertia: number;
  haptic: number;
  dim: number;
  off: number;
};

type NumKey = Exclude<keyof DuopadParams, "inertia">;

type DuopadState = {
  ok: boolean;
  installed?: boolean;
  running?: boolean;
  autostart?: boolean;
  params?: DuopadParams;
  touch?: { grabbed: boolean | null; warning: string | null } | null;
  error?: string;
};

type SetParamsResult = {
  ok: boolean;
  error?: string;
  params?: DuopadParams;
  restarted?: boolean;
};

type ActionResult = { ok: boolean; error?: string };

// Mirrors PARAM_SPEC in main.py; the backend clamps anyway, these bounds only shape the sliders.
type NumSpec = { key: NumKey; label: string; min: number; max: number; step: number; unit: string };

const BRIGHT_SPECS: NumSpec[] = [
  { key: "bright", label: "平常亮度", min: 10, max: 100, step: 5, unit: "%" },
  { key: "dim_bright", label: "暗屏亮度", min: 0, max: 100, step: 5, unit: "%" },
];

const TOUCH_SPECS: NumSpec[] = [
  { key: "speed", label: "指针速度", min: 0.5, max: 2.5, step: 0.1, unit: "×" },
  { key: "accel", label: "加速上限", min: 1, max: 8, step: 0.5, unit: "×" },
  { key: "wheel", label: "滚轮一格", min: 10, max: 80, step: 5, unit: "px" },
  { key: "tap", label: "双击窗口", min: 150, max: 600, step: 10, unit: "ms" },
];

const MISC_SPECS: NumSpec[] = [
  { key: "haptic", label: "按键振动", min: 0, max: 120, step: 5, unit: "ms" },
  { key: "dim", label: "暗屏超时", min: 0, max: 300, step: 5, unit: "秒" },
  { key: "off", label: "熄屏超时", min: 0, max: 600, step: 10, unit: "秒" },
];

function GroupTitle({ children }: { children: string }) {
  return (
    <PanelSectionRow>
      <div style={{ fontSize: 12, fontWeight: 600, opacity: 0.6 }}>{children}</div>
    </PanelSectionRow>
  );
}

function DuopadPanel() {
  const [state, setState] = useState<DuopadState | null>(null);
  const [draft, setDraft] = useState<DuopadParams | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = async () => {
    const next = await call<[], DuopadState>("get_state");
    setState(next);
    if (next.params) setDraft(next.params);
  };

  useEffect(() => {
    load();
  }, []);

  const runAction = async (action: () => Promise<ActionResult>) => {
    setBusy(true);
    setActionError(null);
    try {
      const result = await action();
      if (result.ok) {
        await load();
      } else {
        setActionError(result.error ?? "操作失败");
      }
    } catch (e) {
      setActionError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const setRunning = (on: boolean) =>
    runAction(() => (on ? call<[], ActionResult>("start") : call<[], ActionResult>("stop")));

  const setAutostart = (on: boolean) => runAction(() => call<[boolean], ActionResult>("set_autostart", on));

  const edit = (key: NumKey, value: number) => {
    if (draft) setDraft({ ...draft, [key]: value });
  };

  const dirty =
    !!draft && !!state?.params && (Object.keys(draft) as (keyof DuopadParams)[]).some((k) => draft[k] !== state.params![k]);

  const apply = () =>
    runAction(() => call<[DuopadParams], SetParamsResult>("set_params", draft as DuopadParams));

  const slider = (spec: NumSpec) =>
    draft && (
      <PanelSectionRow key={spec.key}>
        <SliderField
          label={spec.label}
          value={draft[spec.key]}
          min={spec.min}
          max={spec.max}
          step={spec.step}
          valueSuffix={spec.unit}
          showValue
          disabled={busy}
          onChange={(value: number) => edit(spec.key, value)}
        />
      </PanelSectionRow>
    );

  const errorLine = actionError ?? (state?.ok === false ? state.error ?? "读取状态失败" : null);

  return (
    <PanelSection title="副屏键盘">
      {state?.ok && state.installed === false && (
        <PanelSectionRow>
          <div style={{ color: "#ff5c5c" }}>未安装 duopad</div>
        </PanelSectionRow>
      )}

      {state?.ok && state.installed !== false && (
        <>
          <PanelSectionRow>
            <ToggleField
              label="启用"
              description={state.running ? "副屏触摸板/键盘正在运行" : "副屏触摸板/键盘已停止"}
              checked={!!state.running}
              disabled={busy}
              onChange={setRunning}
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label="随游戏模式自启"
              description={state.autostart ? "进游戏模式时自动启动" : "只在手动开启时启动"}
              checked={!!state.autostart}
              disabled={busy}
              onChange={setAutostart}
            />
          </PanelSectionRow>

          {state.touch?.warning && (
            <PanelSectionRow>
              <div style={{ color: "#ff5c5c" }}>{state.touch.warning}</div>
            </PanelSectionRow>
          )}

          {draft && (
            <>
              <GroupTitle>亮度</GroupTitle>
              {BRIGHT_SPECS.map(slider)}

              <GroupTitle>触摸</GroupTitle>
              {TOUCH_SPECS.map(slider)}
              <PanelSectionRow>
                <ToggleField
                  label="滚动惯性"
                  description={draft.inertia ? "松手后继续滑一段" : "松手即停"}
                  checked={!!draft.inertia}
                  disabled={busy}
                  onChange={(on: boolean) => setDraft({ ...draft, inertia: on ? 1 : 0 })}
                />
              </PanelSectionRow>

              <GroupTitle>振动与息屏</GroupTitle>
              {MISC_SPECS.map(slider)}

              <PanelSectionRow>
                <ButtonItem layout="below" disabled={busy || !dirty} onClick={apply}>
                  {busy ? "处理中…" : dirty ? "应用修改" : "已保存"}
                </ButtonItem>
              </PanelSectionRow>
            </>
          )}
        </>
      )}

      {errorLine && (
        <PanelSectionRow>
          <div style={{ color: "#ff5c5c" }}>{errorLine}</div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}

export default definePlugin(() => ({
  title: <div style={{ fontWeight: 600 }}>副屏键盘</div>,
  content: <DuopadPanel />,
  icon: <span style={{ fontSize: "1.1em", lineHeight: 1 }}>⌨️</span>,
}));
