# The publish queue

It gathers what was reviewed, tests it on this computer, sets aside what fails and is the one that writes
to `main`, without pull requests. **Off by default**; you turn it on per project in
**Settings › Per project › Publish what is approved**. Needs Linux or WSL with user systemd.
With the queue on, **Live** draws below the circle what is running, the line and what went live today.

- **What goes in:** the exact commit a conversation left (`cola` tool, `pedir`) and **another** one
  approved (`revisar`). A later commit does not go in. Also a pull request with `APROBADO` on its current commit, only if the project
  allows merging (Settings › GitHub). There the comment counts, as before: who wrote it is not checked.
  Turning the queue on takes in the open pull requests already approved.
- **How it tests:** with the command you write in the settings. Empty: `./ci-local.sh`, or
  `uv sync --all-packages && uv run pytest -q`, or `npm ci && npm test`.
- **Batches** of 8 at most, with a single test run for the whole batch; anything touching the queue, the installer or the dependencies goes alone.
- **On a red run** it repeats only the failed pytest tests to find the culprit, sets it aside with its reason
  and runs the whole suite once at the end. If `main` already fails, it stops and says so. Each notice of
  something set aside appears as a reminder in your Feed; you can turn them off in that same block («Avisos»).
- **A flaky test holds nobody back:** if it is the only red and, run alone, it passes three times on the same code, the
  batch goes on and a task is created to fix that test (with automatic tasks on). A skipped test does not count as green,
  and one that fails in three runs in a row is no longer forgiven: it is broken.
- **With automatic tasks on, Claude fixes what does not get in**, without notifying you: if its task is
  still open, it takes it up again with the reason; otherwise a fix task is created (also when `main` already
  fails, and that fix goes first). The fix task inherits the
  original's goal; with `main` broken it takes one in focus. It shows in your Feed if after three fixes it
  still does not get in, if the task is yours or you set it aside or paused it, or if your focus, pauses
  or vetoes do not let the fix start. Also if nobody is going to work on it: failed, waiting for you,
  for another task or for a date, out of attempts or stopped by you.
- **Scroll Builder is installed before saving to `main`** if automatic updates are on; if it does not start,
  `main` does not change. Without them it saves to `main` and says so. With a call, a dictation or a terminal
  open it neither restarts nor waits: it checks that the new version starts against a copy of your data, saves
  to `main`, and automatic updates install it later. Until then the change shows as «en main, sin instalar»,
  not as «en producción».
- **If a change takes longer than expected** (45 min publishing, or three test runs; 15 min approved
  without starting) it shows up in your Feed, once. Not with «Avisos» off.
- **Your changes** (in “More”) shows where each change of the queued projects is: stopped (and why), being
  published, waiting or live, one row per change. If review sends one back and nobody asks again within an
  hour, it also shows up in your Feed.
- **After pushing** it runs `./tras-publicar.sh` if the published commit has it (projects with a remote). If it
  fails, what was published stays and it shows in your Feed. Scroll Builder uses it to tag a new version.
- One timer per project (`scrollbuilder-cola@<id>`); no conversation needs to be open.
  `bandeja cola estado` shows what is waiting, what went in and what was set aside.

## The periodic release

For a project with its version in `pyproject.toml` and a `CHANGELOG.md` with «Sin publicar».
`bandeja cola version-activar <project>` installs a timer (09:00 and 21:00, and on boot if one was
missed); `version-desactivar` removes it and `bandeja cola version <project>` runs it now. It does not
use Claude. If the main branch has changes since the last tag, it raises the patch number, closes
«Sin publicar» and puts that commit in the queue. No conversation reviews it: the queue checks it is
exactly that, byte for byte, and runs the same tests as for any change. `tras-publicar.sh` tags it
(signed if the computer has the key) and creates the Release with the installers.

With self-updating on the «publicadas» channel, the queue no longer installs the app before publishing:
it arrives with the release, as for everyone else.

**Limit:** this is not isolation. Claude works with your same user on this computer.
