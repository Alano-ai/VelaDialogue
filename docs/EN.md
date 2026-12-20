# VelaDialogue · Local Mandarin voice conversations

[中文](../README.md) · [Timing data](../benchmarks/README.md) · [Source](../live) · [License](../LICENSE)

A pause can mean “I am thinking” or “your turn.” VelaDialogue starts preparing speech during a pause but holds playback until the turn is complete. If the speaker resumes, the session discards the draft and transcribes the combined audio. During playback, the echo filter uses the speaker signal as a reference for interruption detection.

**Why measure early commits?** In one replay the user said “If today is Friday … what day is the day after tomorrow?” The previous version silently dropped the premise and answered only the second clause. The updated version kept both clauses and answered Sunday. Neither version spoke over the user in that case.

## Results and limits

On one Windows machine with an RTX 3090, median time from the last input sound to the first audible output sample fell from **1,227 to 830 ms**. P95 fell from 1,397 to 1,099 ms. We used 24 warm synthetic replays, simulated audio callbacks and no physical audio devices. In 14 separate pause and question cases, premature commits dropped from 9 to 0. These were development inputs. They do not establish performance for other speakers, rooms, or hardware. Early generation can waste compute.

## Try it

From a clone, run `python benchmarks/summarize.py` with Python 3.11. Only the standard library is needed. For tests on Windows, use a virtual environment, install `requirements-test.txt`, then run `python -m unittest discover -s live -p "test_*.py"`. These checks need no weights or microphone.

### Run on Windows x64

[Download and extract the source ZIP](https://github.com/Alano-ai/VelaDialogue/archive/refs/heads/main.zip) into a writable directory. Review [third-party terms](../THIRD_PARTY.md) before setup. The first run needs internet access, curl.exe and Windows PowerShell. The installer puts Python 3.11 and dependencies under .tools. Set the process variable VELA_MODELS before setup and launch to reuse an existing library. The default is ~/.cache/VelaDialogue/models, or E:/Models on machines with an existing E:/Models/models.json.

- **Start-Voice.cmd** automatically installs the CPU starter on a fresh checkout. Qwen2.5 0.5B, MeloTTS, SenseVoice, Silero and llama.cpp total about 820 MB before Python dependencies. This is a functional demo. The numbers above refer to the full research setup.
- **Setup-Qwen4.cmd** installs and selects Qwen4 with Strata and Serena 1.7B. Allow 75 GB and a compatible NVIDIA driver for the CUDA 13 engine. The reference GPU is an RTX 3090 with 24 GiB. Use Setup.cmd --serena --no-start if you want CUDA speech with another chat model.
- **Models.cmd** opens a separate Chinese-language picker. Choose GGUF, the Strata preset or a local OpenAI-compatible server. Enter a URL such as http://127.0.0.1:11434/v1 and the exact model ID, or click 读取列表 for discovery. Optional credentials come from VELA_LOCAL_API_KEY. Only use servers you trust with transcript text. Save with 保存选择, exit the orb and relaunch. Keep the model server running if you started it yourself.
- **Models.cmd doctor** checks required files. **Models.cmd probe** runs a synthetic turn with the selected models and simulated playback. Exit the orb first.

Once blue, click the orb to start or end a call. Speak or press Escape to interrupt. Right-click to exit.

The microphone starts off. The application stores up to 100 recent turns as plaintext in `private/conversations.json`. Do not upload that file. Weights and third-party software are excluded from this repository and retain [their own terms](../THIRD_PARTY.md).
