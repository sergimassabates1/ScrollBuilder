# Imágenes en tu equipo

[← README](../README.es.md) · [English](imagenes-locales.en.md)

Scroll Builder puede crear las imágenes concepto con un servidor tuyo, en este equipo o en otro de tu
red. No cuesta dinero y ni el texto ni las imágenes salen de tu red. A cambio, hace falta GPU para
que no sea muy lento y cada imagen puede tardar minutos.

Vale cualquier servidor con la API de imágenes de OpenAI (`POST /v1/images/generations`, y
`/v1/images/edits` para usar referencias). El recomendado es **`sd-server`**, de
[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) (MIT).

> **Qué está probado y qué no.** Scroll Builder se ha probado contra un servidor falso que sigue la API
> de `sd-server` (leída en su código, commit `96eeca1`, 2026-12-22). **No se ha probado con un
> `sd-server` real ni con estos modelos**: los comandos salen de la documentación del proyecto.

## 1. Instalar `sd-server`

Descarga el binario de su página de [versiones](https://github.com/leejet/stable-diffusion.cpp/releases)
o compílalo ([guía](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/build.md)):

```sh
git clone --recursive https://github.com/leejet/stable-diffusion.cpp
cd stable-diffusion.cpp
mkdir build && cd build
cmake .. -DSD_VULKAN=ON     # NVIDIA también: -DSD_CUDA=ON · Apple: -DSD_METAL=ON
cmake --build . --config Release
```

## 2. Elegir un modelo abierto

Los dos tienen licencia Apache-2.0.

| Modelo | Para qué | VRAM que dice su ficha | Imágenes de referencia |
|---|---|---|---|
| [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) | Crear desde texto | 16 GB | No |
| [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | Crear y editar | unos 13 GB | Sí |

Con versiones comprimidas (GGUF) y `--offload-to-cpu` piden menos; la guía de stable-diffusion.cpp
dice que Z-Image funciona con 4 GB (no comprobado aquí).

Cada modelo son tres piezas. Guárdalas en `models/` (junto a `build/`):

| Pieza | Z-Image Turbo | FLUX.2 klein 4B |
|---|---|---|
| Modelo | [`z_image_turbo-Q8_0.gguf`](https://huggingface.co/leejet/Z-Image-Turbo-GGUF/tree/main) (6,6 GB) | [`flux-2-klein-4b-Q8_0.gguf`](https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF/tree/main) (4,3 GB) |
| Codificador de texto | [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/main) | [Qwen3 4B](https://huggingface.co/unsloth/Qwen3-4B-GGUF/tree/main) |
| VAE | [el de FLUX.1 schnell](https://huggingface.co/black-forest-labs/FLUX.1-schnell/tree/main) (Apache-2.0; pide aceptar en Hugging Face) | [FLUX.2 small decoder](https://huggingface.co/black-forest-labs/FLUX.2-small-decoder/tree/main) (Apache-2.0) |

La guía de stable-diffusion.cpp enlaza también el VAE de FLUX.2 dev, que tiene otra licencia; el
*small decoder* de la tabla es la alternativa que la misma guía admite.

## 3. Arrancar el servidor

Desde `build/`, ajustando los nombres de los ficheros que hayas bajado.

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

Escucha en `http://127.0.0.1:1234`. Déjalo abierto mientras quieras crear imágenes.

## 4. Conectarlo en Scroll Builder

1. **Integraciones → En este equipo**.
2. Deja la dirección `http://127.0.0.1:1234` y pulsa **Guardar y conectar**: se prueba sola.
3. Marca **Usar para imágenes** si no lo está.

- **Clave y modelo son opcionales.** Pon clave solo si arrancaste el servidor con `--api-key`.
  Si cambias la dirección, la clave se borra: vuelve a pegarla.
  `sd-server` usa el modelo que tenga cargado, pongas lo que pongas en «Modelo».
- **En otro equipo de tu red:** arráncalo allí con `--listen-ip <su IP>` y pon `http://<su IP>:1234`.
  Cualquiera de esa red podrá usarlo: añade `--api-key`. Usa la IP: `sd-server` rechaza los nombres.
- Scroll Builder solo admite direcciones de este equipo o de una red privada (incluida Tailscale).
- Espera hasta 15 minutos por imagen.

## Si algo falla

Estos son los mensajes que enseña Scroll Builder:

| Mensaje | Qué hacer |
|---|---|
| No hay ningún servidor de imágenes escuchando en `…` | Arranca `sd-server` o corrige la dirección en Integraciones |
| El servidor de imágenes no tiene ningún modelo cargado | Arráncalo con `--diffusion-model` o elige el modelo en su web |
| El servidor de imágenes respondió `<código>: …` | Lo que diga el servidor. Si pides referencias y no tiene `/v1/images/edits`, sale este mensaje |
| El servidor de imágenes de `…` no contestó en 15 min | Mira su ventana: puede que siga generando, o que el modelo no quepa en tu GPU. Usa uno más comprimido |
