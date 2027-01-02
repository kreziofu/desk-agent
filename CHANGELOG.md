# Changelog

## Unreleased

- With Claude Code, the thinker can look at pictures in the project (`LOOK`), at most four a step.
- Code about passwords or credentials, such as `password_validation.py`, is now searched and edited.
  Before, any file with such a word in its name was left out, and a search could report that no line
  matched. Code files named just `secrets.py`, `credentials.py` and the like are still left out, and
  searches now say which files they did not look into.
- Commands the agent runs in your project no longer get environment variables that look like keys,
  tokens or passwords. `DESK_AGENT_KEEP=NAME,NAME` passes the ones your tests need.
- With Claude Code, the steps of one task are now one conversation, so the thinker no longer forgets
  files and reads them again. In five pairs of runs the cost fell 22% with equal or better test results;
  the shortest task got 11% dearer (see RESULTS.md). Other services work as before.
- The run ends with a line on where the time went: the thinking model, the helper and the commands.
  The time of every call is kept in the job's file.
- The agent is told that what a project builds often has to fit something it does not make, such as a
  bought part, a file format or an outside service: to design for the real thing and to name what it
  assumed. It has not been shown to improve results.
- Error messages, output and names use the task's own words, unless the project already has its own way
  of wording them. Tests and other programs often look for those words.
- The program adds a note to the report when the last test run failed, when a command that passed
  before now fails, when nothing was run after the last change, or when a file has an error in it.
  Before, "tests pass" could stand there after a failed run.
- After every step the program reads the changed Python, JSON and TOML files. If an edit broke one,
  the agent is told and does not finish in that step.
- An edit with only the indentation wrong is carried out with the indentation of the file. If the
  lines are not there, the agent is told the closest place; if they are there more than once, where.
- `DONE IF PASS` no longer accepts a test run that found no tests, and when a command that passed
  before now fails, the agent is told which files changed in between.
- Searches count the names a piece of code defines more. Searching by a function's description found
  it among the first ten in 57% of cases instead of 53% (Python's own library), 66% instead of 59%
  (synapse) and 71% instead of 66% (imod-python). No model was used in this test. On four small
  bugs, run before and after all these changes, every run was correct and the cost was not lower
  (see RESULTS.md).
- Fixed: when the searching model left the folder out of a path (`tasks.py:43-75` for
  `app/tasks.py`), the lines it had found were thrown away. Such a path now counts if only one file
  fits.
- Many more kinds of file are read, among them Vue, Svelte, `.mjs`, SCSS, Dart, Lua, Scala, XML,
  `Makefile` and `Dockerfile`. Before, the agent could not find or show them.
- Skipped: more cache folders, `target` of Cargo and Maven, and folders with a `CACHEDIR.TAG`.
- The agent is told to change nothing where the task is already met.
- Files up to 20 MB are read; the limit was 100 KB. A file over 500 KB gets few places in a search,
  so a data or lock file does not crowd out the code. The published results were measured with the
  old limit.
- Faster with many or large files: after an edit only what changed is indexed again, and skipped
  folders such as `node_modules` are no longer walked. This saves time, not tokens.
- Fixed: after a change to a long file of repetitive lines, lining up the line numbers could take
  minutes.
- Corrected the cost comparison. The published figures priced plain Claude Code as a claude.ai
  subscription bills it. With an API key it is cheaper, so desk-agent saves less: 1.4 times on the six
  Commit0 libraries, not 1.8. [README.md](README.md#benchmark-results) now shows both. No runs changed.
- Fixed: on Python 3.10 and 3.11 the agent did not start, and on Windows it could not have found the
  `claude` program there.
- Fixed a test that usually failed unless `PYTHONDONTWRITEBYTECODE` was set.
- Added a GitHub Actions workflow that runs the tests on Linux, Windows and macOS.

## 0.1.0

First release. Early: measured with Claude Opus and Claude Haiku in Claude Code, on Windows.

- A coding agent in which a strong model (the thinker) sees only what it asks for, and a cheap model
  (the searcher) finds things in the project for it.
- `/desk-agent` and `desk-chat` skills for Claude Code, installed by `install.py`.
- Changes are listed by the program and can be undone. Questions, plans, rules and several tasks at
  once are supported.
- Connections to Codex, opencode, API keys and local models, **not yet tried** with the real
  services.
- A benchmark in [bench/](bench/README.md) and measured results in [RESULTS.md](RESULTS.md).
