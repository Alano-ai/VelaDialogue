[![VelaDialogue · Local Mandarin voice conversations](../site/brand/banner.png)](https://alano-ai.github.io/VelaDialogue/?lang=en)

**[Listen online](https://alano-ai.github.io/VelaDialogue/?lang=en#listen) · [Windows releases](https://github.com/Alano-ai/VelaDialogue/releases) · [中文](../README.md) · [Discussions](https://github.com/Alano-ai/VelaDialogue/discussions)**

# VelaDialogue 1.0.0

“If today is Friday…” Pause. “What day is the day after tomorrow?”

VelaDialogue can start drafting during a pause and discard an unplayed answer if you continue. Once it starts talking, you can interrupt it by speaking. Chat, speech recognition and speech synthesis run locally with the built-in profiles. You can also select your own local service.

![Idle, listening, thinking and speaking with the default theme](orb-states.png)

## Start on Windows x64

Extract `VelaDialogue-v1.0.0-Windows.zip` into a writable folder. The desktop package includes a Rust + wgpu orb, a native settings window and a WASAPI audio library. First setup downloads Python, the selected runtime and model files. Read the [third-party information](../THIRD_PARTY.md) before installation.

| Entry point | Purpose |
| --- | --- |
| [Preview-Orb.cmd](../Preview-Orb.cmd) | Preview the animation without models or audio devices. Click to change state, press A to cycle, Escape to exit |
| [Start-Voice.cmd](../Start-Voice.cmd) | Start a real session. In a fresh folder this installs the CPU starter with Qwen2.5 0.5B and MeloTTS. Assets total about 936 MB before Python packages. Allow 4 GB |
| [Setup-Qwen4.cmd](../Setup-Qwen4.cmd) | Install and select Strata, Qwen4 35B A3B UD-IQ4_XS and Serena 1.7B. Allow 75 GB. The reference GPU is an RTX 3090 with 24 GiB and a driver that supports the CUDA 13 engine |
| [Models.cmd](../Models.cmd) | Configure models, audio devices, response timing, speaking speed, appearance, captions, privacy, history and memory. The desktop UI is in Chinese |

A source checkout requires an x64 Windows Rust toolchain with a linker. Run [Build-Orb.cmd](../Build-Orb.cmd) from the project root. The renderer needs Direct3D 12 or Vulkan. DirectComposition is preferred. To try layered rendering, set `$env:VELA_RENDERER = 'layered'` in your PowerShell session before launching the app. See the [desktop build guide](../orb/README.md).

## Controls

**The microphone starts off.** Once the orb is idle, click it or press Space while focused to start a call. Repeat to hang up. Drag with the left button to move it. Right-click the orb or tray icon for settings, call controls or exit. An optional Ctrl + Alt + V shortcut toggles the call. Escape interrupts an answer when interruptions are enabled.

Say “等一下” to stop an answer, “嗯嗯” to acknowledge it or “不对，改成周五” to make a correction. Room echo, background speech and overlapping voices can affect recognition. When an active call loses its device the app can attempt to reconnect up to three times. Hang up to cancel recovery. Selecting an explicit microphone prevents automatic fallback to a different input.

Settings apply while idle or after hanging up. The app rechecks saved preferences before connecting. A reload leaves the orb idle, and unreadable settings prevent the call from starting. For manual edits to [config.toml](../config.toml), restart the app. Use `voice.interruptions = false` to turn off both voice interruption and Escape when the setting follows the configuration file.

![Model selection with the high-end profile](settings.png)

## Configure models and storage

The CPU profile runs a local GGUF model through llama.cpp. The high-end profile uses Strata and Qwen3-TTS via CUDA. Both use Silero and SenseVoice. You can select a compatible Whisper export, another VITS model or a local OpenAI-compatible HTTP service on a loopback address. Set `VELA_LOCAL_API_KEY` in the launch environment if that service requires a key. Built-in services use temporary credentials and stop on exit. A separately managed service keeps running.

The default shared model library is `.cache\VelaDialogue\models` under your account. A pre-existing `E:\Models\models.json` selects the corresponding library. `VELA_MODELS` overrides both. Set it for installation and each subsequent launch.

```powershell
$env:VELA_MODELS = 'D:\Models'
.\Setup.cmd --no-start
.\Models.cmd doctor
.\Models.cmd probe
.\Start-Voice.cmd
```

Run the probe with the orb closed. It sends a fictional test prompt through the selected models and uses the Rust virtual audio queues without opening the microphone. A custom service will receive the test text. To select a previously installed profile, use `Models.cmd use starter` or `Models.cmd use qwen4`.

## Data controls

The app processes call audio in memory. By default it stores the last 100 text turns in `private/conversations.json` as plain text. Only fully played phrases count toward the saved reply. The retention limit is adjustable from 0 to 500. Private mode stops new history entries and disables memory access during calls. It leaves existing files intact. The history and memory pages let you review and delete existing information separately.

Hanging up clears temporary context and captions. Long-term memory is off by default. If enabled, “记住我叫小林” explicitly stores a name and “忘记我的名字” removes it. Up to 32 editable notes are stored in `private/memory.json`. Custom services receive the current transcript, style preferences, up to four recent turns and limited earlier context. Sharing stored notes requires a separate opt-in. Check how your service handles data and logs.

## Evidence and limits

The [historical demo](https://alano-ai.github.io/VelaDialogue/?lang=en#film) uses synthetic dialogue and the UI available when it was recorded. The packaged application was measured with real models and virtual Rust audio queues. On this test machine the median and P95 from end of input to audible output were 744 and 990 ms for the CPU starter and 989 and 1,362 ms for Qwen4 with Serena. Each profile had 24 regular trials and 12 pause or correction trials. None committed early. The built-in arithmetic and relative weekday rules answered two of the 24 regular questions on each profile. The medians for the remaining 22 were 795 and 998 ms respectively. [Package timings](../benchmarks/native-v1.csv) and [paired development data](../benchmarks/voice-v1.csv) are reported separately.

A [continuous-call series](../benchmarks/continuous-v1.csv) used a second synthesis of the same 18 inputs. Both profiles interrupted a correction on the first run. Another CPU trial treated a leading hesitation as a separate answer to a question. After adjusting both waits, each profile completed 18/18 turns on the final run. Median onset with context was 901 ms on CPU and 1,348 ms on the high-end profile. One high-end reply had a 90 ms gap with an empty output queue.

The sample was used for tuning. Latency depends on model choice, load and random sampling. The tests do not measure physical speaker delay or guarantee answer quality. See the [numerical data and method](../benchmarks/README.md), [acceptance notes](ACCEPTANCE.md) and [historical timing study](TURN_TIMING.md). Recalculate the tables with `python benchmarks/summarize_v1.py` using Python 3.11 and its standard library.

[Contributing](../CONTRIBUTING.md) · [Code of conduct](../CODE_OF_CONDUCT.md) · [Privacy and reporting](../SECURITY.md) · [Apache-2.0](../LICENSE)
