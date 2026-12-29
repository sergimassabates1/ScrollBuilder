# Reports and goals

[← README](../README.md) · [Español](reportes-y-objetivos.md)

They come with new installs. If you had it from before, add to `extensiones` in
`~/.config/bandeja/config.toml` and restart:

```toml
"bandeja.reportes_ext:extension",
"bandeja.objetivos_ext:extension",
```

## Reports

“More” → “Reports”: a daily, a weekly and a monthly switch per project, off by default.

- **What they cover:** the tasks closed, what is waiting for your answer at that moment, what can be
  opened (images and links that Claude showed or that are in a task's delivery), the project's goals with their
  progress and its tokens for those days (what share of everything spent they are; they are counted from the Claude Code
  conversations on your computer, without copying their text).
- **When they come out:** the daily one, every day from 8:00 with yesterday's; the weekly one (Monday to Sunday) on Mondays from 8:00; the monthly one, on the 1st. When you
  turn one on, the one for the last finished period comes out. With nothing closed or to see, none comes out.
  “Run one now” summarizes the last 7 days.
- **What they cost:** one short call to Haiku per report, without tools, for the headline and three
  sentences. The limits are per project (the daily one, up to 31 a month for each). The figures and lists are
  produced by the code; a sentence from Haiku with a number that is not in what it was given is discarded.
  Claude is also told not to treat an open goal as done. As a safety net, the sentence that names it and
  marks it as done is discarded, or one that says “goal achieved” when there is none; it does not
  understand every way of saying it. If
  the call fails, the report comes out without sentences and is not retried.
- **What goes to Claude:** the project's name, how many tasks were closed, the title of each one and the
  first line of what its delivery says, how many things are waiting for your answer and their titles, and the
  goals with their progress and whether they are open or achieved. Tokens and your conversations are not included.
  “Ask in a chat” also sends the whole report to that conversation.
- **Paused:** with “Pause everything”, the full shutdown or the project paused, the automatic ones wait.
  On resuming, at most one of each kind comes out, the one for the last finished period: never the late ones.
  “Run one now” does work while paused, because you ask for it. The view says how many tokens the last one spent.
- **Asking:** “Ask in a chat” opens a conversation about that report; Claude receives it with
  your first message.

## Goals

“More” → “Goals”: a tree per project with four time frames (destination, month, week and day). A
goal hangs only from another with a longer time frame. Progress is tasks done over tasks attached,
counting those of everything hanging from it. At the top you see what is due now and what comes next; below, in
“All goals”, you add, change and attach tasks (also from their card).

- **Proposed:** a proposed goal is accepted or discarded in the view or in the Feed (“New goal”). “Change” discards the
  proposal and keeps your reason in its history; to get another one, ask Claude for it.
- **Next goals:** when the active goals of a project average 90% or more (leaving out the destination, and with no
  month goal under half), or all of them are achieved, the Feed asks what's next with up to three to pick from. A goal
  with a figure counts by its figure, not by its tasks. The one you pick, or your own in your words, becomes active for
  a month with its first task; if the project is focused on others, it joins them. It asks at most once every 14 days per project, uses your subscription and is turned
  off in Settings.
- **“Not yet due”:** with active goals in the project, you can set aside a card from the Feed because
  something else comes first. Nothing is set aside on its own. It comes back after 14 days, with “See it now” or, if its task has
  a date, 72 hours before it. It does not appear in permissions, in what the question or its task marks as legal, or
  with the deadline less than 72 hours away; an unmarked legal question can still be set aside.
- **Tasks of a goal that is no longer going:** automatic tasks do not start those of a dropped or replaced
  goal, or of anything under it, and they say which goal it is. To let them start, move them to another goal from
  their card. A proposed goal does not stop them.
- **Terminal:** `bandeja objetivos arbol --scope <project>`, `validar` and
  `cambiar --id <id> --data '{…}' --by <role> --motivo <why> --origen <where from>`. Each change
  stays in the goal's history.
- **Who decides:** what you decide (`decidedBy: yo`) is not changed by Claude on its own. An automatic task
  does not write as you and, for a goal it did not propose, it only notes the progress.

It does not use your subscription. Claude reads them with `bandeja objetivos arbol` (`goals` collection).

Extensions: with `[ext.objetivos] solo_vista = true` only the view and its read and decision routes are loaded,
without editing, cards or “Not yet due”, for those who bring their own; `quien`, `origen`,
`grupo` and `despues` change the person's name and the place in the bar.
