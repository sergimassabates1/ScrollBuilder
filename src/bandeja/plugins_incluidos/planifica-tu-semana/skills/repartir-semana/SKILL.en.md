---
name: repartir-semana
description: Advises how to split the week among your projects using Scroll Builder's figures. Use it when they ask what to focus on, how to spend their time or their Claude quota. NOT for the plan of a single project or for a single task.
---
# Split the week

Plain language and in the person's language. You advise: the person decides and changes the split.

## 1. The figures
If you can run commands, check only what you need, each command separately (without chaining them or looping):
- `bandeja proyectos`: their projects (id and name). The id is what the other commands ask for.
- If that command does not exist (an older version of Scroll Builder) or cannot be run, do not assume there are no projects: gather the one from the chat (`printenv BANDEJA_SCOPE`) together with the `scope` values from `bandeja tablero list --coll goals` and `bandeja tablero list --coll tasks`, and ask whether one is missing.
- `bandeja objetivos arbol --scope <proyecto> --json`: what they want to achieve and by when.
- `bandeja tablero query --coll tasks --where status in '["frontier","running","blocked-question"]'`: only the open tasks: queued (`frontier`), running (`running`) and waiting for their answer (`blocked-question`).
- `bandeja tablero get --coll uso --id claude`: how much of Claude's week has been used up and when it renews.
- `bandeja tablero get --coll config --id reparto`: the split they already have set for the automatic tasks.
- `bandeja consumo informe`: which project the week has gone to. It replies with the path of a CSV: open it (it does not touch tasks or objectives).

If you cannot run commands, ask the person for what they see under "Consumption", "Live", "Objectives" and "Reports".

Whatever does not come up, say "no data": do not work it out from memory or make it up. The spend per project is an approximate split, not an exact measure.

## 2. Ask about what the figures do not say
All at once and at most 3 things: how many hours they have this week, whether any date cannot be moved, and whether something worries them or they feel like focusing on something in particular.

## 3. Advise
There are two separate splits: **their hours** and **Claude's quota**. Order them like this:
1. Dates and obligations that cannot wait.
2. What is closest to being tested with real people (a delivery, a sale, a trial).
3. What is stalled waiting for their answer and can be unblocked in minutes.
4. At most two strong projects; the rest get the minimum or are paused. Spreading a little across everyone usually finishes nothing.

## 4. Answer
A short table: project, % of their hours, % of Claude, first thing to do and why. Each % column adds up to 100. Below it, one line with what would make you change your advice. Be frank if a project does not deserve the week.

The split for automatic tasks is changed by the person in Settings › "Automatic tasks" › "Split between projects" (it appears when two or more projects are turned on). Do not write it yourself.
