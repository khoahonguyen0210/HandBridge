<div align="center">

# HandBridge

**Control your mouse with one hand in front of your webcam, or with recorded wrist muscle signals. Everything runs on your own computer.**

[![CI](https://github.com/khoahonguyen0210/HandBridge/actions/workflows/ci.yml/badge.svg)](https://github.com/khoahonguyen0210/HandBridge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-5C3EE8?logo=opencv&logoColor=white)
![MediaPipe](https://img.shields.io/badge/MediaPipe-0097A7)
![NumPy](https://img.shields.io/badge/NumPy-013243?logo=numpy&logoColor=white)
![ONNX Runtime](https://img.shields.io/badge/ONNX_Runtime-005CED?logo=onnx&logoColor=white)
![C](https://img.shields.io/badge/C-A8B9CC?logo=c&logoColor=black)
![C++](https://img.shields.io/badge/C++-00599C?logo=cplusplus&logoColor=white)
![ESP32](https://img.shields.io/badge/ESP32-E7352C?logo=espressif&logoColor=white)
![Arduino](https://img.shields.io/badge/Arduino-00878F?logo=arduino&logoColor=white)
![PlatformIO](https://img.shields.io/badge/PlatformIO-F5822A?logo=platformio&logoColor=white)
![Wokwi](https://img.shields.io/badge/Wokwi-simulator-4B32C3)
![pytest](https://img.shields.io/badge/pytest-0A9EDC?logo=pytest&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/CI-GitHub_Actions-2088FF?logo=githubactions&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

</div>

HandBridge watches your hand through the webcam and turns what you do into mouse moves, clicks, drags, and scrolls. It can also send the same actions to a small device over a serial connection. The device code is written in C and runs on a simulated ESP32 board. A held hand pose can also turn a light on or off. For now, these light actions run in a dry-run mode that only prints them.

The same gesture engine has a second input: wrist EMG (electrical signals from the forearm muscles). It replays recordings from Meta's public sEMG dataset through Meta's discrete-gesture model, run with ONNX Runtime. **The EMG input replays recorded data in real time. It is not a live wristband.**

## Overview

A mouse or trackpad is not always the easiest way to use a computer. This project asks a simple question: can one hand in front of an ordinary laptop webcam do the same job, safely and smoothly, with no extra hardware?

It also asks whether the same rules can be driven by a different sensor. The gesture engine only needs a gesture, a pointer position, and a time, so a webcam and a wrist EMG recording can feed it in the same way.

It also has a third part for anyone interested in small devices. The app can send each mouse action to a device as a short message. The device code is written in C, a second program written in C++ checks it, and it runs on a simulated microcontroller.

## Key features

- **Hand tracking**: finds 21 points on your hand in every webcam frame. Nothing goes to the cloud.
- **Simple gesture rules**: pointing, clicking, dragging, right clicking, and scrolling are found by measuring distances between your fingers. No trained gesture model is needed.
- **Safe mouse control**: a click happens once, a button never gets stuck, and there are several ways to stop the app.
- **Dry run**: shows what the app sees on screen without touching your mouse.
- **Device protocol in C**: sends mouse actions to a device as small messages, with a check for damaged data. The device lets go of every button if the computer goes quiet.
- **Fuzz testing**: a second parser written in C++ reads the same messages as the C parser, and the two must always agree. "Fuzzing" means feeding a program huge amounts of damaged or random input to find crashes.
- **Wokwi demo**: the device code runs on a simulated ESP32 board with a small screen and three LEDs.
- **Latency budget**: times every stage of each frame and reports the median (p50), the 95th percentile (p95), and the 99th percentile (p99), plus missed camera frames and CPU use.
- **Newest frame first**: an optional capture thread keeps only the newest frame, so one slow frame does not make the next frame older.
- **Replay benchmark**: plays recorded clips back at their real speed, so every change is measured on the same input. It reports how many clips were recognized correctly and how long each frame took.
- **Two MediaPipe modes**: VIDEO mode handles every frame in order. LIVE_STREAM mode lets MediaPipe skip frames when it is busy. A setting picks the mode, and the replay benchmark compares the two.
- **Two inputs, one engine**: the webcam path and the EMG path both produce the same small input record. The gesture rules, the safety checks, and the mouse controller are shared.
- **Streaming EMG inference**: the model runs on each new block of samples. The last samples and the model's memory are carried from one block to the next, so the result matches one pass over the whole recording.
- **Light actions (dry run)**: hold a pose for one second to turn a light on or off or to change its brightness. Only these four actions exist.

| Gesture | On your computer | In the Wokwi simulator (`--serial`) |
|---|---|---|
| Point with your index finger | Move the cursor | The dot moves on the OLED screen |
| Quickly pinch your thumb and index finger | Left click | The green LED flashes |
| Pinch and hold, then move | Drag | The green LED stays on and the filled dot moves |
| Pinch your thumb and middle finger | Right click | The blue LED flashes |
| Raise your index and middle fingers, then move your hand | Scroll | The `S` number goes up or down |
| Press `p` | Pause or resume | The screen shows `PAUSED` and any held button is released |
| Press `q` or Esc | Quit | All buttons are released. After 5 seconds the board plays its demo |

Light actions are off by default. To turn them on, set `devices.enabled = true` in your settings file. You must hold each pose for 1 second, and two actions are always at least 2 seconds apart.

| Held pose | Light action |
|---|---|
| Open hand, all fingers straight | Light on |
| Fist | Light off |
| Index, middle, and ring fingers straight | Brightness up |
| Only the little finger straight | Brightness down |

With `--input emg-replay`, gestures found in the recording drive the same engine. The names are the gestures of Meta's model, and you can change the mapping in the `[emg]` settings.

| EMG gesture | Engine input | Result |
|---|---|---|
| `index_press`, then `index_release` | Left pinch held | Click, or drag if held for 350 ms |
| `middle_press`, then `middle_release` | Right pinch held | Right click |
| `thumb_up` or `thumb_down` | Scroll | One scroll step up or down |
| `thumb_in` or `thumb_out` | Pointer step | The cursor moves left or right |
| `thumb_click` | Pause key | Pause or resume |

## Architecture

```mermaid
flowchart LR
    W[Webcam or<br/>replay clip] --> C[Camera<br/>newest frame, mirror]
    C --> T[Hand tracker<br/>MediaPipe, 21 points<br/>VIDEO or LIVE_STREAM]
    T --> CR[Camera reader<br/>points to gesture and pointer]
    E[Recorded wrist EMG<br/>HDF5, 16 channels, 2000 Hz] --> X[EMG model<br/>ONNX Runtime, streaming]
    X --> DE[Event decoder<br/>threshold 0.35, 50 ms]
    CR --> F[Input record<br/>gesture, pointer, scroll, time]
    DE --> F
    F --> R[Gesture rules<br/>state machine]
    R --> M[Mouse controller]
    M --> O[Operating system mouse<br/>PyAutoGUI]
    R --> P[Preview window]
    M -.-> S[Serial backend]
    S -.-> D[C device code<br/>ESP32 in Wokwi]
    T -.-> L[Light actions<br/>held poses, dry run]
```

- **Camera** reads a frame and flips it like a mirror, so moving your hand right moves the cursor right. With `camera.latest_frame_only = true`, a thread reads the camera and keeps only the newest frame. In the replay benchmark, a recorded clip takes the place of the webcam.
- **Hand tracker** uses MediaPipe's ready-made hand model to find 21 points on your hand. In VIDEO mode, the app waits for each result. In LIVE_STREAM mode, the app does not wait and uses the newest result that MediaPipe has finished.
- **Camera reader** decides which gesture you are making from those points. A finger counts as straight when its tip is farther from the wrist than its middle joint. A pinch is the gap between two fingertips divided by the size of your hand, so it works the same near or far from the camera.
- **Input record** holds one gesture, one pointer position, one scroll position, and the time. Both inputs make one record per step, so the gesture rules never see hand points or EMG samples.
- **EMG path** reads the recording at its real speed. Each step, the new samples go to the model, which gives the chance of each of 9 gestures every 5 ms. A gesture counts when its chance rises to 0.35 or above. An event less than 50 ms after the last one is dropped, except that a release is only dropped after the same release. These are the rules of Meta's own scorer (`cler.py`). A short hold after each event makes sure a quick tap still becomes one click.
- **Gesture rules** wait for a gesture to last 3 steps, tell a click from a drag, and release buttons safely.
- **Mouse controller** smooths the cursor and sends each action to the system mouse. With `--serial`, it sends the action to the device instead.
- **Light actions** look for four held poses that the mouse gestures do not use. They accept only light on, light off, brightness up, and brightness down. Pausing the app also pauses them.

## Tech stack

| Component | Technology | Purpose |
|---|---|---|
| App | Python 3.12 | Main program |
| Camera | OpenCV | Read webcam frames and draw the preview |
| Hand tracking | MediaPipe Hand Landmarker (pretrained), NumPy | Find 21 points on the hand |
| Mouse control | PyAutoGUI | Move, click, drag, and scroll the system mouse |
| EMG input (optional) | ONNX Runtime, h5py, Meta's sEMG discrete-gesture model | Read EMG recordings and run the model |
| Device code | C11, CRC-16 | Read messages from the computer on the device |
| Reference parser | C++17, libFuzzer | Check the C parser with fuzz testing |
| C checks | MSVC, Clang, GCC, AddressSanitizer, UBSan | Build the C code and catch memory mistakes and other hidden bugs |
| Simulated hardware | ESP32 (Arduino), SSD1306 OLED, PlatformIO, Wokwi, pyserial | Run the device code on a simulated board and connect the app to it |
| Testing and quality | pytest, Ruff, mypy | Run tests, check code style, and check types |
| CI and release | GitHub Actions, setuptools, build | Run the checks on every push and build release packages |

## Data model

**Hand points.** For every frame, the tracker returns 21 points on the hand. Each point has an x and y position between 0 and 1 (relative to the frame) and a depth value. The gesture rules use only these points, never the picture itself.

**Input record.** Each step makes one record: the gesture (point, left pinch, right pinch, scroll, none, or unsure), a pointer position between 0 and 1, a scroll position, and the time in milliseconds.

**EMG recordings and model.** A recording is an HDF5 file with a `data` table. Its `emg` field holds 16 channels per sample at 2000 samples per second. The app expects an ONNX model with inputs `emg` (1 x 16 x samples), `h0` and `c0` (the LSTM memory), and outputs `logits`, `h1`, and `c1`. The model file must list its gesture names in its metadata, under `gestures`. It may also list `kernel`, `stride`, and `sample_rate`.

**Serial messages.** With `--serial`, each mouse action is sent as one small binary message. This example moves the cursor 12 pixels right and 5 pixels up:

```text
A5 01 10 07 04 0C 00 FB FF 28 9E
```

| Bytes | Field | Meaning |
|---|---|---|
| `A5` | Start | Marks the start of every message |
| `01` | Version | Protocol version 1 |
| `10` | Type | `MOVE`. Other types are `BUTTON`, `SCROLL`, `HEARTBEAT`, and `RELEASE_ALL` |
| `07` | Sequence | The message number, so each reply can be matched to its message |
| `04` | Length | Size of the data part, from 0 to 16 bytes |
| `0C 00 FB FF` | Data | Move by x = 12 and y = -5. Each is a 16-bit number, low byte first |
| `28 9E` | CRC | A check number calculated from the bytes between the start and the CRC, low byte first. The device uses it to spot damaged messages |

The device replies `ACK` (received) to every good message, and `NACK` (rejected) with a reason to every bad one.

## Gestures and safety

- **A click happens once.** A pinch must last 3 frames to count, and your fingers must open a little wider before it ends. A shaky pinch cannot click twice.
- **The click lands where you pointed.** The cursor stops moving when a pinch starts, so closing your fingers does not push it away.
- **A short pinch clicks, a long pinch drags.** Holding a pinch for 350 ms turns it into a drag.
- **No hand, no action.** If your hand leaves the camera view during a drag, the button is released after 5 frames. A second check in the main loop also releases any held button.
- **You can always stop it.** Press `p` to pause and `q` or Esc to quit. Moving the real cursor into a screen corner stops the app, and so does Ctrl+C in the terminal.
- **Every exit cleans up.** The buttons, camera, model, and window are released in a fixed order, even after an error.

All numbers here are starting values. You can change them in [`config/default.toml`](config/default.toml).

## Device code in C and C++

The device code is plain C, written so it could run on a small microcontroller. It checks every message with a CRC, recovers after random bytes, rejects anything it does not understand, and releases all buttons if the laptop stops sending.

To check this code, a second parser was written separately in modern C++ from the protocol rules. Both parsers read the same streams of bytes, and any difference counts as a bug. The C++ side calculates the CRC a different way, so the CRC is tested too. CI runs 200,000 damaged streams, and libFuzzer (a tool that invents tricky inputs) searches for new ones on its own. As a proof that the test works, a bug was planted in the C parser on purpose, and the test found 26,448 streams where the two parsers disagreed.

```bash
python firmware/build.py --test --sanitize
python firmware/build.py --fuzz 120
```

The [`firmware/wokwi/`](firmware/wokwi/) folder runs the same C files on a simulated ESP32 with a small OLED screen and three LEDs. The board shows each action, as listed in the right column of the gesture table. When no app is connected, it plays a demo that also sends bad messages, so you can watch the device reject them. No real board was used. Setup steps, the screen layout, and manual checks are in [`firmware/wokwi/README.md`](firmware/wokwi/README.md).

## Project roadmap

- [x] **Phase 1, Project setup**: the code skeleton and a settings file.
- [x] **Phase 2, Gestures and mouse**: the gesture rules and the mouse controller.
- [x] **Phase 3, Camera and hand tracking**: webcam capture and MediaPipe's 21 hand points.
- [x] **Phase 4, App loop**: the preview window, the pause and quit keys, and a clean shutdown after errors.
- [x] **Phase 5, Scripts and CI**: benchmark, recording, and evaluation scripts, automatic checks on Linux and Windows, and release packages.
- [x] **Phase 6, Speed**: found the slow parts and changed the camera driver, from 9.8 to 16.4 to 19.5 frames per second.
- [x] **Phase 7, Device protocol**: C device code with a CRC, a silence timeout, and tests that catch memory bugs.
- [x] **Phase 8, Fuzz testing**: a C++ parser checks the C parser.
- [x] **Phase 9, Wokwi demo**: the device code runs on a simulated ESP32.
- [x] **Phase 10, Latency budget**: p50, p95, and p99 for every stage, missed camera frames, and CPU use.
- [x] **Phase 11, Newest frame first**: an optional capture thread that keeps one frame and counts the frames it replaces.
- [x] **Phase 12, Replay benchmark**: record labeled clips, play them back at real speed, and compare VIDEO and LIVE_STREAM modes, CPU and GPU, and frame sizes.
- [x] **Phase 13, Light actions**: held poses, a hold time, a cooldown, and a dry-run backend.
- [ ] **Phase 14, Replay results**: record clips with a real hand and fill in the comparison tables.
- [ ] **Phase 15, Matter light**: send the light actions to a software Matter light on this computer.
- [ ] **Phase 16, Accuracy**: record labeled sessions with a real hand, tune the pinch limits, and measure how often each gesture is right.
- [ ] **Phase 17, Trained model**: compare a small trained model with the gesture rules on the same recordings.
- [ ] **Phase 18, Real board**: run the device code on a real ESP32 that works as a USB mouse.
- [x] **Phase 19, One engine**: the gesture rules take an input record instead of hand points. Their output did not change.
- [x] **Phase 20, EMG replay**: replay an EMG recording through an ONNX model, decode gesture events, and drive the mouse.
- [x] **Phase 21, EMG benchmark script**: time the model per block of samples and report p50, p95, p99, and the real-time factor.
- [x] **Phase 22, EMG model export**: export Meta's model to ONNX with its memory as inputs and outputs, and check it against PyTorch.
- [x] **Phase 23, EMG results**: measure speed, precision, and recall on Meta's test users and fill in the EMG table.
- [x] **Phase 24, ExecuTorch**: export the same model to ExecuTorch and time it on Linux.
- [ ] **Phase 25, Upstream fix**: fix what the ExecuTorch export showed, in ExecuTorch itself. The pull request is open. See [Upstream work](#upstream-work).

Checked phases are done. Unchecked phases are not done yet.

## Upstream work

The ExecuTorch export showed that the model's LSTM broke into many small XNNPACK pieces. ExecuTorch could not give `split_with_sizes_copy` to XNNPACK, and an LSTM uses that op once per time step.

| Project | Link | Status |
|---|---|---|
| ExecuTorch | Issue [#26025](https://github.com/pytorch/executorch/issues/26025), with a small test model | Open |
| ExecuTorch | Pull request [#26031](https://github.com/pytorch/executorch/pull/26031), Delegate split_with_sizes_copy to XNNPACK | PR open, in review |

The fix runs the split as XNNPACK slices. On the test model, the number of XNNPACK calls drops from 26 to 2. It does not make the model measurably faster.

## Performance benchmarking

Measured on one laptop (ThinkPad X1 Yoga, Intel i7-1260P, Windows 11, plugged in) at 640x480, in evening room light, with no hand in view. Each run is 2000 frames. The times cover everything the software does, from reading a frame to sending the mouse event. They do not include camera exposure or screen delay.

| Measure | Before profiling | After profiling |
|---|---|---|
| Frames per second | 9.8 | **16.4 to 19.5** |
| Median time per frame | 100.3 ms | **56.2 to 58.2 ms** |
| Camera start time, Media Foundation driver | 7.0 to 14.8 s | **3.0 to 4.0 s** |

| Other measures | Result |
|---|---|
| Automated tests | **280 passed**, no camera, mouse, or EMG data needed (3 C tests skip without a C compiler) |
| Line coverage | **93%** overall, and **99 to 100%** for the gesture logic and the EMG decoder |
| C protocol tests | **1,000,068 checks** passed, with tools that catch memory bugs and undefined behavior |
| C and C++ parsers compared | **202,004** test streams and **648,073** fuzzed inputs in two runs, **0** differences |
| MediaPipe GPU delegate on Windows | Not available. The Windows package reports "GPU processing is disabled in build flags", so the app uses the CPU |
| Official hand model files | Only one is published (float16, 7.8 MB) |
| Failed camera reads in the benchmark runs | **0** of 6000 frames |
| ESP32 firmware for Wokwi | Builds with **0** warnings and uses **6.8%** of RAM and **23.1%** of flash |
| Gesture app connected to the Wokwi board | Every gesture shows on the board (checked by hand) |

Profiling showed that one Windows camera driver (DirectShow) gave only 9.9 frames per second, while another (Media Foundation) gave 30. Switching drivers helped the most. Most of each frame is now spent in the hand model, so rewriting code in C++ or Rust would not help, and it was not done.

These results come from one laptop and do not claim to hold on every computer. Every measurement and its conditions are in [`research/handover/test_log.md`](research/handover/test_log.md).

### EMG input

Measured on 2026-12-02 on a different Windows 11 computer from the camera tests (Intel CPU, 24 logical cores, power state not recorded). The model is Meta's discrete-gesture model, exported to ONNX by `tools/emg/export_onnx.py`. The INT8 copy keeps the same layers with 8-bit weights.

**Speed.** `scripts/emg_benchmark.py`: 100 warm-up calls, then 2000 timed calls, with the model's memory carried from call to call. The real-time factor is the p95 compute time divided by the length of the block. Below 1.0, the model keeps up with the signal.

| Path | Block | p50 (ms) | p95 (ms) | Real-time factor (p95) | Size (MB) |
|---|---|---|---|---|---|
| ONNX Runtime FP32 | 20 samples (10 ms) | 3.25 | 8.87 | 0.89 | 25.9 |
| ONNX Runtime FP32 | 80 samples (40 ms) | 7.28 | 15.14 | 0.38 | 25.9 |
| ONNX Runtime INT8 | 20 samples (10 ms) | 0.79 | 3.99 | 0.40 | 6.5 |
| ONNX Runtime INT8 | 80 samples (40 ms) | 0.74 | 4.97 | 0.12 | 6.5 |
| PyTorch 2.4.1, for comparison | 20 samples (10 ms) | 5.39 | 7.33 | 0.73 | - |
| PyTorch 2.4.1, for comparison | 80 samples (40 ms) | 8.80 | 11.77 | 0.29 | - |

The p95 times vary from run to run on this computer, so read them as rough. Both models keep up with the signal. FP32 with 10 ms blocks is close to the limit at p95.

**Accuracy.** `tools/emg/score_events.py` replays all of Meta's discrete-gesture recordings for 3 test users (126 minutes, 3,156 prompted actions) through each model. It decodes events with the app's own decoder and matches them to the prompts with Meta's `cler.py` (an event counts if it comes 50 ms before to 250 ms after its prompt). Precision and recall cover the 7 gestures that are not releases. A release with no button held does nothing, so its precision is not counted.

| Model | Precision | Recall | CLER, users 0 / 1 / 2 | Delay from prompt, p50 / p95 |
|---|---|---|---|---|
| FP32 | 0.769 | 0.708 | 0.133 / 0.092 / 0.134 | 85 / 115 ms |
| INT8 | 0.766 | 0.712 | 0.130 / 0.096 / 0.132 | 85 / 115 ms |

Recall is best for the index press (0.84) and worst for the thumb click (0.33). Per-gesture numbers are in [`research/handover/test_log.md`](research/handover/test_log.md). These are 3 users, all from Meta's test split. They do not show how the model works for other people.

**Checks.** On the first 60 seconds of each recording:

| Check | Largest difference in the model output |
|---|---|
| Streaming in blocks of 10, 80, and 400 samples vs one pass, PyTorch | 1.3e-5 |
| ONNX FP32 vs PyTorch, both streaming | 1.2e-5 |
| ONNX INT8 vs PyTorch, both streaming | 0.43 to 1.02 (the events above show the effect) |

On the full recordings, the app's decoder gives exactly the same events as Meta's offline code, for both models and all 3 users.

**ExecuTorch.** The ExecuTorch package does not run on this Windows computer: its Windows build has no `flatc` program, and Windows Application Control blocks its runtime. So `tools/emg/export_executorch.py` ran in Ubuntu 26.04 under WSL2 on the same computer, with ExecuTorch 1.6.0 and PyTorch 2.15.0. It exports the model for blocks of 80 samples, lowered to the XNNPACK CPU backend. The ExecuTorch output matches PyTorch within 1.7e-5 on the first 60 seconds of each recording. All rows below were timed in the same Ubuntu, in the same way as above.

| Path, Ubuntu in WSL2 | p50 (ms) | p95 (ms) | Real-time factor (p95) | Size (MB) |
|---|---|---|---|---|
| ExecuTorch, XNNPACK | 3.97 | 5.72 | 0.14 | 26.0 |
| ONNX Runtime FP32 | 5.25 | 14.23 | 0.36 | 25.9 |
| ONNX Runtime INT8 | 4.73 | 13.85 | 0.35 | 6.5 |
| PyTorch 2.15, 4 threads | 5.04 | 8.85 | 0.22 | - |
| PyTorch 2.15, 1 thread | 11.87 | 16.81 | 0.42 | - |

ExecuTorch had the lowest and steadiest times here. In Ubuntu, INT8 was barely faster than FP32, unlike on Windows. PyTorch with its default 24 threads was much slower (p50 20.6 ms, p95 171 ms), so it is shown with 1 and 4 threads.

### Planned experiments

| Experiment | Purpose |
|---|---|
| Benchmark with a hand in view | Measure the time per frame while the model tracks a moving hand |
| Newest frame first, on and off | Check whether frames wait in a queue, and whether the capture thread lowers p95 |
| VIDEO and LIVE_STREAM on the replay clips | Compare p50, p95, p99, skipped frames, and accuracy for the two modes |
| Frame size sweep on the replay clips | See how frame size changes the time per frame and the accuracy |
| Gesture accuracy on labeled recordings | Measure how often each gesture is recognized correctly |
| Different light and distance | See how tracking changes with the room and your distance from the camera |
| Other laptops | Check whether the results hold on other hardware |

The scripts for these are ready (see [Testing](#testing)).

## Getting started

### Prerequisites

- Windows 10 or 11
- A webcam (a built-in one is fine)
- Python 3.12 and Git
- Optional: a C compiler for the C tests, and VS Code with Wokwi and PlatformIO for the simulator

### 1. Clone the repository

```powershell
git clone https://github.com/khoahonguyen0210/HandBridge.git
cd HandBridge
```

### 2. Install and download the model

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python scripts/fetch_model.py
```

The model file is downloaded once. It is not stored in the repository.

For the EMG input, also install the optional packages:

```powershell
python -m pip install -e ".[dev,emg]"
```

### 3. Try it without moving the mouse

```powershell
python -m handbridge --dry-run
```

Check that the preview shows 21 points on your hand, and that the gesture name changes when you point, pinch, and raise two fingers.

### 4. Run it

```powershell
python -m handbridge
```

| Option | Purpose |
|---|---|
| `--dry-run` | Show gestures but never move the mouse |
| `--camera 1` | Use another camera (`python scripts/list_cameras.py` lists them) |
| `--config my.toml` | Use your own settings file |
| `--log-level DEBUG` | Show more detail |
| `--max-frames 300` | Stop after 300 frames |
| `--serial PORT` | Send actions to a serial device instead of the mouse (see [`firmware/wokwi/README.md`](firmware/wokwi/README.md)) |
| `--input emg-replay` | Replay a wrist EMG recording instead of using the webcam |
| `--recording FILE` | The HDF5 recording to replay with `--input emg-replay` |

Light actions need no extra option. Set `devices.enabled = true` in a settings file and pass the file with `--config`.

## Two inputs

The EMG input replays a recording. It does not read a real wristband, so there is no Bluetooth, no timing jitter, and no new users. It is a test of the engine and the model, not a finished product.

What you need:

1. Recordings from Meta's public dataset for the discrete-gesture task. Download them with the scripts in Meta's `generic-neuromotor-interface` repository.
2. Meta's model exported to ONNX in the form described in [Data model](#data-model), saved as `models/emg/discrete_gestures.onnx`. Make it with the export tools below.

```powershell
python -m handbridge --input emg-replay --recording path\to\recording.hdf5
python -m handbridge --input emg-replay --recording path\to\recording.hdf5 --serial rfc2217://localhost:4000
python scripts/emg_benchmark.py --model models/emg/discrete_gestures.onnx
```

The EMG replay never moves the real mouse. It uses dry run, or the serial device when you pass `--serial`. The preview window shows the chance of each gesture and the latest events. The replay stops at the end of the recording.

### Export tools

The scripts in `tools/emg/` load Meta's checkpoint with Meta's own code, so they need a separate Python 3.12 environment with Meta's `generic-neuromotor-interface` package and its pinned versions (PyTorch 2.4.1, NumPy 1.26). The app itself does not need PyTorch.

```powershell
python tools/emg/stream_check.py --checkpoint path\to\model_checkpoint.ckpt --data path\to\recordings
python tools/emg/export_onnx.py --checkpoint path\to\model_checkpoint.ckpt --data path\to\recordings --int8
python tools/emg/score_events.py --model models/emg/discrete_gestures.onnx --data path\to\recordings
python tools/emg/benchmark_torch.py --checkpoint path\to\model_checkpoint.ckpt
```

| Script | What it does |
|---|---|
| `stream_check.py` | Checks that running the model block by block gives the same output as one pass |
| `export_onnx.py` | Writes the ONNX model, and an INT8 copy with `--int8`, and checks them against PyTorch |
| `score_events.py` | Scores the events against the prompts in every recording, and checks them against Meta's offline code |
| `benchmark_torch.py` | Times the model in PyTorch, for comparison with ONNX Runtime |
| `export_executorch.py` | Exports to ExecuTorch, checks the result against PyTorch, and times both (Linux or WSL only) |

Each script saves its result as JSON in `output/emg/`. The models go to `models/emg/`. Git ignores both folders.

Meta's code, data, and model weights use the CC BY-NC 4.0 license (no commercial use). None of them are in this repository. Never commit the recordings or the exported model.

## Testing

One command runs every automated check in the same order as CI and prints a summary:

```powershell
python scripts/check_all.py          # the checks CI runs
python scripts/check_all.py --all    # also the real camera and the Wokwi firmware build
```

| Step | Command it runs | Needs |
|---|---|---|
| Package, code style, and types | `pip check`, `ruff check .`, `ruff format --check .`, `mypy src` | Nothing |
| C and C++ tests | `python firmware/build.py --test --sanitize` | A C compiler (MSVC, Clang, or GCC) |
| Python tests | `pytest -q -m "not hardware and not data"` | Nothing |
| Camera tests (`--hardware`) | `pytest -q -m hardware` | The webcam and the model file |
| Firmware build (`--firmware`) | `pio run -d firmware/wokwi` | PlatformIO |

The Python tests use a fake camera, fake hands, a fake mouse, a fake serial device, a fake ONNX model, and tiny EMG files made during the test, so they run anywhere. Tests marked `data` need Meta's recordings and never run in CI. For every push, CI runs the same checks on Linux and Windows and builds the ESP32 firmware on Linux.

To measure speed and accuracy on your own machine:

```powershell
python scripts/benchmark.py --note "hand moving, desk lamp on"
python scripts/benchmark.py --resolution 1280x720 --note "same, larger frames"
python scripts/record_landmarks.py --note "daylight, 50 cm, right hand"
python scripts/evaluate_gestures.py --input "output/recordings/*.jsonl"
```

To build the replay set and compare settings on it:

```powershell
python scripts/record_clips.py left_click --count 5
python scripts/record_clips.py none --count 5
python scripts/replay_benchmark.py --mode video live_stream --resolution 640x480 320x240
```

`record_clips.py` takes one label: `none`, `point`, `left_click`, `right_click`, `drag`, or `scroll`. Each clip is 4 seconds long. A clip counts as correct when the app gives the labeled gesture and nothing stronger, and a click clip must give exactly one click. `replay_benchmark.py` runs the whole set twice by default and reports how much p95 changed between the runs.

## Configuration

Settings live in [`config/default.toml`](config/default.toml). Copy the file, change only what you need, and pass it with `--config`. If any value is wrong, all the problems are listed at once, before the camera opens.

| Setting | Purpose |
|---|---|
| `camera.index`, `camera.backend` | Which camera and driver to use |
| `gesture.pinch_on`, `gesture.pinch_off` | How close the fingers must be to start a pinch, and how far apart to end it |
| `gesture.drag_hold_ms` | How long a pinch must last to become a drag |
| `cursor.smoothing_alpha` | A smaller value gives a steadier but slower cursor |
| `cursor.margin` | The part of the camera frame that is left out, so you can reach the screen edges |
| `camera.latest_frame_only` | Read the camera in a thread and always use the newest frame |
| `tracker.running_mode` | `video` or `live_stream` |
| `tracker.delegate` | `cpu` or `gpu`. The Windows MediaPipe package supports only `cpu` |
| `devices.enabled`, `devices.hold_ms`, `devices.cooldown_ms` | Turn on light actions, and set the hold time and the shortest gap between two actions |
| `emg.model_path` | Where the exported EMG model is |
| `emg.threshold`, `emg.debounce_ms` | How sure the model must be before a gesture counts, and how soon after the last event a new one is dropped |
| `emg.left_press` and the other `emg.*` names | Which model gesture does which action. An empty name turns the action off |

## Repository layout

```text
src/handbridge/      Camera and EMG inputs, hand tracker, gesture rules, mouse control, preview, app
tests/               Automated tests with fake hardware
scripts/             Model download, camera list, camera and EMG benchmarks, clip and landmark recording, evaluation, checks
tools/emg/           EMG model export, streaming checks, scoring, and PyTorch timing (need Meta's code)
firmware/            C protocol code, C++ reference parser, fuzzer and seed inputs, tests, Wokwi ESP32 demo
config/              Default settings
research/            Notes on other projects, dependency licenses, exact versions, test log, handover report
.github/             CI and release workflows
```

## Privacy and security

- Camera frames are processed in memory. The app never saves, sends, or uploads them.
- Only `record_clips.py` saves video, and only while you run it. The clips show you and your room, so they stay in `output/clips`, which git ignores. Do not share them.
- The only network use is the one-time model download and installing packages.
- EMG recordings are read from your disk and never saved again, sent, or uploaded. They hold only muscle signals from Meta's public dataset.
- Recordings for evaluation hold only the coordinates of the hand points, never images. They stay in the `output/` folder, which git ignores.
- Gestures can only move, click, drag, and scroll, plus the four light actions when you turn them on. They cannot type, run commands, open files, or start programs. Light actions can never reach locks, doors, alarms, heaters, or any other device.
- The app uses no accounts, keys, or cloud services. The optional Wokwi demo needs a free Wokwi account, and the app sends it only mouse action messages over localhost.

## Limits

- Tested on one Windows laptop with one monitor. Other systems and setups with several monitors are untested.
- The keys work only while the preview window is in focus. The screen corner and Ctrl+C work at any time.
- Gestures need one hand and fine finger control, so they do not suit everyone. Keep the keyboard and trackpad as a fallback.
- Tracking quality can change with light, distance, and skin tone. No general accuracy is claimed.
- Light actions only print what they would do. No Matter light or real lamp has been connected yet.
- The EMG input replays recordings. It has not been tested with a real wristband or on users outside Meta's dataset. Its accuracy was measured on 3 users only.
- Replay results need clips of a real hand. The replay tools were checked only on blank test clips, which say nothing about speed or accuracy.

## Engineering goals

- **Smooth in real time**: read, track, and act on every frame fast enough to feel instant.
- **Safe by default**: never click by accident and never leave a button held down.
- **Honest numbers**: every number comes from a logged run with its conditions written down.
- **Safe with bad input**: the device must handle damaged or random bytes without crashing.
- **Testable without hardware**: fake cameras, hands, mice, and serial devices let every test run in CI.
- **Ready for a small chip**: the C code uses fixed-size buffers and makes no hardware calls, so it could run on a microcontroller.

## Future improvements

- Support more than one monitor.
- Test on macOS and Linux.
- Add pause and quit keys that work without focusing the preview window.
- Add a short calibration step for each user's hand.
- Add a Docker environment so training and evaluation can be repeated on any machine.

## Author

This is a personal project, built from start to finish by one person. Issues and suggestions are welcome.

| Name | Role | Github |
|---|---|---|
| Khoa Ho Nguyen | Author and maintainer | [@khoahonguyen0210](https://github.com/khoahonguyen0210) |

## License

MIT. See [`LICENSE`](LICENSE). No code from other projects is copied into this repository. Meta's EMG code, data, and model weights are CC BY-NC 4.0 and are not part of this repository. The licenses of all dependencies are listed in [`research/repo-audit/license_and_dependency_audit.md`](research/repo-audit/license_and_dependency_audit.md).
