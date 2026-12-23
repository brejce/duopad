// conf 兼容性自检：旧 8 键的 conf 要落 bright=100/dim_bright=15，新键要能读出，
// 存盘必须写全 10 个键（设置页只改 8 项，写回别把亮的参数抹掉）。
//   clang++ -std=c++17 -O2 -Isrc tools/conf_selftest.cpp -o /tmp/conf_selftest
//   HOME=/tmp/conf-self /tmp/conf_selftest
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "settings.h"

namespace {

void write_text(const std::string& path, const char* text) {
    FILE* f = std::fopen(path.c_str(), "w");
    assert(f != nullptr);
    std::fputs(text, f);
    std::fclose(f);
}

std::string read_text(const std::string& path) {
    std::string out;
    FILE* f = std::fopen(path.c_str(), "r");
    assert(f != nullptr);
    char buf[256];
    while (std::fgets(buf, sizeof buf, f) != nullptr) out += buf;
    std::fclose(f);
    return out;
}

// 数一数某个键出现几次：键名必须精确（插件按行读）
int count_key(const std::string& text, const char* key) {
    int n = 0;
    const size_t len = std::strlen(key);
    for (size_t pos = 0; pos <= text.size();) {
        if (text.compare(pos, len, key) == 0 && pos + len < text.size() && text[pos + len] == ' ')
            ++n;
        pos = text.find('\n', pos);
        if (pos == std::string::npos) break;
        ++pos;
    }
    return n;
}

}  // namespace

int main() {
    const std::string path = params_path();
    std::printf("conf: %s\n", path.c_str());

    // ① 旧版 conf（只有 8 个键）→ 新的两个参数落默认值
    write_text(path, "speed 1.5\naccel 4\nwheel 40\ntap 320\ninertia 1\nhaptic 45\ndim 30\noff 60\n");
    Params a;
    params_load(a);
    std::printf("旧 8 键: bright=%d dim_bright=%d speed=%g dim=%d off=%d\n", a.bright, a.dim_bright,
                a.speed, a.dim_sec, a.off_sec);
    assert(a.bright == 100);
    assert(a.dim_bright == 15);
    assert(a.speed == 1.5f && a.dim_sec == 30 && a.off_sec == 60);

    // ② 10 键 conf → 新参数生效
    write_text(path,
               "speed 2\naccel 4\nwheel 40\ntap 320\ninertia 0\nhaptic 45\ndim 10\noff 20\n"
               "bright 60\ndim_bright 5\n");
    Params b;
    params_load(b);
    std::printf("新 10 键: bright=%d dim_bright=%d inertia=%d dim=%d\n", b.bright, b.dim_bright,
                b.inertia ? 1 : 0, b.dim_sec);
    assert(b.bright == 60);
    assert(b.dim_bright == 5);
    assert(!b.inertia && b.dim_sec == 10 && b.off_sec == 20);

    // ③ 存盘写全 10 键（模拟设置页只改了 speed 一项后的写回）
    b.speed = 1.8f;
    params_save(b);
    const std::string text = read_text(path);
    for (const char* key : {"speed", "accel", "wheel", "tap", "inertia", "haptic", "dim", "off",
                            "bright", "dim_bright"}) {
        const int n = count_key(text, key);
        std::printf("  键 %-10s 出现 %d 次\n", key, n);
        assert(n == 1);
    }
    assert(count_key(text, "dim") == 1);  // 别和 dim_bright 混算
    Params c;
    params_load(c);
    assert(c.bright == 60 && c.dim_bright == 5 && c.speed == 1.8f);

    // ④ 越界值夹回（bright=0 会把屏锁死）
    write_text(path, "bright 0\ndim_bright 999\n");
    Params d;
    params_load(d);
    std::printf("越界夹回: bright=%d dim_bright=%d\n", d.bright, d.dim_bright);
    assert(d.bright == 1 && d.dim_bright == 100);

    std::printf("PASS\n");
    return 0;
}
