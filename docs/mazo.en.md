# The Feed of cards

[← README](../README.md) · [Español](mazo.md)

## The Feed of cards

With the `bandeja.mazo_ext:extension` extension (`extensiones = [...]` in the config), everything waiting for an answer from you (questions from a task, questions with buttons from a conversation, images to judge, alerts) is dealt into **cards**, grouped by project into piles (or into a feed, newest on top). You answer by tapping; swiping right picks the recommended option and left discards; what you answered waits 50 s so you can **Undo**. The call's voice reads the same cards (`bandeja.mazo_voz`) and the **Feed** tab takes the first spot on the phone's bar. Without further extensions it brings three types of card: **Question**, **Yes / No** and **Demonstration**.

**Your own kinds of card** (a result to rate, a proposed rule, a note…) are one more extension, without touching the core:
- *The data:* your cards come in through `Extension.bandeja` (new keys of `/api/bandeja`, e.g. `notas_por_ver`).
- *Look and answers:* a script in your extension signs up with `(window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => …)` and uses `api.tipo(def)` (name, stamp, which keys it comes from, how the card is drawn, how it is answered), `api.valoracion(v)` (stars and opinion when marking something as seen), `api.gancho(nombre, fn)` and `api.usuario(nombre)`. The colors of your projects, with `registrarColores`. The full reference is in the comments of `mazo_web/cartas.js` and there is an example in `tests/js/cartas-ext.test.js`.
- *Voice:* `mazo_voz.registrar_fuente`, `registrar_cartas` and `registrar_fuera` (how it is read and when it is only announced), `mazo_preferencias.registrar_tipo` (so you can say “don't ask me this”) and `mazo_plantillas.registrar_prefijos` (your task codes, so the voice does not read them).

## Clear cards, no repeats, with ratings and memory

All four come with the Feed and their data stays on your computer.

- **Well-written cards.** In Settings, “Write cards better” (off by default, because it uses your subscription: one call per question, at most 30 per hour). When on, each question is rewritten before it is shown: title, reason and clear options. The options are the same and when you answer, the original one is sent. While it is being written, the card waits at most 30 s; if it fails, it appears as is. If it cannot be understood, “⋯ → Badly framed” writes it again. Permissions and alerts are not rewritten.
- **Reminders and no repeats.** Say “remind me…” and on that day a card appears with **Done**, **Later** and **Discard**. And if a conversation or task wants to ask something that is already waiting for you in that project, or that you already answered in that task, it does not reach you twice. Nearly identical words are stopped at no cost; with **Write cards better** on, a light model also catches the same question worded differently (about 1,300 tokens and 3 seconds).
- **One-tap rating.** What you only have to see (an image, an alert) has 👍 and 👎; so does a visual Claude asks you to score. The comment appears only with 👎 and is optional; tapping the thumb again removes it.
- **It learns from what you say.** When you say “always…”, “never…” or “from now on…”, Claude notes it and follows it in the next conversations and tasks. In Settings, “What I've learned about you”, you see, edit, pause or delete it. It starts empty.
