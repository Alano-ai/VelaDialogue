# VelaDialogue · Local Mandarin voice conversations

[中文](../README.md) · [Timing data](../benchmarks/README.md) · [Source](../live) · [License](../LICENSE)

A pause can mean “I am thinking” or “your turn.” VelaDialogue starts preparing speech during a pause but holds playback until the turn is complete. If the speaker resumes, the session discards the draft and transcribes the combined audio. During playback, the echo filter uses the speaker signal as a reference for interruption detection.

**Why measure early commits?** In one replay the user said “If today is Friday … what day is the day after tomorrow?” The previous version silently dropped the premise and answered only the second clause. The updated version kept both clauses and answered Sunday. Neither version spoke over the user in that case.

## Results and limits

On one Windows machine with an RTX 3090, median time from the last input sound to the first audible output sample fell from **1,227 to 830 ms**. P95 fell from 1,397 to 1,099 ms. We used 24 warm synthetic replays, simulated audio callbacks and no physical audio devices. In 14 separate pause and question cases, premature commits dropped from 9 to 0. These were development inputs. They do not establish performance for other speakers, rooms, or hardware. Early generation can waste compute.

## Try it

From a clone, run `python benchmarks/summarize.py` with Python 3.11. Only the standard library is needed. For tests on Windows, use a virtual environment, install `requirements-test.txt`, then run `python live/test_voice.py`. These checks need no weights or microphone.

The complete voice application is a research setup. It requires a separately prepared Windows runtime, Silero VAD, SenseVoice, Strata with Qwen4-35B-A3B UD-IQ4_XS, and Qwen3-TTS 1.7B CustomVoice Serena. See the [reference paths and versions](SETUP.md#runtime). There is no bundled installer. Once configured, launch `Start-Voice.cmd`. Click the orb to start or end a call. Speak or press Escape to interrupt. Right-click to exit.

The microphone starts off. The application stores up to 100 recent turns as plaintext in `private/conversations.json`. Do not upload that file. Weights and third-party software are excluded from this repository and retain [their own terms](../THIRD_PARTY.md).
