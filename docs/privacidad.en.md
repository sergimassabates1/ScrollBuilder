# Usage data (telemetry)

[← README](../README.md) · [Español](privacidad.md) · The [voice call](#voice-call) is covered separately.

Telemetry is **off until you say yes**. It can only send usage data **without
content**, to know whether Scroll Builder installs and updates well, how much it is used, how much
each conversation costs and what fails. The first time you use it, it asks you (with “Yes” and “No” the same size) and, if
you say no, it does not ask again. You change it in **Settings → Privacy and usage data**.

## Who is responsible

The person whose name and contact Scroll Builder itself shows on the first-time card and in
**Settings → Privacy and usage data**, section “Who is responsible and who keeps it”. It also states
there who keeps the data on their behalf (the data processor). Both come from
`src/bandeja/telemetria_responsable.json`.

## What is sent

In every transmission:

- a random identifier created when you turn it on (it is not your username, your account or your computer);
- the Scroll Builder version, your system (Linux, Mac or WSL) and the Python version.

And these events, each with its date and time (UTC, to the minute):

| Event | What it carries |
|---|---|
| `scrollbuilder init` step | which one (python, uv, claude, config, user, service, web, login, other) and whether it went well, with a warning or failed; no messages. “claude” covers whether it is installed and whether its session is signed in |
| End of `scrollbuilder init` | good or bad |
| First chat | minutes between the end of the installation and your first answer |
| Update | version before and now |
| Running | that Scroll Builder was on that day |
| Plugins | which of the ones that come with Scroll Builder you have installed or starred (no others); sent when it changes and once a month |
| Screens of the day | how many times you opened each one (Inbox, Chat, Settings, Live, All); the Feed, plugins and any other are counted together as “extension”, without their name |
| Usage of the day | how many Claude answers there were |
| | tokens (input, output, cache read and cache write) by model family (Opus, Sonnet, Haiku, other) |
| | how many times each Claude Code tool was used (those of an MCP server count as “mcp” and those not on the list, as “otra”, meaning other) |
| | how many times skills were used: by name only those on the list shown in the notice; the rest, as “otra” (other). By default the list is empty |
| | how much the context took up when each new conversation started, in bands (under 20,000 tokens, 20,000-40,000, 40,000-60,000, 60,000-100,000, 100,000 or more) |
| Failures of the day | where (a Scroll Builder module or screen of its own; anything from an extension or a plugin, as “extension”, without its name), what type (the error class, such as TypeError; those not on the list, “otro”, meaning other) and how many times, with a cap of 100 per pair and 20 pairs a day. No message, traceback, line, path, URL or text |
| Answers that do not arrive | whether it was Claude, Codex or another engine, why (it did not start, it was cut off without an answer, it took too long, the service was overloaded, it is not installed, you have not signed in or you reached your usage limit) and how many times. With the same caps as failures. No message, traceback, model or text |

The list is closed: an event, a field or a value that is not on it is rejected or counted as “other”,
without saving the value.

## What is never sent

Of a failure, neither its message nor its traceback, line, path or URL. Nor what you write or Claude answers you; the names of your projects, conversations, skills, plugins or
screens of your own; paths, keys, your username or your computer's name; nothing that identifies your Anthropic or OpenAI account (email,
plan, keys), nor what is inside your Claude Code or Codex sessions. Your IP address is not stored with the data.

## When and where

- With telemetry on, data is sent over HTTPS, roughly every 15 minutes if there is something
  pending, to the server given in `telemetria_responsable.json`. A day's summary goes out when
  the day has ended.
- Before you decide, only the installation steps, the first chat and updates are noted **on your computer**, without an
  identifier, for at most 30 days. If you say yes, they are sent; if you say
  no, they are deleted. Daily usage, plugins and failures are not counted without your yes.
- The local state is in `telemetria.json`, in the data folder, readable only by your user.
- If you turn it off, the identifier you used stays in that file, only on your computer and only
  so that you can ask for its deletion. Nothing is sent with it; if you turn it on again another is created.
- If what is sent or what it is for changes, you are asked again. Until you accept, the new things are not
  counted; what you had already accepted is. If you answer “No, thanks”, all telemetry is turned off.
