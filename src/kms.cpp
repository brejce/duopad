#include "kms.h"

#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>

namespace {

std::string connector_name(const drmModeConnector* conn) {
    const char* type = drmModeGetConnectorTypeName(conn->connector_type);
    return std::string(type ? type : "Unknown") + "-" + std::to_string(conn->connector_type_id);
}

bool crtc_is_active(int fd, const drmModeRes* res, int index) {
    drmModeCrtc* crtc = drmModeGetCrtc(fd, res->crtcs[index]);
    if (crtc == nullptr) return false;
    const bool active = crtc->mode_valid != 0;
    drmModeFreeCrtc(crtc);
    return active;
}

}  // namespace

Kms::~Kms() { cleanup(); }

bool Kms::connect() {
    fd_ = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
    if (fd_ < 0) {
        std::fprintf(stderr, "duopad --drm: 打不开 /dev/dri/card0: %s\n", std::strerror(errno));
        return false;
    }
    if (!drmIsMaster(fd_)) {
        if (drmSetMaster(fd_) != 0) {
            std::fprintf(stderr,
                         "duopad --drm: 拿不到 DRM master（有 compositor 在用？）: %s\n",
                         std::strerror(errno));
            close(fd_);
            fd_ = -1;
            return false;
        }
    }
    master_ = true;
    return true;
}

std::vector<std::string> Kms::output_names() const {
    std::vector<std::string> names;
    if (fd_ < 0) return names;
    drmModeRes* res = drmModeGetResources(fd_);
    if (res == nullptr) return names;
    for (int i = 0; i < res->count_connectors; ++i) {
        drmModeConnector* c = drmModeGetConnectorCurrent(fd_, res->connectors[i]);
        if (c == nullptr) continue;
        names.push_back(connector_name(c));
        drmModeFreeConnector(c);
    }
    drmModeFreeResources(res);
    return names;
}

