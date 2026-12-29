# v1.0.0 replay data

All inputs are fictional Mandarin sentences synthesized for this project. The tables contain test parameters, numeric measurements and outcomes. Audio, recognition text and generated answers are excluded. These are development runs on one machine. See [the acceptance report](../docs/ACCEPTANCE.md) for hardware, baseline changes, failures and limitations.

## Recompute published results

With Python 3.11, from the repository or ZIP root, run `python benchmarks/summarize_v1.py`. This only reads the four v1 CSV files using the standard library. It checks the schemas, case grids, finite timings, flags and the relationship between decisions and pass criteria. P95 uses linear interpolation at `0.95 × (n − 1)`.

- [voice-v1.csv](voice-v1.csv) includes both presets, each before and after the changes, 18 inputs and 2 passes, giving 144 rows. [The stimulus list](../live/bench_release.py) is in case order. Cases 1–12 are ordinary turns. Cases 13–18 include internal pauses of 480–820 ms and corrections. The second pass adds 470 ms of leading silence. Each trial uses empty dialogue history and stops at the first audible sample. The model stays warm. No microphone or speakers are involved.
- [native-v1.csv](native-v1.csv) contains 72 additional runs of the same inputs through the release package's Rust virtual queues and current local calculation rules. Run the paired commands below with `--native` in place of `--model-only` and give each output a fresh filename. Cases 1, 13 and 18 used built-in calculations in each pass. The report prints regular latency both including and excluding those answers.
- [continuous-v1.csv](continuous-v1.csv) covers twelve calls with persistent in-call context. Each preset had two six-turn runs (`short` and `repeat`) using the original Ryan input and four 18-turn runs (`extended`, `retest`, `buffered` and `final`) using a new synthesis of those sentences. All 168 turns are included. The two failed case 14 trials in `extended` led to a longer wait for incomplete spoken corrections. Both presets then replayed the same inputs for `retest` and again after tuning short-phrase buffering for Serena. In `buffered`, case 15 on CPU produced two requests. The final pass used the same inputs after adding a longer wait on a single hesitant hum, with capture offsets and first submission times enabled. The first short runs predate per-stage and queue counters, so those fields are blank.
- [interrupt-v1.csv](interrupt-v1.csv) has 768 cases with a native virtual stream, real voice activity detection and real SenseVoice recognition. Both quiet voice pairs have 3 seeds × 8 paths × 6 commands. Two new synthesis runs tagged `MeloTTS-2` and `Ryan-Serena-2` each add one more seed across the same paths and commands, yielding 384 quiet tests. Each of the 4 noise conditions has 2 seeds × 8 paths × 6 commands with MeloTTS. Seeds change the reply, injection time and synthesized room. The tests reuse command waveforms. Counts represent trials, not independent speakers.

### Interpreting turn latency

`before` identifies the working tree at the start of development. The two configurations differ in both scheduling and inference. The CPU preset also changed from int8 to FP32 speech synthesis. The old working tree, waveforms and runtime are not distributed.

`request_ms`, `endpoint_ms` and `onset_ms` are offsets from the end of the last input sample with absolute amplitude over 0.01. They mark preparation of the final answer, turn commitment and the first output sample over 0.01. Negative request time is allowed. A negative endpoint is an early commit. A negative onset is actual overlap in the simulation. The regular-turn P50 and P95 exclude early commits and errors. The within-one-second count uses all 24 regular inputs as the denominator. The baseline has one CPU timeout at 10 seconds. v1 uses a 20-second watchdog. All v1 regular inputs finished within the earlier timeout.

The stage columns record the last ASR call, first text token, first speakable phrase, TTS to first PCM and request to first PCM. Stage durations overlap. `drafts` counts provisional answers. `anticipated` indicates an early draft with an exact final transcript match, independent of the silence gate. Blank fields indicate unavailable measurements. `computed=1` flags an exact local arithmetic or relative-weekday answer. All the paired working-tree rows used the model, before the calculation path was added.

