const manifest = {"name":"Armada Duopad"};
const API_VERSION = 2;
const internalAPIConnection = window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit;
if (!internalAPIConnection) {
    throw new Error('[@decky/api]: Failed to connect to the loader as as the loader API was not initialized. This is likely a bug in Decky Loader.');
}
let api;
try {
    api = internalAPIConnection.connect(API_VERSION, manifest.name);
}
catch {
    api = internalAPIConnection.connect(1, manifest.name);
    console.warn(`[@decky/api] Requested API version ${API_VERSION} but the running loader only supports version 1. Some features may not work.`);
}
if (api._version != API_VERSION) {
    console.warn(`[@decky/api] Requested API version ${API_VERSION} but the running loader only supports version ${api._version}. Some features may not work.`);
}
const call = api.call;
const definePlugin = (fn) => {
    return (...args) => {
        return fn(...args);
    };
};

const BRIGHT_SPECS = [
    { key: "bright", label: "平常亮度", min: 10, max: 100, step: 5, unit: "%" },
    { key: "dim_bright", label: "暗屏亮度", min: 0, max: 100, step: 5, unit: "%" },
];
const TOUCH_SPECS = [
    { key: "speed", label: "指针速度", min: 0.5, max: 2.5, step: 0.1, unit: "×" },
    { key: "accel", label: "加速上限", min: 1, max: 8, step: 0.5, unit: "×" },
    { key: "wheel", label: "滚轮一格", min: 10, max: 80, step: 5, unit: "px" },
    { key: "tap", label: "双击窗口", min: 150, max: 600, step: 10, unit: "ms" },
];
const MISC_SPECS = [
    { key: "haptic", label: "按键振动", min: 0, max: 120, step: 5, unit: "ms" },
    { key: "dim", label: "暗屏超时", min: 0, max: 300, step: 5, unit: "秒" },
    { key: "off", label: "熄屏超时", min: 0, max: 600, step: 10, unit: "秒" },
];
function GroupTitle({ children }) {
    return (SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx("div", { style: { fontSize: 12, fontWeight: 600, opacity: 0.6 }, children: children }) }));
}
function DuopadPanel() {
    const [state, setState] = SP_REACT.useState(null);
    const [draft, setDraft] = SP_REACT.useState(null);
    const [busy, setBusy] = SP_REACT.useState(false);
    const [actionError, setActionError] = SP_REACT.useState(null);
    const load = async () => {
        const next = await call("get_state");
        setState(next);
        if (next.params)
            setDraft(next.params);
    };
    SP_REACT.useEffect(() => {
        load();
    }, []);
    const runAction = async (action) => {
        setBusy(true);
        setActionError(null);
        try {
            const result = await action();
            if (result.ok) {
                await load();
            }
            else {
                setActionError(result.error ?? "操作失败");
            }
        }
        catch (e) {
            setActionError(String(e));
        }
        finally {
            setBusy(false);
        }
    };
    const setRunning = (on) => runAction(() => (on ? call("start") : call("stop")));
    const setAutostart = (on) => runAction(() => call("set_autostart", on));
    const edit = (key, value) => {
        if (draft)
            setDraft({ ...draft, [key]: value });
    };
    const dirty = !!draft && !!state?.params && Object.keys(draft).some((k) => draft[k] !== state.params[k]);
    const apply = () => runAction(() => call("set_params", draft));
    const slider = (spec) => draft && (SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx(DFL.SliderField, { label: spec.label, value: draft[spec.key], min: spec.min, max: spec.max, step: spec.step, valueSuffix: spec.unit, showValue: true, disabled: busy, onChange: (value) => edit(spec.key, value) }) }, spec.key));
    const errorLine = actionError ?? (state?.ok === false ? state.error ?? "读取状态失败" : null);
    return (SP_JSX.jsxs(DFL.PanelSection, { title: "\u526F\u5C4F\u952E\u76D8", children: [state?.ok && state.installed === false && (SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx("div", { style: { color: "#ff5c5c" }, children: "\u672A\u5B89\u88C5 duopad" }) })), state?.ok && state.installed !== false && (SP_JSX.jsxs(SP_JSX.Fragment, { children: [SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx(DFL.ToggleField, { label: "\u542F\u7528", description: state.running ? "副屏触摸板/键盘正在运行" : "副屏触摸板/键盘已停止", checked: !!state.running, disabled: busy, onChange: setRunning }) }), SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx(DFL.ToggleField, { label: "\u968F\u6E38\u620F\u6A21\u5F0F\u81EA\u542F", description: state.autostart ? "进游戏模式时自动启动" : "只在手动开启时启动", checked: !!state.autostart, disabled: busy, onChange: setAutostart }) }), state.touch?.warning && (SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx("div", { style: { color: "#ff5c5c" }, children: state.touch.warning }) })), draft && (SP_JSX.jsxs(SP_JSX.Fragment, { children: [SP_JSX.jsx(GroupTitle, { children: "\u4EAE\u5EA6" }), BRIGHT_SPECS.map(slider), SP_JSX.jsx(GroupTitle, { children: "\u89E6\u6478" }), TOUCH_SPECS.map(slider), SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx(DFL.ToggleField, { label: "\u6EDA\u52A8\u60EF\u6027", description: draft.inertia ? "松手后继续滑一段" : "松手即停", checked: !!draft.inertia, disabled: busy, onChange: (on) => setDraft({ ...draft, inertia: on ? 1 : 0 }) }) }), SP_JSX.jsx(GroupTitle, { children: "\u632F\u52A8\u4E0E\u606F\u5C4F" }), MISC_SPECS.map(slider), SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx(DFL.ButtonItem, { layout: "below", disabled: busy || !dirty, onClick: apply, children: busy ? "处理中…" : dirty ? "应用修改" : "已保存" }) })] }))] })), errorLine && (SP_JSX.jsx(DFL.PanelSectionRow, { children: SP_JSX.jsx("div", { style: { color: "#ff5c5c" }, children: errorLine }) }))] }));
}
var index = definePlugin(() => ({
    title: SP_JSX.jsx("div", { style: { fontWeight: 600 }, children: "\u526F\u5C4F\u952E\u76D8" }),
    content: SP_JSX.jsx(DuopadPanel, {}),
    icon: SP_JSX.jsx("span", { style: { fontSize: "1.1em", lineHeight: 1 }, children: "\u2328\uFE0F" }),
}));

export { index as default };
//# sourceMappingURL=index.js.map
