---
name: poner-objetivos-al-dia
description: Brings the objectives of your projects up to date by talking with you. Use it when they want to review, update or set objectives or goals, or say what they have achieved or what no longer matters. NOT for noting down a single task or for checking where a business idea stands.
---
# Bring objectives up to date

Plain language, no jargon, in the person's language. The person decides; you sort out what matters and ask only what is needed.

## 1. Look before asking
If you can run commands (each one separately, without chaining them or looping):
- `bandeja proyectos`: their projects (id and name). The id is what the other commands ask for.
- If that command does not exist (an older version of Scroll Builder) or cannot be run, do not assume there are no projects: gather the one from the chat (`printenv BANDEJA_SCOPE`) together with the `scope` values from `bandeja tablero list --coll goals` and `bandeja tablero list --coll tasks`, and ask whether one is missing.
- `bandeja objetivos arbol --scope <proyecto> --json`: their open objectives, with progress and blocks (`--todos` includes the closed ones).

If you cannot run commands, ask them to tell you, or paste, what they see under "Objectives". Do not make up objectives or progress.

Objectives go from far to near: **destination** (where they want to get to), **month**, **week** and **day**. Each one can hang from a more distant one.

## 2. Talk, one project at a time
Show them in a few lines what there is and point out anything odd: past dates, something with no progress, a week with no objective, something that hangs from nothing. Ask at most 3 things per turn: what has been achieved, what has changed, what they no longer want. If they have none of these, start with where they want to get to and what they want to have by Friday.

## 3. Propose the changes
A short list: **continue**, **achieved**, **drop** and **new**. Each new objective says how it will be known that it is done (a number or a fact that can be seen) and by when. Keep them few: better one or two a week than ten. "Work on the website" is not an objective; "3 people try it before the 20th" is.

If the person is there and you have the `preguntar` tool, ask for the yes to the list there and set `objetivos: true` on the first question: the card shows a picture of the objectives. It is what there is now, without the changes you propose: say in the question and its options what changes, and do not repeat what the picture shows. The person can comment on each objective there: their answer then brings “About the goals:” and one line per objective. If only comments arrive, that is not a yes yet: adjust the list and ask again.

## 4. Apply only what they accept
Ask for a clear yes to the list. Without it, change nothing. In an automatic task, or if the person is not there, leave the proposal written down and stop there.

Before creating one, check that the project id is one you have seen or the one the person gives you: with a wrong id it does not show up anywhere. The dates must exist.

With their yes, make each change with one command:
`bandeja objetivos cambiar --id <id> --data '<json>' --by yo --motivo "<why, in their words>" --origen persona`
- If the objective already exists, first check `bandeja tablero get --coll goals --id <id>` and add `--if-version <version>`. In `--data` put only the fields that change.
- To close one: `{"status": "logrado"}` (achieved), `{"status": "abandonado"}` (dropped) or `{"status": "sustituido"}` (replaced). Use these exact values: the code reads them.
- New: a short, clear id (for example `tienda-semana-primeras-ventas`) and `{"scope": "<proyecto>", "title": "…", "horizon": "semana", "due": "YYYY-MM-DD"}`. `parent` is the id of the objective it hangs from, which has to be more distant.
- If the command fails, report what it replies. Do not change it through another route.

At the end, run `bandeja objetivos validar` and give a 3-line summary: what has changed and what comes next. If you have `preguntar`, leave the summary in the chat and also send a notice of one short sentence (`informativo: true`) with `objetivos: true`: now the picture shows how they ended up. If you cannot run commands, give the person the list so they can note it under "Objectives".