### Interpreting interruptions

`headset` is noise with no speaker leakage. The other paths simulate direct sound, room reflections, speaker saturation, drift, desktop reflections, a hall and a distant speaker. Delays span 47–215 ms. See [the room and noise models](../live/bench_echo.py) and [the replay harness](../live/bench_interrupt.py). Input and output advance in 10 ms virtual blocks. The voice detector processes 32 ms frames. `pause_ms` runs from the first injected sample above 0.008 to the block that tells playback to pause. It excludes execution time, the hardware buffer and acoustic decay. Negative values represent false early pauses and fail the trial.

| Input | Required outcome |
| --- | --- |
| echo | No pause or cancellation without a near-end speaker |
| stop / halt | Pause and cancel the current answer, leave the floor open |
| ack / agree | Continue, or pause briefly and resume, without cancellation |
| change | Pause, cancel, and redirect to a new request |

A redirect checks the action only. It does not grade the transcript or the answer. A resumed acknowledgement can still include a noticeable pause. Stop timings include nonnegative pauses even if the later action was wrong.

## Run a new synthetic test

Exit the orb first. Use the desktop Python for an installed package. In a source workspace use the interpreter containing the required model dependencies. All examples use the bundled presets and virtual devices. Existing output files are never overwritten.

```powershell
$py = ".\.tools\desktop\Scripts\python.exe"
# CPU speech assets and built Rust DLL
& $py -B -X utf8 live/bench_interrupt.py --out .tools/quiet.csv
& $py -B -X utf8 live/bench_interrupt.py --noise keys --count 2 --out .tools/keys.csv
& $py -B -X utf8 benchmarks/summarize_v1.py --interrupt .tools/quiet.csv

# Optional CUDA speech assets. A separate fixture uses Ryan and Serena.
& $py -B -X utf8 live/bench_interrupt.py --voices ryan --out .tools/other-voices.csv

# Generate the common Ryan input once, using just the high-end speech synthesizer.
& $py -B -X utf8 live/bench_release.py qwen4 --prepare
& $py -B -X utf8 live/bench_release.py starter --model-only --repeat 2 --out .tools/cpu.csv
& $py -B -X utf8 live/bench_release.py qwen4 --model-only --repeat 2 --out .tools/gpu.csv
& $py -B -X utf8 benchmarks/summarize_v1.py --turns .tools/cpu.csv
```

The release also includes [a continuous-call check](../live/bench_conversation.py). With the same fixture available, run either command below. Each run finishes all six replies, with no dialogue reset between them. The `short` order is 4, 2, 1, 7, 9, 18. It reports the number of submitted questions and completed phrases, onset, longest completely silent block sequence between nonzero audio blocks, and history size. A missing answer, early onset, extra submission, unbounded or uncleared history fails the check. Natural low-level pauses can differ from this digital silence metric.

```powershell
& $py -B -X utf8 live/bench_conversation.py starter
& $py -B -X utf8 live/bench_conversation.py qwen4
```

To test only Mandarin speech boundaries, run `live/bench_release.py starter --endpoints` with the desired fixture. It runs Silero and SenseVoice synchronously over the 18 inputs and 16 offsets from 0 to 480 samples in 32-sample (2 ms) steps. The 160-sample capture blocks cycle through these offsets within a 512-sample detection frame. Each turn must produce exactly one accepted, nonempty request at or after the last active sample. Each recognition is checked twice, once after a question and once without one. An affirmative can count as an answer to a question. Fillers and stop commands are ignored. This test does not evaluate the transcript's meaning, run a chat model or open an audio stream.

To run without a CUDA model, make a separate CPU fixture and use it throughout. Its voice differs from the published paired set.

