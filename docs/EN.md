[![VelaDialogue · Local Mandarin voice conversations](../site/brand/banner.png)](https://alano-ai.github.io/VelaDialogue/?lang=en)

<div align="center">

**[Listen online](https://alano-ai.github.io/VelaDialogue/?lang=en#listen) · [Watch the 37-second demo](https://alano-ai.github.io/VelaDialogue/?lang=en#film) · [Windows ZIP](https://github.com/Alano-ai/VelaDialogue/releases/download/v0.2.0/VelaDialogue-v0.2.0-Windows.zip) · [中文](../README.md) · [Discussions](https://github.com/Alano-ai/VelaDialogue/discussions)**

[![Windows tests](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml)
[![Preview](https://img.shields.io/badge/preview-v0.2.0-7966c9)](https://github.com/Alano-ai/VelaDialogue/releases/tag/v0.2.0)
[![License](https://img.shields.io/badge/license-Apache--2.0-2d827b)](../LICENSE)

</div>

# VelaDialogue · Local Mandarin voice conversations

“If today is Friday…” Pause. “What day is the day after tomorrow?”

A voice assistant can lose the premise before you hear a single word. VelaDialogue can draft a reply during the pause and hold back playback. When you continue, it discards that draft and transcribes both parts together. Once the reply starts, you can interrupt it by speaking.

This open-source Windows research framework lets you keep turn detection, echo handling and playback while changing the chat, speech recognition or synthesis model.

## Hear the difference

| Selected synthetic replay | What to listen for |
| --- | --- |
| [Pause](https://alano-ai.github.io/VelaDialogue/?lang=en&clip=pause#listen) | A 640 ms gap after “Friday”. Does the answer keep the premise? |
| [Interruption](https://alano-ai.github.io/VelaDialogue/?lang=en&clip=stop#listen) | “Wait a second” cuts a bedtime story short. |
| [Follow-up](https://alano-ai.github.io/VelaDialogue/?lang=en&clip=mint#listen) | A new sprout prompts a question about the wait. |
| [Tone](https://alano-ai.github.io/VelaDialogue/?lang=en&clip=calm#listen) | A tired speaker gets a short, soft reply. |

Ryan reads fictional prompts. SenseVoice transcribes them, Qwen4 writes the replies and Serena speaks them. These clips preserve the waits within each take. They are selected model replays with simulated audio devices. Self-corrections and long pauses can still cause an early response. [Recording notes](DEMO.md) · [Download the video](https://alano-ai.github.io/VelaDialogue/media/VelaDialogue.mp4) · [English captions](../site/media/en.vtt)

## Run on Windows x64

[Download the v0.2.0 ZIP](https://github.com/Alano-ai/VelaDialogue/releases/download/v0.2.0/VelaDialogue-v0.2.0-Windows.zip) and extract it into a writable folder. Check the [release checksum](https://github.com/Alano-ai/VelaDialogue/releases/tag/v0.2.0) and [third-party terms](../THIRD_PARTY.md). First setup uses the internet, curl.exe and Windows PowerShell. The installer places Python 3.11 and dependencies under `.tools`. Set the process variable `VELA_MODELS` before setup and launch to reuse a shared model library.

| Goal | Double-click | Requirements |
| --- | --- | --- |
| Try the CPU starter | [Start-Voice.cmd](../Start-Voice.cmd) | Qwen2.5 0.5B, MeloTTS, Silero, SenseVoice and llama.cpp total about 820 MB before Python packages. Allow 4 GB. |
| Reproduce the demo setup | [Setup-Qwen4.cmd](../Setup-Qwen4.cmd) | Strata, Qwen4 35B A3B UD-IQ4_XS and Serena 1.7B. Allow 75 GB. Tested on an RTX 3090 with 24 GiB and a driver compatible with CUDA 13. |
| Change installed models | [Models.cmd](../Models.cmd) | Pick a GGUF, the Strata preset or a local OpenAI-compatible server. Save and restart the orb. |

Click the blue orb or press Space to start or end a call. Speak or press Escape to interrupt. Right-click to quit. Set `voice.interruptions = false` in [config.toml](../config.toml) to disable interruptions.

**Privacy** · The microphone starts off. The desktop app keeps up to 100 recent turns in plain text in `private/conversations.json`. It does not retain call recordings. A configured chat server receives transcripts and up to four previous turns. Use a server you trust.

## Bring your own local model

1. For a server such as Ollama or LM Studio, load a chat model and choose 本机服务 in the Chinese-language picker. Enter a URL such as `http://127.0.0.1:11434/v1` and the exact model ID, or click 读取列表 to discover models. Optional credentials come from `VELA_LOCAL_API_KEY`.
2. Keep the default speech components or switch to compatible sherpa-onnx Whisper, VITS or Qwen3-TTS CustomVoice. For CUDA speech with another chat model run `Setup.cmd --serena --no-start`. Dynamic delivery requires the 1.7B CustomVoice model.
3. Save with 保存选择, quit and reopen the orb. Keep external services running. Use `Models.cmd doctor` to check files and, with the orb closed, `Models.cmd probe` to replay a synthetic turn without opening audio devices.

[Setup reference](SETUP.md) · [Chat adapter](../live/compat.py) · [Speech adapters](../live/providers.py) · [Turn detection](../live/voice_turns.py) · [Playback](../live/voice_session.py) · [Echo handling](../live/echo_guard.py)

## What we measured

Historical v0.1.0 results on one Windows machine with an RTX 3090, Qwen4 and Serena. These measurements cover the original experiment, separate from the demo clips and the CPU starter.

| Measure | Before | v0.1.0 |
| --- | ---: | ---: |
| Median time from final input sound to first output sound | 1,227 ms | **830 ms** |
| P95 | 1,397 ms | **1,099 ms** |
| Replies within one second | 0/24 | **20/24** |
| Early commits on long pauses | 4/4 | **0/4** |
| Early commits on spoken questions | 5/10 | **0/10** |

Timing uses 24 warm synthetic replays with simulated callbacks. The two separate early-commit groups cover 14 more inputs. Neither version spoke early on the 38 paired inputs, though the earlier version committed nine partial turns. These development samples cannot predict performance in other rooms. Early generation can waste compute.

Use Python 3.11 to recalculate the [timing data](../benchmarks/README.md) with `python benchmarks/summarize.py`. For model-free tests, install `requirements-test.txt` in a virtual environment and run `python -B -X utf8 -m unittest discover -s live -p "test_*.py"`.

[Report a reproducible example](https://github.com/Alano-ai/VelaDialogue/issues/new/choose) · [Contributing](../CONTRIBUTING.md) · [Code of conduct](../CODE_OF_CONDUCT.md) · [Media kit](launch/README.md) · [Security](../SECURITY.md)

Original code is under [Apache-2.0](../LICENSE). Models, voices and dependencies retain their [own terms](../THIRD_PARTY.md). Please keep conversations, recordings and keys out of public issues.
