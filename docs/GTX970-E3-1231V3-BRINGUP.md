# E3-1231 v3 + GTX 970（单卡）macOS 26 Tahoe 实机测试与排错手册

> **适用分支**：`gtx970-single-gpu`（基于 `nullmoth/nvidia-macos-driver` + PR `#819` + 单卡 GTX 970 扩展补丁）  
> **硬件前提**：Intel Xeon E3-1231 v3（Haswell，支持 AVX2，**无核显**）+ NVIDIA GeForce GTX 970（GM204，`10de:13c2`，4 GB，256 MB BAR1）

---

## 一、BIOS 与 OpenCore 前置清单（先确保纯无驱动能进 macOS 26 桌面）

### 1. 主板 BIOS（Haswell 8/9 系主板）
- **CSM**：**关闭（Disabled）**（走纯 UEFI GOP，非常重要）
- **Above 4G Decoding**：**开启（Enabled）**（如 BIOS 有此项）
- **VT-d / Secure Boot / Fast Boot**：先关闭
- **CFG Lock**：关闭（若 BIOS 无此项，在 OpenCore 开 `AppleXcpmCfgLock = true`）

### 2. OpenCore `config.plist` 关键项
| 路径 | 推荐值 | 原因 |
| :--- | :--- | :--- |
| `PlatformInfo → Generic → SystemProductName` | `MacPro7,1` | macOS 26 原生支持且无核显桌面最佳 |
| `Misc → Security → SecureBootModel` | `Disabled` | 允许加载未由 Apple 签名的内核扩展 |
| `NVRAM → Add → 7C436110-… → csr-active-config` | `<430A0000>` | 允许非签名 kext 与调试 sysctl |
| `Booter → Quirks → ResizeAppleGpuBars` | `0` | Haswell 无 ReBAR，保持小 BAR 安全值 |
| `UEFI → Quirks → ResizeGpuBars` | `-1` | 不强改固件 BAR |
| `Kernel → Add` 必需基础 kext | `Lilu.kext` → `AMFIPass.kext` → `VirtualSMC.kext` → `RestrictEvents.kext` → 网卡/USB | **注意**：`Lilu.kext` 必须在 `AMFIPass.kext` 之前；**不要**放 `WhateverGreen` 的 `-wegnoegpu` |
| `Kernel → Block` | **绝不要**屏蔽 `IONDRVSupport` | 387 `NVDA` 帧缓冲继承自 `IONDRVFramebuffer`，屏蔽它会导致无法点亮！ |

### 2.5 上机前一键体检你的 `config.plist`（在 Windows 或 macOS 上都可直接运行）
```bash
python3 tools/preflight_gtx970_efi.py /你的EFI路径/EFI/OC/config.plist --stage boot
```
全绿（0 errors）再上机，能提前拦住 `IONDRVSupport` 误屏蔽、`AMFIPass` 顺序错、`nvda_drv_vrl=1` 遗漏、`-wegnoegpu` 残留等 14 类常见黑屏坑！

### 3. 各阶段推荐 `boot-args`
- **阶段 1（第一步核心目标：稳定点亮进入 macOS 26 桌面 + 识别 GTX 970 4GB，先不开 `NVAccel`）**：
  ```text
  -v keepsyms=1 debug=0x100 revpatch=sbvmm,memtab amfi_get_out_of_my_way=0x1 amfi=0x80 ipc_control_port_options=0 nvda_drv_vrl=1 nvrmlchan=1
  ```
  > 注：`NVRMLegacy` 已针对带活跃显示器的桌面独显（GTX 970）默认跳过实验性睡眠钩子，不会干扰 387 `NVDA` 电源管理。
- **紧急逃生启动参数（如果任何时候黑屏/灰屏卡开机）**：
  在 OpenCore 启动菜单按空格/编辑或提前备一个备用 `config.plist`，给 `boot-args` 加上 **`-nvoff`**（或 **`-nvrmloff`**，现已同时关停 `NVRMLegacy`、`NVRMLegacyRom` 和 `NVAccel`），即可彻底跳过驱动安全进桌面恢复！

> **声卡提醒**：macOS 26 移除了 `AppleHDA.kext`，前期排错请先不要纠结板载声卡，避免引入额外内核崩溃干扰显卡日志。

---

