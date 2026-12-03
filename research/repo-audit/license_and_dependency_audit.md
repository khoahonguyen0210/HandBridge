# License and Dependency Audit

## Project dependencies

Resolved on 2026-10-09 with Python 3.12.10 on Windows 11. `pip check` reported "No broken requirements found." The exact version of every installed package is in `requirements.lock.txt`, next to this file. The licenses come from the installed package metadata.

| Package | Version | License | What it is used for |
|---|---|---|---|
| mediapipe | 1.1.0 | Apache-2.0 | Runs the hand model |
| opencv-contrib-python | 5.0.0.93 | Apache-2.0 | Camera, drawing, and the preview window |
| numpy | 2.5.3 | BSD-3-Clause and others (0BSD, MIT, Zlib, CC0-1.0) | Math on the hand points |
| pyautogui | 0.9.54 | BSD | Mouse control |
| pytest | 9.1.1 | MIT | Tests (development only) |
| pytest-cov | 7.1.0 | MIT | Test coverage (development only) |
| ruff | 0.17.0 | MIT | Code style checks (development only) |
| mypy | 2.4.0 | MIT | Type checks (development only) |
| build | 1.6.1 | MIT | Builds the release packages (development only) |
| pyproject_hooks | 1.3.3 | MIT | Needed by `build` |
| pyserial | 3.5 | BSD-3-Clause | Serial ports and `rfc2217://` addresses for `--serial` (optional extra `serial`, and development) |
| onnxruntime | 1.32.0 | MIT | Runs the EMG model (optional extra `emg`, added on 2026-12-01) |
| h5py | 3.16.0 | BSD-3-Clause | Reads EMG recordings (optional extra `emg`, added on 2026-12-01) |

Notes:

- mediapipe 1.1.0 requires `opencv-contrib-python`, `matplotlib`, `sounddevice`, `absl-py`, `flatbuffers`, and `certifi`. The project does not import the last four itself.
- mediapipe 1.1.0 exposes only `Image`, `ImageFormat`, and `tasks` at the top level. The older `mediapipe.solutions` API is not there, which fits the decision to use the Tasks API.
- numpy 2.5.3 needs Python 3.12 or newer, so the project requires Python 3.12 or 3.13.

## Wokwi demo tools and libraries

Added on 2026-10-10. None of these are copied into the repository. PlatformIO downloads them when the firmware is built, and the firmware file is not committed.

| Item | Version | License | What it is used for |
|---|---|---|---|
| PlatformIO Core | 6.2.0 | Apache-2.0 | Builds the firmware (installed in its own environment, not a project dependency) |
| Espressif 32 platform | 6.9.0 | Apache-2.0 | Board support for PlatformIO |
| Arduino-ESP32 | 2.0.17 | LGPL-2.1-or-later | The Arduino core for the ESP32 |
| Adafruit SSD1306 | 2.5.17 | BSD | OLED screen driver |
| Adafruit GFX Library | 1.12.6 | BSD | Draws text and shapes on the OLED |
| Adafruit BusIO | 1.17.4 | MIT | Needed by the Adafruit libraries |
| Wokwi for VS Code | The owner's install | Free license for open-source projects. Commercial use needs a paid plan | Runs the simulated ESP32 |

Notes:

- Arduino-ESP32 is LGPL. The firmware is built only for the simulator and is not shipped, so no binary is distributed.
- The Wokwi license needs a free Wokwi account and lasts 30 days. The app sends the simulator only mouse action messages, over localhost.

## Meta EMG model and data

Added on 2026-12-01. The EMG input uses Meta's sEMG discrete-gesture model and recordings from Meta's `generic-neuromotor-interface` repository. Their code, data, and model weights use the CC BY-NC 4.0 license, which forbids commercial use.

