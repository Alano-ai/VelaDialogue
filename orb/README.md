# Windows 桌面端

Rust 工作区包含 [语音球](src/main.rs)、[音频库](audio/src/lib.rs) 和 [设置窗口](settings/src/main.rs)。Windows x64 安装包里已有三个编译产物。运行它们无需 Qt 或 Rust 工具链。

## 正式对话与独立预览

- [Start-Voice.cmd](../Start-Voice.cmd) 先启动语音球，再在后台加载模型。默认关麦，单击或空格接通和挂断。按住左键拖动。允许打断时，Esc 取消当前回复。右键球体或托盘打开菜单，退出可用菜单或 Alt + F4。全局快捷键 Ctrl + Alt + V 需在设置中开启。
- [Models.cmd](../Models.cmd) 打开原生设置。支持模型、设备、对话方式、语音球、隐私、历史和长期记忆。设置页面由 egui 绘制，Python 处理文件、设备枚举和本机服务发现。
- [Preview-Orb.cmd](../Preview-Orb.cmd) 只运行界面。单击或空格逐一切换状态，数字键 1–6 对应待机、倾听、思考、说话、加载、错误。按 A 轮播，Esc 或右键退出。预览不启动语音模型或使用音频设备。

## 从源码构建

需要带链接器的 Windows x64 Rust 工具链。首次构建需要获取锁定的依赖，脚本优先使用项目里的 `.tools\orb-rust`，否则使用当前终端的 Cargo。先关闭正在使用本项目文件的窗口，再从仓库根目录运行。

```powershell
.\Build-Orb.cmd
.\Preview-Orb.cmd
```

脚本编译整个工作区并将 `Vela-Orb.exe`、`Vela-Settings.exe`、`vela_audio.dll` 复制到 `dist`。修改源码后重新运行。默认构建用 `--remap-path-prefix` 隐去本机 Cargo 缓存路径。已显式设置 `RUSTFLAGS` 或 `CARGO_ENCODED_RUSTFLAGS` 时会保留原参数，制作分发包时请在自定义参数中包含路径映射。下面带 `--include-ignored` 的命令还会使用 GPU 进行离屏渲染，不会接通麦克风。

```powershell
cargo fmt --manifest-path orb/Cargo.toml --all --check
cargo test --manifest-path orb/Cargo.toml --release --workspace --locked
cargo test --manifest-path orb/Cargo.toml --release --workspace --locked -- --include-ignored
```

可以导出四状态图，或 12 秒、24 FPS 的 APNG。指定的同名文件会被替换。

```powershell
.\dist\Vela-Orb.exe --sheet states.png
.\dist\Vela-Orb.exe --animation preview.apng
```

## 渲染与通话

[会话进程](../live/voice_app.py) 持有实例锁，管理模型、通话和设备生命周期。语音球以 `--live` 模式通过继承的标准输入输出管道收发 UTF-8 消息。向窗口发送确认状态、0–1000 的音量、外观参数、提示，以及主动启用的字幕或性能数据。音频、密钥和记忆库均不进入这条管道。反向只接收窗口就绪、通话控制、位置和打开设置的指令。最新状态合并为有限的快照，菜单打开期间仍可持续接收。管道关闭时结束通话。

[渲染器](src/render.rs) 优先将 wgpu 的 Direct3D 12 画面交给 DirectComposition 合成，常规帧无需从 GPU 读回。初始化失败时改用透明分层窗口，读取 GPU 输出的预乘 BGRA 像素。图形适配器需支持所选后端。可在当前终端用 `$env:VELA_RENDERER = 'layered'` 测试兼容路径，或用 `'direct'` 只测试直接合成。新开终端即可恢复自动选择。

默认待机目标 15 FPS，允许调整到 10–24 FPS。安静倾听和加载的目标为 24 FPS，活跃语音、思考、回答、悬停和预览为 60 FPS。实际速度随显卡和负载变化。

[原生音频](audio/src/wasapi.rs) 使用 WASAPI 共享模式、事件驱动和专用线程。输入为 16 kHz，按 512 帧交给会话。输出为 24 kHz，以 240 帧为单位提供回声参考。播放队列带有请求编号、暂停开关和完成事件，取消旧请求时拒绝迟到的数据。Python 绑定在 [native_audio.py](../live/native_audio.py)。虚拟句柄使用同一个队列引擎，但不创建 WASAPI 客户端。更多使用细节见[语音说明](../docs/VOICE.md)。
