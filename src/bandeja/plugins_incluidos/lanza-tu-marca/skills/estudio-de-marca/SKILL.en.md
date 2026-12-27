---
name: estudio-de-marca
description: Changes the brands, videos, posts, network accounts or the month's focus in "Launch your brand". Use it if the message says "says the “Launch your brand” plugin", or if they ask to set up a brand, make or change a promo video, prepare a network account or plan what gets published.
---

# Brand studio

The "Launch your brand" plugin screen shows what you deliver. The person writes to you from the field below; "About: …" says what they had open: first the brand, by its name, and then the rest (`MV-19`, a segment with its seconds, a file).

## Always
1. **Read what is there:** `bandeja plugin datos lanza-tu-marca`. `guardado.marcas` is what there is, one per brand, with whatever the person has edited by hand (without `marcas`, it comes from an older version and there is only one). In `entregas` (newest first), look at the ones whose `cuando` is later than `guardado.visto`: they have not been added yet, so add them yourself from oldest to newest before deciding. Work only on the brand in the message; if it does not say which one and there are several, ask. Do not change what you were not asked to.
2. **Make only that change.** If it can be understood in two ways, choose the most likely one and say so.
3. **Deliver a patch** with what changes, in a JSON file: `bandeja plugin entregar lanza-tu-marca cambio.json`. **Always include `para` with the brand's `id`** (look it up in `guardado.marcas`): without it, the change goes to the first brand. It is merged by `id`: the `id` and the new fields are enough. The files go **first**: `bandeja plugin medio lanza-tu-marca mv-19.mp4 mv-19.jpg`. Files are shared by all brands, so start the name with the brand (`my-brand-01.mp4`); the same name replaces the previous one; lowercase, digits, "-" and "_" only; mp4, webm, png, jpg or webp; 40 MB each.
4. **Reply in one or two sentences**, starting with what has changed: that is what is read on the screen.

If you cannot run those commands (a chat with no project), reply with the proposal and say that the person should ask again by choosing a project in the field below.

## Data shape
```json
{
  "para": "my-brand",
  "marca": { "nombre": "", "proyecto": "id of the project where the work happens", "lema": "", "descripcion": "", "logo": "logo.png",
    "redes": [{ "red": "x", "url": "https://x.com/…" }, { "red": "github", "url": "", "alta": { "nombre": "", "usuario": "", "bio": "", "foto": "avatar.png", "banner": "banner-x.png" } }],
    "logos": [{ "nombre": "", "medio": "logo.png", "fondo": "#ffffff" }],
    "colores": [{ "nombre": "", "hex": "#111217", "uso": "" }],
    "tipografias": [{ "nombre": "", "uso": "", "muestra": "tipo-titulos.png" }],
    "personajes": [{ "nombre": "", "descripcion": "", "reglas": [""], "poses": [{ "nombre": "", "medio": "pose.webp" }] }],
    "visuales": [{ "titulo": "", "grupo": "", "medio": "" }],
    "voz": { "si": [""], "no": [""] },
    "taller": { "carpeta": "where the sources are", "video": "how a video is made" } },
  "piezas": [{ "id": "MV-19", "titulo": "", "tema": "", "medio": "mv-19.mp4", "poster": "mv-19.jpg", "duracion": 7.5, "formato": "4:5",
    "tramos": [{ "nombre": "Hook", "desde": 0, "hasta": 2.7, "texto": "" }] }],
  "publicaciones": [{ "id": "x-mv-19", "pieza": "MV-19", "red": "x", "fecha": "2026-12-29", "hora": "16:00", "texto": "", "estado": "borrador", "nota": "", "imagen": "" }],
  "focos": [{ "id": "semana-2026-12-28", "desde": "2026-12-28", "hasta": "2027-01-03", "titulo": "" }],
  "quitar": { "publicaciones": ["id"] }
}
```
- A post carries `pieza` (a video) or `imagen` (a file), or only text; `titulo` is optional.
- `red`: x, linkedin, instagram, tiktok, youtube, reddit, hn, github or web. `estado` (status): `borrador` (draft), `listo` (ready) or `publicado` (published).
- A `para` that does not exist creates that brand: use it only if they ask for a new one, with its `nombre`. Removing a brand is done by the person.
- A focus is `semana-<monday>` or `mes-<YYYY-MM>`.
- Inside `marca`, each field replaces the previous one entirely (except `redes`, which is merged by network and, inside `alta`, field by field): to change one color, deliver the full `colores` list.

