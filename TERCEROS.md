# Código y materiales de terceros

El código de Scroll Builder es MIT ([LICENSE](LICENSE)). Esto no lo cubre:

## Viaja dentro del paquete

| Qué | Licencia | Aviso |
|---|---|---|
| xterm.js y su complemento `addon-fit` (pestaña Terminal) | MIT | [LICENSE-xterm](src/bandeja/web_terminal/LICENSE-xterm) |
| Fuentes Inter y JetBrains Mono (web) | SIL OFL 1.1 | [LICENCIAS.md](src/bandeja/web/fonts/LICENCIAS.md) |
| Las mismas, incrustadas en el plugin «Lanza tu Marca» | SIL OFL 1.1 | [LICENSE](src/bandeja/plugins_incluidos/lanza-tu-marca/LICENSE) |
| Logos `openrouter.svg`, `x.svg`, `deepseek.svg`, `minimax.svg`, `kimi.svg`, `xiaomi.svg`, `zai.svg`, `tencent.svg`, `meta.svg`, `mistral.svg` y `ollama.svg`, de Simple Icons | CC0 1.0 el dibujo; la marca es de su dueño | [FUENTES.md](src/bandeja/integraciones_web/logos/FUENTES.md) |
| Datos de calidad de modelos de imagen y de código (`pareto_datos.json`), de [Arena](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Datos adaptados: subconjunto de modelos, con nombres acortados y precios añadidos. La atribución va al pie de cada gráfico |
| Datos de acierto de modelos de voz (WER en español), del [Open ASR Leaderboard](https://huggingface.co/spaces/hf-audio/open_asr_leaderboard) de Hugging Face | Sin licencia declarada para los resultados | Se citan con enlace, al pie del gráfico |

Los precios del mismo fichero salen de la página de cada proveedor (`fuente_precio` en cada modelo);
el de GPT Image 2.5 viene de un tercero y se marca como aproximado.

## Dependencias (las instala `uv` desde PyPI, no van en el paquete)

De serie, todas con licencia permisiva:

| Paquete | Licencia |
|---|---|
| pydantic, pydantic-core, typing-inspection, annotated-types, anyio, h11 | MIT |
| cffi | MIT-0 |
| starlette, uvicorn, click, idna, pycparser, segno | BSD |
| websockets | BSD-3-Clause |
| cryptography | Apache-2.0 o BSD |
| tzdata | Apache-2.0 |
| typing-extensions | PSF-2.0 |

Los extras `voz` y `reunion` añaden, según lo publicado en PyPI:

| Paquete | Licencia |
|---|---|
| faster-whisper, ctranslate2, onnxruntime, filelock, pyyaml, truststore | MIT |
| huggingface-hub, hf-xet, tokenizers, flatbuffers | Apache-2.0 |
| av (PyAV), fsspec, protobuf, colorama, httpx2, httpcore2 | BSD |
| numpy | BSD-3-Clause, 0BSD, MIT, Zlib y CC0-1.0 |
| packaging | Apache-2.0 o BSD |
| tqdm | MPL-2.0 y MIT |
| sherpa-onnx y sherpa-onnx-core (`voz` y `reunion`) | Apache-2.0 |

**Ojo con `av`:** sus paquetes binarios incluyen FFmpeg compilado con
[x264 y x265](https://github.com/PyAV-Org/pyav-ffmpeg), que son **GPL**. Scroll Builder no los
redistribuye (los baja `uv` a tu equipo si instalas `voz` o `reunion`), pero si vas a repartir una
imagen o un instalador que los incluya, te aplica esa licencia.

## Modelos (se descargan al usarlos)

| Modelo | Para qué | Licencia publicada |
|---|---|---|
| [Parakeet Ultra](https://huggingface.co/moondream/parakeet-ultra), de Moondream, a partir de Parakeet TDT 0.6B v3 de NVIDIA; convertido a ONNX int8 por [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) | dictado | CC-BY-4.0 |
| [TinyASR](https://huggingface.co/TelegramMessenger/TinyASR), de Telegram (biblioteca en [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr), que compila quien la usa) | dictado ligero (apagado de serie) | Apache-2.0 |
| [Silero VAD](https://github.com/snakers4/silero-vad), el que trae TinyASR | dictado ligero | MIT |
| [faster-whisper de Systran](https://huggingface.co/Systran/faster-whisper-large-v3) (conversión de Whisper) | dictado | MIT |
| [pyannote segmentation 3.0](https://huggingface.co/pyannote/segmentation-3.0), empaquetado por sherpa-onnx | `reunion` | MIT |
| [3D-Speaker](https://github.com/modelscope/3D-Speaker) ERes2Net, empaquetado por sherpa-onnx | `reunion` | Apache-2.0 |