```powershell
& $py -B -X utf8 live/bench_release.py starter --prepare --fixture .tools/bench/lite.npz
& $py -B -X utf8 live/bench_release.py starter --fixture .tools/bench/lite.npz --endpoints
& $py -B -X utf8 live/bench_release.py starter --fixture .tools/bench/lite.npz --native --out .tools/lite.csv
& $py -B -X utf8 live/bench_conversation.py starter --fixture .tools/bench/lite.npz --all --out .tools/call.json
& $py -B -X utf8 benchmarks/summarize_v1.py --calls .tools/call.json
```

`--all` runs all 18 inputs in one call. The optional JSON report records the longest run of all-zero output blocks between nonzero blocks (`gap_ms`), time spent with an empty queue during such gaps (`empty_ms`), the largest virtual scheduling delay (`max_late_ms`) and stage counters. An `ok` turn requires one question, nonnegative onset, and at least one completed, nonempty reply phrase. New runs also reject early submission and record its first timestamp relative to the input tail (`commit_ms`), the input start position within a 512-sample frame (`offset`) and the number of 10 ms blocks processed (`blocks`). These fields are blank for older trials. Latency percentiles cover these turns only. Maximum gap includes failed turns. In a split turn it may span a second user utterance. Only the last answer supplies the per-stage counters in that case. The pass criterion does not score the meaning of a reply. The JSON report includes checks for bounded history and clearing at hangup. Both must succeed before the summaries are computed.

Other noise choices are `fan`, `rustle` and `chime`. `--fixture` selects a local synthetic NPZ file. By default the tools cache test-only inputs under `.tools/bench`. Add `--native` to the paired test for Rust virtual queues, or `--no-anticipate` to disable in-utterance drafting. The published paired data use the Python playback clock for comparison with the baseline. CPU-only installations can use `Models.cmd probe` and the first two interruption commands without the CUDA model.

Synthesis varies across runs and hardware. Reuse the same fixture when comparing changes. The original paired input had SHA-256 `5cf2d95ef7b7d363fb75588fa45b44c4cd4fbb58a663f0891ed593b3bfe7da18`. The 18-turn calls use a second Ryan fixture with SHA-256 `0fea5aecba5d713f3fb935a5e43bee6679857867e7513a6fac5db005421698ac`. A CPU-synthesized boundary test fixture had SHA-256 `8889d27a41a7e0d4819d0ed90f7076c1f7b1333eeee3ff2998975e9e7c0edab6`. The MeloTTS and Ryan/Serena interruption inputs had `a3d7f3a2102bfa7b064f6c87e1ea98c57ead35241f996e7ccede2c00b9de4917` and `0ada294136513fcd15eac958416ea966c87fce8da0a66a4c9b6693e9400ca125`. The two additional interruption fixtures had `98d4763120b7805cca1bd7ae986f23e225f4381e6314ea973f9e2a624fdd1d13` and `95c727d5795307b69b502a0149448f1c938d9414e43972de026dbe033870bbfa`. An initial Ryan stop command exceeded the four-second input window. That input was regenerated before scoring. Offline input preparation allows up to three attempts for an overlong sample and prints each rejection. The real-time playback path never repeats an audible answer in response to this limit.

## Stress-test streamed synthesis

With the CUDA speech profile installed and the orb closed, [bench_stream.py](../live/bench_stream.py) synthesizes four groups of very short Mandarin clauses with Serena 1.7B. It models a four-clip output queue by tracking deadlines, without opening a device. Only numerical counters are saved. To repeat with new sampling, use `--seed 1024`. The default seed is 491.

```powershell
& $py -B -X utf8 live/bench_stream.py --speed 100 --out .tools/stream-100.json
& $py -B -X utf8 live/bench_stream.py --speed 120 --out .tools/stream-120.json
```

The clock starts at synthesis, with the full text already available. `first_ms` is the delay until the first playable PCM block. `rtf` divides synthesis time, excluding waits for the output queue, by audio duration. Values above one indicate that synthesis took longer than playback. An empty period over 5 ms is counted as a gap. `boundary` indicates that the preceding clip completed a phrase. `internal` counts gaps inside a phrase. These estimates exclude dialogue model latency, silence within generated audio and physical device buffers.

## Original research preview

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
