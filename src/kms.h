// KMS/DRM 直出后端：不连 compositor，直接拿 card0 当 DRM master，
// 把 1280x960 的键盘画在 DSI-2 上。只给 ly 登录界面阶段用（登录后由 niri 接管）。
#pragma once

#include <cstdint>
#include <vector>

#include <xf86drm.h>
#include <xf86drmMode.h>

#include "display.h"

class Kms : public Display {
public:
    ~Kms() override;

    bool connect() override;
    bool open_output(const std::string& name, int width, int height, bool toplevel) override;
    std::vector<std::string> output_names() const override;

    size_t buffer_count() const override { return buffers_.size(); }
    Canvas* canvas_at(size_t i) override { return i < buffers_.size() ? &buffers_[i].canvas : nullptr; }
    void present() override;

    int fd() const override { return fd_; }
    bool begin_poll() override { return true; }
    bool end_poll(bool readable) override;
    void start() override;

private:
    struct Buffer {
        uint32_t handle = 0;
        uint32_t fb_id = 0;
        uint32_t pitch = 0;
        uint64_t size = 0;
        uint8_t* map = nullptr;
        Canvas canvas;
        std::vector<uint32_t> pixels;  // 渲染中转（行跨度 = width）
    };

    bool create_buffer(int w, int h, Buffer& b);
    void destroy_buffer(Buffer& b);
    void cleanup();
    void push_frame();
    static void flip_handler(int fd, unsigned int sequence, unsigned int tv_sec,
                             unsigned int tv_usec, void* user_data);

    int fd_ = -1;
    bool master_ = false;
    uint32_t conn_id_ = 0;
    uint32_t crtc_id_ = 0;
    int width_ = 0;
    int height_ = 0;
    drmModeModeInfo mode_{};
    std::vector<Buffer> buffers_;
    std::vector<std::string> names_;
    size_t current_ = 1;  // 下次要 flip 上去的缓冲（buffers_[0] 已在屏上）
    bool flip_pending_ = false;
    bool need_present_ = false;
    bool configured_ = false;
};
