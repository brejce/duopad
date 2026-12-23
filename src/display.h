// 输出后端公共接口：Wayland（layer-shell，会话里）与 KMS（DRM 直出，ly 登录界面阶段）。
#pragma once

#include <cstddef>
#include <functional>
#include <string>
#include <vector>

#include "render.h"

class Display {
public:
    virtual ~Display() = default;

    virtual bool connect() = 0;
    // 打开命名输出并为 width x height 建立缓冲。toplevel 仅 Wayland 用（KMS 忽略）。
    virtual bool open_output(const std::string& name, int width, int height, bool toplevel) = 0;
    virtual std::vector<std::string> output_names() const = 0;

    virtual size_t buffer_count() const = 0;
    virtual Canvas* canvas_at(size_t i) = 0;
    virtual void present() = 0;

    // 事件循环（和 evdev 一起 poll）：
    //   begin_poll() → poll(fd()) → end_poll(fd 可读吗)
    virtual int fd() const = 0;
    virtual bool begin_poll() = 0;
    virtual bool end_poll(bool readable) = 0;

    // 回调都装好之后调一次：KMS 在这里同步触发 on_configure/首帧；Wayland 为空操作。
    virtual void start() {}

    bool running = true;

    std::function<void(int width, int height)> on_configure;
    std::function<void(int id, float x, float y)> on_touch_down;
    std::function<void(int id, float x, float y)> on_touch_motion;
    std::function<void(int id)> on_touch_up;
    std::function<void()> on_touch_cancel;
};