## 二、准备编译产物（二选一）

你需要 4 样东西放到 macOS 26 测试机上：
1. 官方预编译驱动包：`nullmoth-nvidia-3.4.1.tar.gz`（从 GitHub Releases 下载并解压，复用其中的 `NVMTLDriver.bundle` 和 `libnvmtl_translate.dylib`）
2. 本分支编译的 `legacyrm-set/`（含 387 四个 kext + 我们的 `NVRMLegacy.kext`）
3. 本分支编译的 `NVAccel.kext`（必须带 `NM_TAHOE=1` 编译！）
4. 本分支编译的 Maxwell 版 `libvulkan_nouveau.dylib`

### 方式 A（推荐，免本地折腾）：GitHub Actions 云端一键编译
把当前 `gtx970-single-gpu` 分支推到你的 GitHub Fork，打开 **Actions → `Build GTX 970 LegacyRM Kit (macOS 26)` → Run workflow**，等待约 20 分钟后直接下载：
- `gtx970-macos26-kexts`（含 `legacyrm-set`、`NVRMLegacy.kext`、`NVAccel.kext`）
- `gtx970-macos26-legacy-nvk`（含 `libvulkan_nouveau.dylib`）

### 方式 B：在实机 macOS 26 进桌面后本机编译
```bash
# 下载 OGKM 610.57.04 源码（仅用于头文件）
curl -fL -o ~/ogkm610.tar.gz https://github.com/NVIDIA/open-gpu-kernel-modules/archive/refs/tags/610.57.04.tar.gz
tar -xzf ~/ogkm610.tar.gz -C ~

# 1) 30 秒编出 NVRMLegacy.kext + NVAccel.kext + legacyrm-set
bash build/build_gtx970_kit.sh \
  --ogkm ~/open-gpu-kernel-modules-610.57.04 \
  --out ~/gtx970-out \
  --skip-nvk

# 2) 如需本机编译 legacy NVK，先准备 Mesa 仓库与 MacPorts/Homebrew LLVM+Rust 工具链，再去掉 --skip-nvk 并加 --mesa <mesa-git>
```

---

## 三、明天上实机：3 步递进验证流程（绝对不盲目直接改死开机）

> **铁律**：每完成一步，先跑一次 `sudo bash tools/collect_gtx970_logs.sh` 保存日志！这样不管哪一步出错，直接把 `.log` 文件发给我就能精准定位。

### 第 1 步：验证 387 内核 + `NVRMLegacy` 点亮高分桌面（不含 `NVAccel`）
```bash
# 先试链接检查（不动系统任何文件）
sudo bash package/legacyrm/install-legacyrm.sh ~/gtx970-out/legacyrm-set --check

# 看到 LEGACYRM_CHECK_OK 后正式安装 5 个基础 kext
sudo bash package/legacyrm/install-legacyrm.sh ~/gtx970-out/legacyrm-set
```
1. 到 **系统设置 → 隐私与安全性** 批准加载扩展，重启。
2. **预期结果**：
   - 正常进入 macOS 26 桌面，分辨率从 1280×720 变为显示器原生高分（如 1080p / 2560×1440）；
   - 「关于本机」识别出显卡及 **4 GB** 显存；
   - `kmutil showloaded | grep -i nv` 看到 `NVDAStartupWeb`、`NVDAResmanWeb`、`NVDAGM100HalWeb`、`NVRMLegacy`；
   - 跑一次日志采集确认 `NVRMLegacy: ready on 10de:13c2` 出现！

---

### 第 2 步：装入 `NVAccel` + `NVMTLDriver` + `legacy NVK`，先测「安全验证档」开 Metal！
> 此时 `boot-args` **先不要写 `nvaccel=1` 和 `nvrml_scanout=1`**！用运行时开关动态拉起，重启即还原，100% 不变砖！