bool Kms::open_output(const std::string& name, int width, int height, bool toplevel) {
    if (toplevel) std::fprintf(stderr, "duopad --drm: --toplevel 对 KMS 无效，忽略\n");

    drmModeRes* res = drmModeGetResources(fd_);
    if (res == nullptr) {
        std::fprintf(stderr, "duopad --drm: drmModeGetResources 失败: %s\n", std::strerror(errno));
        return false;
    }
    struct ResGuard {
        drmModeRes* r;
        ~ResGuard() { drmModeFreeResources(r); }
    } res_guard{res};

    names_.clear();
    drmModeConnector* chosen = nullptr;
    drmModeConnector* sole = nullptr;
    int connected = 0;
    for (int i = 0; i < res->count_connectors; ++i) {
        drmModeConnector* conn = drmModeGetConnector(fd_, res->connectors[i]);
        if (conn == nullptr) continue;
        const std::string cname = connector_name(conn);
        names_.push_back(cname);
        if (conn->connection != DRM_MODE_CONNECTED) {
            drmModeFreeConnector(conn);
            continue;
        }
        ++connected;
        if (chosen == nullptr && cname == name) {
            chosen = conn;
        } else if (sole == nullptr) {
            sole = conn;
        } else {
            drmModeFreeConnector(conn);
        }
    }
    if (chosen == nullptr && connected == 1) {  // 跟 Wayland 一样：只有一个输出就用它
        chosen = sole;
        sole = nullptr;
    }
    if (sole != nullptr) drmModeFreeConnector(sole);
    if (chosen == nullptr) {
        std::fprintf(stderr, "duopad --drm: 没有已连接的输出 %s\n", name.c_str());
        return false;
    }
    struct ConnGuard {
        drmModeConnector* c;
        ~ConnGuard() { drmModeFreeConnector(c); }
    } conn_guard{chosen};

    // 选模式：宽高对上，优先 60Hz
    bool have_mode = false;
    for (int i = 0; i < chosen->count_modes; ++i) {
        const drmModeModeInfo& m = chosen->modes[i];
        if (m.hdisplay != width || m.vdisplay != height) continue;
        if (!have_mode) {
            mode_ = m;
            have_mode = true;
        }
        if (m.vrefresh >= 58 && m.vrefresh <= 62) {
            mode_ = m;
            break;
        }
    }
    if (!have_mode) {
        std::fprintf(stderr, "duopad --drm: 输出 %s 没有 %dx%d 模式，可用：\n", name.c_str(), width,
                     height);
        for (int i = 0; i < chosen->count_modes; ++i) {
            const drmModeModeInfo& m = chosen->modes[i];
            std::fprintf(stderr, "  %dx%d@%d%s\n", m.hdisplay, m.vdisplay, m.vrefresh,
                         (m.type & DRM_MODE_TYPE_PREFERRED) ? " (preferred)" : "");
        }
        return false;
    }

    // encoder
    drmModeEncoder* enc = nullptr;
    if (chosen->encoder_id != 0) enc = drmModeGetEncoder(fd_, chosen->encoder_id);
    if (enc == nullptr) {
        for (int i = 0; i < chosen->count_encoders && enc == nullptr; ++i) {
            enc = drmModeGetEncoder(fd_, chosen->encoders[i]);
        }
    }
    if (enc == nullptr) {
        std::fprintf(stderr, "duopad --drm: 输出 %s 没有可用 encoder\n", name.c_str());
        return false;
    }
    struct EncGuard {
        drmModeEncoder* e;
        ~EncGuard() { drmModeFreeEncoder(e); }
    } enc_guard{enc};

    // 空闲 CRTC：避开 fbcon（DSI-1）正在用的那块
    uint32_t used_mask = 0;
    for (int i = 0; i < res->count_crtcs; ++i) {
        if (res->crtcs[i] == enc->crtc_id) continue;
        if (crtc_is_active(fd_, res, i)) used_mask |= (1u << i);
    }
    uint32_t crtc_id = enc->crtc_id;
    if (crtc_id == 0) {
        for (int i = 0; i < res->count_crtcs; ++i) {
            if ((enc->possible_crtcs & (1u << i)) == 0) continue;
            if (used_mask & (1u << i)) continue;
            crtc_id = res->crtcs[i];
            break;
        }
    }
    if (crtc_id == 0) {
        std::fprintf(stderr, "duopad --drm: 输出 %s 找不到空闲 CRTC\n", name.c_str());
        return false;
    }

    // 两块 dumb buffer（XRGB8888）
    buffers_.reserve(2);
    for (int i = 0; i < 2; ++i) {
        Buffer b;
        if (!create_buffer(width, height, b)) {
            for (Buffer& x : buffers_) destroy_buffer(x);
            buffers_.clear();
            return false;
        }
        buffers_.push_back(std::move(b));
    }
    width_ = width;
    height_ = height;
    conn_id_ = chosen->connector_id;
    crtc_id_ = crtc_id;
    current_ = 1;  // buffers_[0] 先上屏

    uint32_t conns[1] = {conn_id_};
    if (drmModeSetCrtc(fd_, crtc_id_, buffers_[0].fb_id, 0, 0, conns, 1, &mode_) != 0) {
        std::fprintf(stderr, "duopad --drm: drmModeSetCrtc 失败: %s\n", std::strerror(errno));
        for (Buffer& b : buffers_) destroy_buffer(b);
        buffers_.clear();
        conn_id_ = 0;
        crtc_id_ = 0;
        return false;
    }
    return true;
}

