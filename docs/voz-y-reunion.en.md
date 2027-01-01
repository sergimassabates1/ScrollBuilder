# Voice and meetings

[← README](../README.md) · [Español](voz-y-reunion.md)

## Voice: no setup

With `bandeja[voz]`, press the mic and dictate. Spanish and English, mixed if you like, with live text
and a second pass when you stop; on the processor, without a graphics card and without the audio leaving your computer.
It does not understand Catalan.

The first time, the model is downloaded (Parakeet Ultra, 490 MB). It uses about 1.5 GB of memory while you
dictate and releases it after 10 minutes (`BANDEJA_VOZ_OCIOSO_S=seconds` changes it; `nunca`, always
loaded). `BANDEJA_PARAKEET_DIR` says where it is or is saved.

In **Settings → Voice** there are only two things:

- **Language:** the one for meetings (on automatic it is detected). When dictating you do not need to choose it.
- **Words that come out wrong** (up to 100). **Correct spelling:** the model prefers it when
  something sounds similar. **It comes out as** (optional, several separated by commas): that exact
  spelling is replaced, as whole words; do not put a word you actually use.

### The names it already knows

Without you noting anything, dictation takes into account the names of your projects, common technical
terms and **the names in the conversation you are dictating in**: the ones Claude has written in it with a capital
or with letters and digits. They are extracted on your computer, without AI, and are not saved. What you dictate does not count:
if it came out wrong, the error would repeat.

### Low-memory computers: TinyASR (experimental)

Off by default. It uses ~0.1 GB of memory instead of ~1.5 and downloads ~80 MB, but makes more
mistakes (FLEURS word errors, Spanish / English: 5.4% / 8.1%, against 3.3% / 5.5% for Parakeet), **does
not understand a Spanish and English mix** (you dictate in
the language of Settings → Voice or, on automatic, in the app language) and in Spanish your noted words barely help.

There is no pip package: its library is built on each computer with [Rust](https://rustup.rs) (only
tested on Linux x86_64, with commit `82df8aaa266baacd80f54f80459028dd24e55b31`):

```sh
git clone https://github.com/dkaraush/tinyasr && cd tinyasr && git checkout 82df8aaa266baacd80f54f80459028dd24e55b31
cargo build --release --features c-api
mkdir -p ~/.local/share/bandeja/voz/tinyasr
cc -shared -o ~/.local/share/bandeja/voz/tinyasr/libtinyasr.so \
  -Wl,--whole-archive target/release/libtinyasr.a -Wl,--no-whole-archive -lpthread -ldl -lm
```

Then start with `BANDEJA_TINYASR=on` (`BANDEJA_TINYASR_DIR` says where it is). `bandeja[voz]` is still
needed.

### Without Parakeet, or with a cloud service

`BANDEJA_PARAKEET=off`, or not having `sherpa-onnx`, brings back dictation with Whisper (also in
Catalan) and with it the choice: the first time you dictate it asks how to transcribe, with your audio
waiting, between your computer and an OpenAI-compatible service (`/audio/transcriptions`): Groq,
OpenRouter, OpenAI or another with its base URL. You change it in Settings → Voice. The keys are saved in
`~/.config/bandeja/secretos/claves.json` (0600, outside any repo; the web only sees the last 4
characters). With the cloud there is no live text, only “It comes out as” is applied and the terms are not
sent. `voz = "local"` in the config skips the question.

## Call: talk to Scroll Builder

It is not on by default and needs your key for a voice provider, which charges for it.

1. Add `"bandeja.llamada_ext:extension"` to `extensiones` in `~/.config/bandeja/config.toml` and restart
   (`systemctl --user restart bandeja` on Linux).
2. **Integrations** → **Gemini** (key from [Google AI Studio](https://aistudio.google.com/apikey); in the
   European Economic Area, Switzerland and the United Kingdom the project needs billing enabled),
   **Qwen Omni** (key from [Alibaba Cloud Model Studio](https://modelstudio.console.alibabacloud.com/),
   Singapore region) or **OpenRouter (voice)** (in alpha; key from [OpenRouter](https://openrouter.ai/settings/keys)
   with balance, and you choose the model).
3. Paste the key, tick the box **“Yes, send my voice and the call context…”** and save. Set the monthly cap.
4. On the **Feed**, choose the provider in the selector next to **“Call”** (Gemini comes by default) and press
   **“Call”** (or start it from a conversation). On a phone, HTTPS is required.

Without the box, nothing is sent. If you remove it, or delete or change the key, the call in progress stops
sending within a few seconds and is cut off. What leaves your computer and what each provider does with it:
[privacy](privacy.md#voice-calls). By voice you can hand over work and answer or dismiss Feed questions;
permissions, images, rules, goals and anything legal or irreversible you decide on screen.

## Meetings: record and read what was said

The **Meetings** plugin comes with Scroll Builder (“More” → “Meetings”; pin it or turn it off in “More” →
“Plugins”). It has a section to **Record**, another with your **Meetings** and, if an extension adds
them, other logs (`docs/extensiones.en.md`).

| What you record with | What it picks up | Where |
|---|---|---|
| **This phone / This device** | The microphone of the device you are on (“This phone” on a touch screen, “This device” elsewhere) | Any browser with HTTPS |
| **Video call on the PC** | What plays on the PC and your microphone, separately | Linux PC with PipeWire (`pw-record`) |
| **PC microphone** | The PC's microphone | Same |

Only the options your computer allows appear. Search also looks in what was said.

While you record you see the time, the level and the text. When you stop, it separates the voices (`Person 1`,
`Person 2`…; tap a name to change it) and asks Claude for a title and a summary.

- It needs local Whisper (`bandeja[voz]`). To separate voices, `bandeja[reunion]`
  (`sherpa-onnx`; its models, about 45 MB, download on their own).
- The audio is deleted when finished (`[ext.reunion] conservar_audio = true` to keep it). Only the text
  goes to Claude.
- **With your phone, leave Scroll Builder open and the screen on.** If the connection drops, it keeps
  recording and sends what is missing when it comes back. If the phone cuts the microphone, it tells you how much was not recorded. After 2 h with no
  audio arriving, the meeting is closed with what there is. Closing the page loses what was left to send.
- Restarting Scroll Builder ends the PC recording with what it had. The phone one carries on where it was if it
  reconnects within 10 minutes.
- One meeting at a time, 4 hours at most. **Always tell the others you are recording.**
- On an earlier install, add `bandeja.reunion_ext:extension` to `extensiones` in your config.
