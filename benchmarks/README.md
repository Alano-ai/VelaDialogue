# Reading the paired replay data

Run `python benchmarks/summarize.py` from the repository root with Python 3.11. This recomputes statistics from the published rows. It does not run a model.

[turns.csv](turns.csv) contains only case numbers, group labels, and timing values from synthetic Mandarin inputs. No audio, transcripts, personal conversations, or model outputs are included. The before and after runs used the same inputs. They are two experimental configurations, not separate Git tags.

| Suite | Cases | Purpose |
| --- | --- | --- |
| regular | 0–23 | 12 scenarios, repeated with 470 ms of extra leading silence. The headline latency uses only these rows. |
| pause | 24–27 | Four utterances with internal pauses. |
| question | 28–37 | Ten spoken tasks. Timing does not measure answer correctness. |
| extended | 9 after-only rows | Add 320 ms inside each previously truncated input. IDs match the original cases. These are tuning examples. |

Times use milliseconds. The reference for `commit_ms`, `request_ms` and `onset_ms` is the last input sample above an absolute amplitude of 0.01. The first commit can precede a corrected request. Negative commit time indicates early submission. Negative onset time indicates that the assistant actually spoke over the user. A provisional request alone counts as neither.

`asr_ms` is the duration of the last recognition call. `language_ms` measures the worker's time to its first speakable phrase. `tts_ms` measures the time from that phrase to its first PCM block. These stages may overlap with the wait for turn completion. Do not sum them to estimate time to first sound.

P95 uses linear interpolation at position 0.95 × (n − 1). A fresh run with [bench_voice.py](../live/bench_voice.py) synthesizes a different set of inputs. The original waveforms and the earlier runtime are not distributed. See [method and limits](../docs/TURN_TIMING.md).
