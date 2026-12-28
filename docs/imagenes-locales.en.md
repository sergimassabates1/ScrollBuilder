# Images on your computer

[← README](../README.md) · [Español](imagenes-locales.md)

Scroll Builder can create concept images with a server of yours, on this computer or another on your
network. It costs no money and neither the text nor the images leave your network. In exchange, you need a GPU so
it is not very slow, and each image can take minutes.

Any server with the OpenAI images API will do (`POST /v1/images/generations`, and
`/v1/images/edits` to use references). The recommended one is **`sd-server`**, from
[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) (MIT).

> **What is tested and what is not.** Scroll Builder has been tested against a fake server that follows the `sd-server`
> API (read from its code, commit `96eeca1`, 2026-12-22). **It has not been tested with a
> real `sd-server` or with these models**: the commands come from the project's documentation.

## 1. Install `sd-server`

Download the binary from its [releases](https://github.com/leejet/stable-diffusion.cpp/releases) page
or build it ([guide](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/build.md)):

```sh
git clone --recursive https://github.com/leejet/stable-diffusion.cpp
cd stable-diffusion.cpp
mkdir build && cd build
cmake .. -DSD_VULKAN=ON     # NVIDIA also: -DSD_CUDA=ON · Apple: -DSD_METAL=ON
cmake --build . --config Release
```

## 2. Choose an open model

Both are Apache-2.0 licensed.

| Model | What for | VRAM stated on its card | Reference images |
|---|---|---|---|
| [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) | Create from text | 16 GB | No |
| [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | Create and edit | about 13 GB | Yes |

With compressed versions (GGUF) and `--offload-to-cpu` they need less; the stable-diffusion.cpp guide
says Z-Image works with 4 GB (not checked here).

Each model is three pieces. Save them in `models/` (next to `build/`):

| Piece | Z-Image Turbo | FLUX.2 klein 4B |
|---|---|---|
| Model | [`z_image_turbo-Q8_0.gguf`](https://huggingface.co/leejet/Z-Image-Turbo-GGUF/tree/main) (6.6 GB) | [`flux-2-klein-4b-Q8_0.gguf`](https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF/tree/main) (4.3 GB) |
| Text encoder | [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/main) | [Qwen3 4B](https://huggingface.co/unsloth/Qwen3-4B-GGUF/tree/main) |
| VAE | [the FLUX.1 schnell one](https://huggingface.co/black-forest-labs/FLUX.1-schnell/tree/main) (Apache-2.0; asks you to accept on Hugging Face) | [FLUX.2 small decoder](https://huggingface.co/black-forest-labs/FLUX.2-small-decoder/tree/main) (Apache-2.0) |

The stable-diffusion.cpp guide also links the FLUX.2 dev VAE, which has a different license; the
*small decoder* in the table is the alternative the same guide allows.

## 3. Start the server

From `build/`, adjusting the names to the files you downloaded.

Z-Image Turbo:

```sh
./bin/sd-server \
  --diffusion-model ../models/z_image_turbo-Q8_0.gguf \
  --llm ../models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf \
  --vae ../models/ae.safetensors \
  --cfg-scale 1.0 --steps 8 --offload-to-cpu
```

FLUX.2 klein 4B:

```sh
./bin/sd-server \
  --diffusion-model ../models/flux-2-klein-4b-Q8_0.gguf \
  --llm ../models/Qwen3-4B-Q4_K_M.gguf \
  --vae ../models/full_encoder_small_decoder.safetensors \
  --cfg-scale 1.0 --steps 4 --sampling-method euler --offload-to-cpu
```

It listens on `http://127.0.0.1:1234`. Leave it open as long as you want to create images.

## 4. Connect it in Scroll Builder

1. **Integrations → On this computer**.
2. Leave the address `http://127.0.0.1:1234` and press **Save and connect**: it tests itself.
3. Check **Use for images** if it is not checked.

- **Key and model are optional.** Set a key only if you started the server with `--api-key`.
  If you change the address, the key is deleted: paste it again.
  `sd-server` uses whatever model it has loaded, whatever you put under “Model”.
- **On another computer on your network:** start it there with `--listen-ip <its IP>` and set `http://<its IP>:1234`.
  Anyone on that network will be able to use it: add `--api-key`. Use the IP: `sd-server` rejects names.
- Scroll Builder only accepts addresses on this computer or on a private network (including Tailscale).
- It waits up to 15 minutes per image.

## If something fails

These are the messages Scroll Builder shows:

| Message | What to do |
|---|---|
| No image server is listening at `…` | Start `sd-server` or fix the address in Integrations |
| The image server has no model loaded | Start it with `--diffusion-model` or choose the model on its web page |
| The image server answered `<code>: …` | Whatever the server says. If you ask for reference images and it does not have `/v1/images/edits`, this message appears |
| The image server at `…` didn't answer within 15 min | Check its window: it may still be generating, or the model may not fit on your GPU. Use a more compressed one |