| Item | Decision |
|---|---|
| Meta's code | Not copied into this repository. The scripts in `tools/emg/` import it from a separate install and are not part of the app |
| Recordings and model weights | Downloaded by the user, never committed (`*.hdf5`, `*.h5`, `*.ckpt`, `*.pt`, `*.pth` are ignored) |
| Exported ONNX model | Made from the weights, so it carries the same license. Never committed (`models/` and `*.onnx` are ignored) |
| Tool packages | PyTorch (BSD-3-Clause), ONNX (Apache-2.0), and ExecuTorch (BSD-3-Clause) are used only by `tools/emg/`, in a separate environment. They are not app dependencies |

## Hand landmark model

| Item | Value |
|---|---|
| Source | `https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task` |
| Downloaded by | `python scripts/fetch_model.py` on 2026-10-09 |
| Size | 7,819,105 bytes |
| SHA-256 | `fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1` |
| Redistribution terms | Not stated in the guides that were read. Unverified |
| Decision | Downloaded at setup time and never committed (`models/` and `*.task` are ignored) |

## Reference repositories

These were cloned with `git clone --depth 1` into `research/reference_repos/` (ignored by Git) on 2026-10-09. Nothing from them is copied into this project.

### google-ai-edge/mediapipe-samples (`9cabe32b`)

1. **License:** Apache-2.0, from the root `LICENSE`. It starts with "Copyright 2022 The TensorFlow Authors. All rights reserved." followed by the standard Apache 2.0 text.
2. **NOTICE file:** none at the root, and no license or notice file inside `examples/hand_landmarker/`.
3. **Other files:** the notebook downloads the model and a sample image (`woman_hands.jpg`) when it runs. Neither is stored in the repository.
4. **What copying code would require:** a copy of the license, the original notices kept, and changes marked.
5. **Dependencies:** the notebook runs `pip install -q mediapipe`.
6. **Network use:** the notebook cells call `pip install` and `wget` twice (the model and the sample image).
7. **Compatibility:** the API names used in the notebook exist in mediapipe 1.1.0. The notebook itself was not run.
8. **Tests:** none for the Python example. The Android examples elsewhere in the repository have unit tests, which do not apply here.

### kinivi/hand-gesture-recognition-mediapipe (`0e737bb8`)

1. **License:** Apache-2.0, from `LICENSE`. It is the standard text, with no project-specific copyright line.
2. **Other files:** 8 model and data files under `model/` (`.tflite`, `.hdf5`, `.csv`). Nobody says where the data came from. Not copied.
3. **What copying code would require:** the same as for Apache-2.0 above, and credit to Kazuhito Takahashi and Nikita Kiselov, as the README does.
4. **Dependencies (from the README):** mediapipe 0.8.1, OpenCV 3.4.2 or later, TensorFlow 2.3.0 or later.
5. **Network use:** none found in `app.py`.
6. **Compatibility:** it does not work with this setup. On Python 3.12, `pip install --dry-run "mediapipe==0.8.1" "opencv-python>=3.4.2" "tensorflow>=2.3.0"` failed with "No matching distribution found for mediapipe==0.8.1". The oldest version offered is 0.10.13. An older Python was not available, and the attempt had a time limit, so it was not tried further.
7. **Tests:** none (`git ls-files | grep -i test` printed nothing).

### Rounak7721/Virtual-Mouse (`495b2933`)

1. **License:** MIT, from `LICENSE`, "Copyright (c) 2026 Rounak Sonavane".
2. **Other files:** three images under `assets/`. Not copied.
3. **What copying code would require:** keeping the copyright and permission notice.
4. **Dependencies (from `requirements.txt`):** opencv-python 4.13.0.92, mediapipe 0.10.14, numpy 2.4.4, pyautogui 0.9.54, pynput 1.8.2 (the header says Python 3.12.3).
5. **Network use:** none. It runs `xrandr` through `subprocess` (Linux only).
6. **Compatibility:** see the install attempt in `repository_comparison.md`.
7. **Tests:** none (`git ls-files | grep -i test` printed nothing).

### Open questions

- The redistribution terms of `hand_landmarker.task` are still unverified, and the model card was not reviewed. The model stays out of the repository.