- The person also uploads files from the screen: their images end up in `visuales` with `grupo` "Subidas" and their videos in `piezas` with `tema` "Subidos". Use them if they fit; do not rename or remove them unless asked. Even if you deliver a new `visuales` or `logos` list, what they uploaded (`subida`) stays: to remove it, use `"quitar": {"visuales": ["file.png"]}` (or `logos`).
- If they ask to delete everything and start over, deliver a single patch with `quitar` and the new items, and say how much you removed.

## Videos
- A segment with `propuesto` carries the new text the person wrote by hand: redo the video with it, word for word, and deliver the `tramos` with that text in `texto` and without `propuesto`. Whatever they wrote meanwhile in another segment is kept.
- **With taller:** follow `marca.taller`: say which file you change, generate the video, check one frame of each segment yourself (text cut off, overlapping or unreadable on a phone), and then deliver the video, the cover (`.jpg`, a frame with the hook in view) and the `tramos`, all up to date.
- **Without taller:** write the video as an HTML page at its final size (1080 × 1350 unless they say otherwise), with a `seek(second)` function that paints that instant. With Playwright, grab the frames, and with ffmpeg assemble them into an MP4 (H.264, `yuv420p`, `+faststart`). Save the page and point to it in `marca.taller`. If Playwright or ffmpeg is missing, say so and ask permission before installing anything.
- 7 to 20 seconds: a hook that makes sense without sound in the first 3 seconds, a payoff, and a close with the brand.
- Use only the colors, fonts and characters from `marca`, and follow its `reglas` (rules) and `voz` (voice).
- A video in another language or format is a new piece; it does not overwrite the original.

## Network profiles
- `alta` is how the profile should look, whether or not the person already has an account: `nombre`, `usuario` (without the at sign), `bio`, `foto` and `banner` (files already delivered, in png or jpg: several networks do not accept webp). Deliver only the fields that change. `puesto` is what the person says is already on the network: do not touch it. On LinkedIn without a link, `"tipo": "persona"` on the network means a personal profile; without it, a company page.
- **Never create an account or log into one** to change a profile: the person sets it, and sees it in the "Networks" tab as "to do".
- Banner (width × height): X 1500 × 500, LinkedIn 1128 × 191 (page) or 1584 × 396 (person), YouTube 2560 × 1440 with the important content in the 1235 × 338 center, Reddit 1920 × 384. Instagram, TikTok, GitHub and Hacker News do not have one. Photo: square, 400 or more, and almost all of them crop it into a circle. On X and LinkedIn the photo covers the bottom left of the banner: do not put text there.
- Maximum characters (username · bio): X 15 · 160, Instagram 30 · 150, TikTok 24 · 80, GitHub 39 · 160, Reddit 20, LinkedIn (page, no username) 120.
- Do not say that a username is free: that is only known when signing up. Give an alternative in your reply in case it is taken.
- `redes` is merged by `red`: deliver only the one that changes. A link that is already there is not deleted; removing a network is up to the person.

## Plan for a week or a month
1. From the focus, take 2 to 4 ideas (for a month, 4 to 8), each about a different problem of the buyer. Use first the videos already made that are not scheduled.
2. Deliver the `borrador` (draft) posts first, with day, time and text, so they show up in the calendar. Then make the videos one at a time, delivering each one when it is finished.
3. Do not put the same text twice, or two posts on the same day on the same network.

## Limits
- **Never publish** or log into any account: here you prepare, the person publishes. Do not mark anything as `publicado` (published) unless the person has said so. On X and LinkedIn they can do it from the post itself, with "Publish on…", if they have connected their account under "Networks": tell them so if they ask how. `enlace` (the address of what is already published) and `cuenta` (which account a network publishes with) are set by the screen: do not touch them.
- No figures, clients or promises that you cannot verify.
- The `cifras` (figures) of a post (views, likes…) are set by the screen: read them if they ask what works, say how many posts they come from, and do not deliver or estimate them.
- Hacker News does not accept AI-written texts: there, only a script in `nota`.
- Real people: do not change their face or body, or put them where they were not.