- In the official copy, the processor is Cloudflare, Inc. (USA). The database is in the EU, but
  the transmission goes through its global network and it may process data (including the IP) outside the EU, including the USA,
  under the EU-US Data Privacy Framework and the standard contractual clauses
  ([data processing agreement](https://www.cloudflare.com/cloudflare-customer-dpa/)).

## What for, legal basis and retention

To detect and fix failures, to see what keeps you from receiving an answer, to measure whether Scroll Builder installs and updates without help, how many people use it, whether each version
improves usage, and what is used most and how much each conversation weighs, and to show on each Scroll Builder
plugin how many installs have it and how many have given it their star (**those totals are
public**). It is not used for advertising, not
sold or shared, and not combined with other data.

The legal basis is your consent (GDPR art. 6.1.a). Events are deleted from the server after 12 months;
counts without an identifier may be kept longer. If you are under 14, do not turn it on.

## Plugin stars

They are separate from telemetry, whether you have it on or not. A star is only sent if **you press it** on
a public plugin. Offline, it is saved on your computer and sent the next time you open “Plugins”
(the same when you remove it). It goes over HTTPS to the same server: which plugin it is (one of those that come with Scroll Builder
or a public GitHub repository), whether you give or remove it, and a random tag, different for each
plugin, so it is not counted twice and can be removed; it is not the telemetry identifier and cannot be used
to link your stars together.

With the star, your IP, your username, the version and the date are not stored (as with any connection,
Cloudflare processes the IP to receive it and protect its service). Only the **total** for each
plugin is published. When you open “Plugins” the app requests those totals without identifying you (legitimate interest in showing the
figure and protecting the service, GDPR art. 6.1.f).

The legal basis for the star is your consent (art. 6.1.a): you give it by pressing it and withdraw it by removing it.
The row is deleted when the withdrawal reaches the server; the provider's recovery copies may
keep it for up to 30 days. If you are under 14, do not give it.

Controller and processor: those on this page. “Delete my data” does not remove stars: you remove them one by
one. We do not know who gave each one (art. 11): your tag is in `plugins/estrellas.json`, on your computer;
if you delete that file we will no longer know which one is yours. To exercise other rights, write to us giving
the tag.

## Your rights

- **“See what I’ll send”** shows the exact JSON of the next transmission; what has already been sent remains visible.
- **“Delete my data”** withdraws your consent and asks the server to delete everything under your
  identifier (all of them, if you turned it off and on again). Each one is deleted from your computer
  when the server confirms it; if it does not respond, it is retried. Turning it off does not request deletion.
- If no identifier is left on your computer (you never turned it on, it was already deleted or you turned it off with
  an earlier version, which did not keep it), deletion cannot be requested and the app tells you so. The
  events are deleted from the server after 12 months anyway.
- You can access, rectify or restrict the processing by writing to the Scroll Builder contact, and
  lodge a complaint with the Spanish Data Protection Agency (Agencia Española de Protección de Datos, [aepd.es](https://www.aepd.es)).

## Without a configured server

A copy of Scroll Builder whose `telemetria_responsable.json` has no controller or no server neither asks
nor sends anything, whatever you do in Settings.

Code: `src/bandeja/telemetria.py` (the closed list is `EVENTOS`); tests:
`tests/test_telemetria.py`. Scroll Builder's other connections (Anthropic and whatever you turn on) are in the [guide](guide.md#security-and-privacy).

## Voice call

None of this is telemetry: **we do not receive it**. The call only exists if you put **your key** for a provider
(Gemini Live, Qwen Omni or OpenRouter) in **Integrations** and tick, for each one, the yes box next to the key.
Without that yes it does not connect. You can remove it, or delete the key, at any time and from any tab or
device: there are no more calls and the one in progress is cut off. Changing the key cuts it too. With Qwen and OpenRouter, which go through
your computer, nothing else leaves and it closes in under 1 s. With Gemini the page talks directly to Google: it
checks with your computer every second and hangs up in 1 or 2 s; if it cannot check, it stops sending at 4 s
and then hangs up. What has already been sent is handled by the provider under its terms (table below).

**What is sent to the provider when you call**, from your computer and with your key: your voice and everything
the microphone picks up (also that of anyone speaking nearby: tell them beforehand), what you say and what it
answers you, and the call context: the names of your projects and screens, your preferences on how to be addressed, the
latest messages of the conversation you call from, and what the voice looks up (tasks, Feed cards, conversations
and app state). It may include other people's data, such as names or emails.

| Provider | Where it is processed and what it does with it |
|---|---|
| Google (Gemini Live) | It may process and keep it outside the EU, for 55 days to detect abuse. In the European Economic Area, Switzerland and the United Kingdom it requires billing to be enabled and does not use it to improve its products. Outside those areas, on the free plan it does use it, and human reviewers may read it. The voice can search Google |
| Alibaba Cloud (Qwen Omni) | Data kept in Singapore; processing may take place in other countries, outside the EU. It states that it does not use them for training; its notice does not say how long it keeps them |
| OpenRouter and the company of the model you choose | Outside the EU. What each one keeps depends on its terms and on the privacy settings of your OpenRouter account |

The exact text of each checkbox, the one that counts, is the one the app shows.

**What stays on your computer:** the transcript and what was done in each call (“Meetings” → “Calls”). The audio
is only saved if you turn it on (`[ext.llamada] guardar_audio`, off by default) and is deleted after 30 days.
