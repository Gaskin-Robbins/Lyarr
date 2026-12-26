# Third-party notices and attribution

The [MIT License](LICENSE) covers Lyarr's own source code, documentation, the harp mark and the bundled sample story (`examples/sample.epub`). It does not relicense anything listed below. This file is a good-faith summary, not legal advice.

## What the copyleft dependencies mean for you

Lyarr imports [EbookLib](https://github.com/aerkalov/ebooklib) (AGPL-3.0-or-later) and [piper-tts](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0-or-later, which bundles [espeak-ng](https://github.com/espeak-ng/espeak-ng), also GPL-3.0-or-later). It also installs [mutagen](https://github.com/quodlibet/mutagen) (GPL-2.0-or-later) and [edge-tts](https://github.com/rany2/edge-tts) (LGPL-3.0-only, with MIT parts).

- Lyarr's source files remain available under MIT.
- A combined work that includes these packages, such as a container image or a bundled installer, has to be distributed under terms compatible with the GPL and AGPL. Keep the license texts and provide the corresponding source.
- AGPL section 13 also requires a modified version that people use over a network to offer them its source.

This repository publishes source only. `docker compose build` assembles the image on your own machine.

## Programs used at run time

| Program | License | How it is used |
| --- | --- | --- |
| [FFmpeg](https://ffmpeg.org/legal.html) | LGPL-2.1-or-later, or GPL when built with GPL components (Debian's package is) | Run as a separate program. You install it, or the Docker build installs Debian's package |
| [eSpeak NG](https://github.com/espeak-ng/espeak-ng) | GPL-3.0-or-later | Kokoro's phonemizer uses the library bundled with espeakng-loader or Debian's libespeak-ng1 as a fallback |
| [NVIDIA CUDA and cuDNN](https://developer.nvidia.com/cuda-zone) | [CUDA EULA](https://docs.nvidia.com/cuda/eula/index.html) and [cuDNN SLA](https://docs.nvidia.com/deeplearning/cudnn/sla/index.html) | Optional GPU image only; installed as NVIDIA Python wheels via onnxruntime-gpu |
| [Python](https://docs.python.org/3/license.html) and the `python:3.12-slim` Debian image | PSF-2.0 and per-package Debian licenses (in `/usr/share/doc/*/copyright`) | Docker base image |
| [uv](https://github.com/astral-sh/uv) | MIT OR Apache-2.0 | Build tool only |
| [Ollama](https://github.com/ollama/ollama) and the model you pull | MIT for Ollama; each model has its own license | Optional, not bundled |

## Python packages

Runtime packages locked in [`uv.lock`](uv.lock), with the license each one declares. Each installed package carries its own copyright notice and license text in its `*.dist-info` folder or project page. Development tools (pytest, ruff and their dependencies) are not part of an install.

| Package | License |
| --- | --- |
| [aiohappyeyeballs](https://pypi.org/project/aiohappyeyeballs/) | PSF-2.0 |
| [aiohttp](https://pypi.org/project/aiohttp/) | Apache-2.0 AND MIT |
| [aiosignal](https://pypi.org/project/aiosignal/) | Apache-2.0 |
| [annotated-doc](https://pypi.org/project/annotated-doc/) | MIT |
| [annotated-types](https://pypi.org/project/annotated-types/) | MIT |
| [anyio](https://pypi.org/project/anyio/) | MIT |
| [attrs](https://pypi.org/project/attrs/) | MIT |
| [beautifulsoup4](https://pypi.org/project/beautifulsoup4/) | MIT |
| [certifi](https://pypi.org/project/certifi/) | MPL-2.0 |
| [charset-normalizer](https://pypi.org/project/charset-normalizer/) | MIT |
| [click](https://pypi.org/project/click/) | BSD-3-Clause |
| [cloudpickle](https://pypi.org/project/cloudpickle/) | BSD-3-Clause |
| [dlinfo](https://pypi.org/project/dlinfo/) | MIT |
| [docker](https://pypi.org/project/docker/) | Apache-2.0 |
| [ebooklib](https://pypi.org/project/ebooklib/) | AGPL-3.0-or-later |
| [edge-tts](https://pypi.org/project/edge-tts/) | LGPL-3.0-only AND MIT |
| [epub-to-audiobook](https://pypi.org/project/epub-to-audiobook/) | MIT |
| [espeakng-loader](https://pypi.org/project/espeakng-loader/) | MIT for the loader; bundled eSpeak NG is GPL-3.0-or-later |
| [fastapi](https://pypi.org/project/fastapi/) | MIT |
| [flatbuffers](https://pypi.org/project/flatbuffers/) | Apache-2.0 |
| [frozenlist](https://pypi.org/project/frozenlist/) | Apache-2.0 |
| [h11](https://pypi.org/project/h11/) | MIT |
| [httpcore](https://pypi.org/project/httpcore/) | BSD-3-Clause |
| [httpcore2](https://pypi.org/project/httpcore2/) | BSD-3-Clause |
| [httpx](https://pypi.org/project/httpx/) | BSD-3-Clause |
| [httpx2](https://pypi.org/project/httpx2/) | BSD-3-Clause |
| [httpx2-jsfetch](https://pypi.org/project/httpx2-jsfetch/) | BSD-3-Clause (WebAssembly only) |
| [idna](https://pypi.org/project/idna/) | BSD-3-Clause |
| [jiter](https://pypi.org/project/jiter/) | MIT |
| [joblib](https://pypi.org/project/joblib/) | BSD-3-Clause |
| [kokoro-onnx](https://pypi.org/project/kokoro-onnx/) | MIT |
| [lxml](https://pypi.org/project/lxml/) | BSD-3-Clause |
| [multidict](https://pypi.org/project/multidict/) | Apache-2.0 |
| [mutagen](https://pypi.org/project/mutagen/) | GPL-2.0-or-later |
| [numpy](https://pypi.org/project/numpy/) | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| [onnxruntime](https://pypi.org/project/onnxruntime/) | MIT |
| [openai](https://pypi.org/project/openai/) | Apache-2.0 |
| [opentelemetry-api](https://pypi.org/project/opentelemetry-api/) | Apache-2.0 |
| [packaging](https://pypi.org/project/packaging/) | Apache-2.0 OR BSD-2-Clause |
| [pathvalidate](https://pypi.org/project/pathvalidate/) | MIT |
| [phonemizer](https://pypi.org/project/phonemizer/) | GPL-3.0-or-later |
| [piper-tts](https://pypi.org/project/piper-tts/) | GPL-3.0-or-later |
| [propcache](https://pypi.org/project/propcache/) | Apache-2.0 |
| [protobuf](https://pypi.org/project/protobuf/) | BSD-3-Clause |
| [pydantic](https://pypi.org/project/pydantic/) | MIT |
| [pydantic-core](https://pypi.org/project/pydantic-core/) | MIT |
| [python-multipart](https://pypi.org/project/python-multipart/) | Apache-2.0 |
| [pywin32](https://pypi.org/project/pywin32/) | PSF-2.0 (Windows only) |
| [requests](https://pypi.org/project/requests/) | Apache-2.0 |
| [sentencex](https://pypi.org/project/sentencex/) | MIT |
| [sniffio](https://pypi.org/project/sniffio/) | MIT OR Apache-2.0 |
| [soupsieve](https://pypi.org/project/soupsieve/) | MIT |
| [starlette](https://pypi.org/project/starlette/) | BSD-3-Clause |
| [tabulate](https://pypi.org/project/tabulate/) | MIT |
| [truststore](https://pypi.org/project/truststore/) | MIT |
| [typing-extensions](https://pypi.org/project/typing-extensions/) | PSF-2.0 |
| [typing-inspection](https://pypi.org/project/typing-inspection/) | MIT |
| [urllib3](https://pypi.org/project/urllib3/) | MIT |
| [uvicorn](https://pypi.org/project/uvicorn/) | BSD-3-Clause |
| [wyoming](https://pypi.org/project/wyoming/) | MIT |
| [yarl](https://pypi.org/project/yarl/) | Apache-2.0 |

The optional GPU image uses [onnxruntime-gpu](https://pypi.org/project/onnxruntime-gpu/) (MIT) in place of the locked CPU runtime.

### epub_to_audiobook

Lyarr builds on [p0n1/epub_to_audiobook](https://github.com/p0n1/epub_to_audiobook) for EPUB parsing, Piper voices and M4B packaging.

```
MIT License

Copyright (c) 2023 p0n1

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Kokoro voice models

Lyarr downloads `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the [kokoro-onnx v1.0 model release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0); neither is bundled. These are exports of [hexgrad/Kokoro-82M v1.0](https://huggingface.co/hexgrad/Kokoro-82M), whose model weights and voice embeddings are distributed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0). The upstream [model card](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/README.md) and [voice catalog](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) document training-data licenses and attributions. Preserve applicable notices and the model license if you redistribute the files.

## Piper voice models

No voice model is included. Lyarr downloads the ones you use from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices). The repository is tagged MIT, but each voice's `MODEL_CARD` states the terms of the recordings it was trained on, and some voices are fine-tuned from other voices. Read the card before you publish, share or sell audio.

This is what the cards of the recommended English voices said when this file was written:

| Voice | Dataset terms on the model card |
| --- | --- |
| `en_US-lessac-medium` (default narrator for US English books) | [Blizzard 2013 research license](https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/license.html) |
| `en_US-ryan-medium`, `en_US-hfc_female-medium`, `en_US-hfc_male-medium` | CC BY-NC-SA 4.0 (non-commercial) |
| `en_GB-alan-medium` | All rights reserved, not licensed for commercial use |
| `en_US-amy-medium`, `en_US-kusal-medium`, `en_GB-jenny_dioco-medium` | "See URL": check the linked dataset |
| `en_US-danny-low` | No model card found for this quality: check before use |
| `en_GB-cori-medium`, `en_GB-alba-medium` | CC BY 4.0 (attribution required) |
| `en_GB-southern_english_female-low`, `en_GB-northern_english_male-medium` | CC BY-SA 4.0 (attribution, share alike) |
| `en_US-joe-medium`, `en_US-kathleen-low` | CC0 |
| `en_US-kristin-medium`, `en_US-ljspeech-medium`, `en_US-john-medium`, `en_US-norman-medium`, `en_US-bryce-medium` | Public domain |

## Public-domain test books

Lyarr is tested against two [Standard Ebooks](https://standardebooks.org/) editions. They are not included in this repository; download them from the links below.

| | [The Three Musketeers](https://standardebooks.org/ebooks/alexandre-dumas/the-three-musketeers/william-robson) | [Pride and Prejudice](https://standardebooks.org/ebooks/jane-austen/pride-and-prejudice) |
| --- | --- | --- |
| Author | Alexandre Dumas | Jane Austen |
| Translator / editor | William Robson (translator) | R. W. Chapman (editor) |
| Ebook producers | Michael Atkinson, for Standard Ebooks | Alex Cabal and Alina Pyzowski, for Standard Ebooks |
| Transcription | John P. Roberts III, Roger Labbe, Scott David Gray, Sue Asscher, Anita Martin, David Muller and David Widger, for [Project Gutenberg](https://www.gutenberg.org/ebooks/1257) | Greg Weeks, Jon Hurst, Mary Meehan and Distributed Proofreaders, for [Project Gutenberg](https://www.gutenberg.org/ebooks/42671) |
| Page scans | Internet Archive | HathiTrust Digital Library |
| Cover art | *The Night Watch*, Rembrandt van Rijn, 1642 | *A Wet Sunday Morning*, Edmund Blair Leighton, 1896 |

Both editions state that the source text and artwork are believed to be in the **United States** public domain, and may still be copyrighted elsewhere. Outside the United States, check your local law first. Standard Ebooks and its contributors dedicate their own work on these editions to the public domain under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), so attribution is not legally required; the credits above are given as a courtesy. Standard Ebooks does not endorse Lyarr.

An audiobook compiled from these books reuses their text, cover and description. The voice model's terms still apply to the audio.