```bash
# 使用我们的本地打包安装脚本（先 --check，再正式装）
sudo bash package/legacyrm/install-local-test.sh \
  --set ~/gtx970-out/legacyrm-set \
  --driver ~/nullmoth-nvidia-3.4.1/pkgroot \
  --nvk ~/gtx970-out/nvk-maxwell/libvulkan_nouveau.dylib \
  --accel ~/gtx970-out/nvaccel-26/NVAccel.kext \
  --check

sudo bash package/legacyrm/install-local-test.sh \
  --set ~/gtx970-out/legacyrm-set \
  --driver ~/nullmoth-nvidia-3.4.1/pkgroot \
  --nvk ~/gtx970-out/nvk-maxwell/libvulkan_nouveau.dylib \
  --accel ~/gtx970-out/nvaccel-26/NVAccel.kext
```
批准 `NVAccel.kext` 并将 `nvaccel=1` 加入 OpenCore `boot-args` 后重启进入桌面（注意：默认 `nvrml_scanout=0` 且 `MetalPluginName` 处于扣留状态，所以加 `nvaccel=1` 启动后 `NVAccel` 不会抢占 WindowServer，不会灰屏！），打开终端执行：
```bash
# 1) 检查 NVAccel 已加载但 MetalPluginName 尚未放开（桌面稳跑在 NVDA 上）
kmutil showloaded | grep -i NVAccel

# 2) 安全档：在线放开单卡 Headless Metal（只给新开的 App，不惊动正在跑的 WindowServer！）
sudo sysctl -w debug.nvaccel_legacy_headless=1

# 3) 立刻测试系统能否识别到 GTX 970 Metal 设备！
swift -e 'import Metal; for d in MTLCopyAllDevices() { print(d.name, "headless:", d.isHeadless, "maxWS_MB:", d.recommendedMaxWorkingSetSize >> 20) }'

# 4) 采集第 2 步日志！
sudo bash tools/collect_gtx970_logs.sh ~/Desktop/step2-metal-headless.log
```
**如果第 2 步打印出了 `NVIDIA GeForce GTX 970` 的 Metal 设备，说明整个 `387 RM → NVRMLegacy → NVAccel → NVK → NVMTLDriver` 的底层 GPU 计算与 3D 渲染管线在 GTX 970 上彻底通了！**

---

### 第 3 步：冲刺全桌面图形界面 Metal 加速（`NVDA` 扫描输出桥接）
> **重要**：开始第 3 步前，建议先开启 macOS **远程登录（SSH）**，并重新开机一次（让 `debug.nvaccel_headless` 回到 `0`），这样哪怕重启 `WindowServer` 后屏幕变黑或灰屏，你也可以用手机/另一台电脑 SSH 进来执行 `sudo bash tools/collect_gtx970_logs.sh` 抓到第一现场错误日志！

重新开机进桌面后（此时 `debug.nvaccel_headless == 0`），按顺序逐条执行：

```bash
# 1) 扫描并绑定当前连着显示器的 387 NVDA 帧缓冲到 head 0，同时探测扫描输出物理地址/分辨率/WC映射
sudo sysctl -w debug.nvaccel_legacy_fb=1

# 立刻看内核日志确认是否出现 "scanout READY WxH pitch P kva 0x..."！
log show --last 1m --style compact --predicate 'eventMessage CONTAINS "legacy-fb" OR eventMessage CONTAINS "scanout:"'

# 2) 只有看到 scanout READY 后，再打开显示管线事务钩子和武装 NVAccel！
sudo sysctl -w debug.nvaccel_iop=1
sudo sysctl -w debug.nvaccelfb=3

# 3) 采集武装后的状态日志（此时尚未重启 WindowServer）
sudo bash tools/collect_gtx970_logs.sh ~/Desktop/step3a-armed.log

# 4) 重启 WindowServer，让桌面切换至 GTX 970 Metal 加速渲染！
# （注意：这会注销当前桌面回到登录界面；若黑屏/灰屏，通过 SSH 采日志后 sudo reboot 即可 100% 恢复）
sudo killall -HUP WindowServer
```

重启 `WindowServer` 后（无论成功点亮还是遇到黑屏/灰屏/花屏），立刻采集：
```bash
sudo bash tools/collect_gtx970_logs.sh ~/Desktop/step3b-windowserver.log
```
如果花屏但有图像，再通过 SSH 测试切回全屏拷贝对比：
```bash
sudo sysctl -w debug.nvaccel_legacy_fullcopy=1
```

---

## 四、一键卸载 / 恢复
```bash
sudo bash package/legacyrm/install-legacyrm.sh --uninstall
```
如无法进桌面，在 OpenCore `boot-args` 加入 `-nvoff` 启动后再运行上述卸载命令。