bool Kms::create_buffer(int w, int h, Buffer& b) {
    if (drmModeCreateDumbBuffer(fd_, static_cast<uint32_t>(w), static_cast<uint32_t>(h), 32, 0,
                                &b.handle, &b.pitch, &b.size) != 0) {
        std::fprintf(stderr, "duopad --drm: 创建 dumb buffer 失败: %s\n", std::strerror(errno));
        return false;
    }
    uint64_t offset = 0;
    if (drmModeMapDumbBuffer(fd_, b.handle, &offset) != 0) {
        std::fprintf(stderr, "duopad --drm: map dumb buffer 失败: %s\n", std::strerror(errno));
        destroy_buffer(b);
        return false;
    }
    void* map = mmap(nullptr, b.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd_,
                     static_cast<off_t>(offset));
    if (map == MAP_FAILED) {
        std::fprintf(stderr, "duopad --drm: mmap dumb buffer 失败: %s\n", std::strerror(errno));
        destroy_buffer(b);
        return false;
    }
    b.map = static_cast<uint8_t*>(map);
    if (drmModeAddFB(fd_, static_cast<uint32_t>(w), static_cast<uint32_t>(h), 24, 32, b.pitch,
                     b.handle, &b.fb_id) != 0) {
        std::fprintf(stderr, "duopad --drm: drmModeAddFB 失败: %s\n", std::strerror(errno));
        destroy_buffer(b);
        return false;
    }
    b.pixels.assign(static_cast<size_t>(w) * static_cast<size_t>(h), 0);
    b.canvas.pixels = b.pixels.data();
    b.canvas.width = w;
    b.canvas.height = h;
    return true;
}

void Kms::destroy_buffer(Buffer& b) {
    if (fd_ >= 0) {
        if (b.fb_id != 0) drmModeRmFB(fd_, b.fb_id);
        if (b.map != nullptr && b.map != MAP_FAILED) munmap(b.map, b.size);
        if (b.handle != 0) drmModeDestroyDumbBuffer(fd_, b.handle);
    }
    b = Buffer{};
}

void Kms::push_frame() {
    Buffer& b = buffers_[current_];
    const size_t row_bytes = static_cast<size_t>(width_) * 4;
    // dumb buffer 的 pitch 可能被对齐得比 width*4 大：逐行拷贝
    for (int y = 0; y < height_; ++y) {
        std::memcpy(b.map + static_cast<size_t>(y) * b.pitch,
                    b.canvas.pixels + static_cast<size_t>(y) * width_, row_bytes);
    }
    if (drmModePageFlip(fd_, crtc_id_, b.fb_id, DRM_MODE_PAGE_FLIP_EVENT, this) == 0) {
        flip_pending_ = true;
        current_ ^= 1;
        return;
    }
    // 不支持 page flip / EBUSY：退回整屏 SetCrtc
    uint32_t conns[1] = {conn_id_};
    if (drmModeSetCrtc(fd_, crtc_id_, b.fb_id, 0, 0, conns, 1, &mode_) == 0) current_ ^= 1;
}

void Kms::flip_handler(int, unsigned int, unsigned int, unsigned int, void* user_data) {
    static_cast<Kms*>(user_data)->flip_pending_ = false;
}

bool Kms::end_poll(bool readable) {
    if (!readable) return true;
    drmEventContext ctx{};
    ctx.version = DRM_EVENT_CONTEXT_VERSION;
    ctx.page_flip_handler = &Kms::flip_handler;
    if (drmHandleEvent(fd_, &ctx) != 0) {
        std::fprintf(stderr, "duopad --drm: drmHandleEvent 失败\n");
        return false;
    }
    if (!flip_pending_ && need_present_) {
        need_present_ = false;
        push_frame();
    }
    return true;
}

void Kms::start() {
    if (configured_) return;
    configured_ = true;
    if (on_configure) on_configure(width_, height_);
}

void Kms::present() {
    if (buffers_.size() < 2 || width_ <= 0) return;
    if (flip_pending_) {  // 等翻页完成再翻（26.4.0 的 RK3588 上一帧 16ms，连续改键可能撞上）
        need_present_ = true;
        return;
    }
    push_frame();
}

void Kms::cleanup() {
    if (fd_ < 0) return;
    if (crtc_id_ != 0) drmModeSetCrtc(fd_, crtc_id_, 0, 0, 0, nullptr, 0, nullptr);  // 关掉并归还这块屏
    for (Buffer& b : buffers_) destroy_buffer(b);
    buffers_.clear();
    if (master_) {
        drmDropMaster(fd_);
        master_ = false;
    }
    close(fd_);
    fd_ = -1;
    conn_id_ = 0;
    crtc_id_ = 0;
}
