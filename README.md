# desk-agent

A coding agent that keeps the strong model's context small, so long work on a project costs less.

You give it a task. It does the work without loading your project into your chat, tells you which
files it changed, and can undo them.

**On 58 real bug fixes from SWE-bench Verified it fixed 53, plain Claude Code on Opus 52. In a later run of 20 of them it
fixed 17, plain 19. On six public libraries both passed the same tests. It cost 1.8 to 2 times less when Claude Code is used with
a claude.ai subscription, and 1.4 to 1.6 times less when it is used with an API key, both counted at
API prices. It was often slower. Plain Claude Code on Sonnet cost less than desk-agent and fixed 47.**
[Benchmark results and their limits](#benchmark-results).

**Status: early.** Built for and measured in **Claude Code** with Claude Opus and Claude Haiku.
Connections to Codex, opencode, API keys and local models are there but **have never talked to the
real service**. [Test reports are very welcome.](CONTRIBUTING.md)

## How it works

It uses two models, and you choose both:

- the **thinker**, a strong model, decides what to do and writes the code;
- the **searcher**, a cheap model, finds things in the project for the thinker.

The thinker never reads the whole project. It sees the task, the lines of code it asked for (its
"desk") and the result of its last actions. The searcher finds the rest. Ordinary code, not a model,
copies lines from your files and applies the edits.

With Claude Code, the steps of one task are one conversation, so the thinker keeps what it has read
and pays little for it again. If there are more than about five minutes between two steps, or the
conversation gets long, it starts afresh from its notepad, a list of what was done and its desk, which
then has a fixed size. With every other service each step is such a fresh start.

With Claude Code the thinker can also look at pictures in the project (PNG, JPEG, GIF, WebP), such as
a drawing to build from or a rendering of its own result. This lets it see; in small 3D-modelling
trials it did not make it more accurate than plain Claude Code.

## Benchmark results

Unless a table says otherwise: Claude Opus + Claude Haiku against plain Claude Code on Opus, in US
dollars at API prices.

**What plain Claude Code costs depends on how you sign in.** On a claude.ai subscription it keeps its
cache for one hour; with an API key, for five minutes, which is
[cheaper to store](https://code.claude.com/docs/en/prompt-caching). desk-agent uses the five-minute
cache, which [made longer tasks cheaper](RESULTS.md#one-conversation-instead-of-fresh-calls). In the
runs on the six libraries and our own tasks it did not yet store anything, so its price there is the
same either way. All our runs were on a subscription. The API key figures are those same runs with the
price worked out again, not new runs.

### Real bug fixes: SWE-bench Verified

58 real bugs from six Python projects (Django, SymPy, Sphinx, xarray, pytest and Pylint), checked by
the benchmark's hidden tests, one run each:

![Chart: bugs fixed, price and median time on all 58, desk-agent against plain Claude Code](charts/swe-bench.svg)

| tasks | fixed: desk-agent | fixed: plain | desk-agent | plain, subscription | plain, API key | times cheaper |
|---|---:|---:|---:|---:|---:|---|
| 33 marked over an hour | **29** | 28 | **$10.25** | $22.06 | $17.60 | 2.2 / 1.7 |
| 25 marked 15 minutes to an hour | **24** | 24 | **$5.48** | $10.11 | $8.06 | 1.8 / 1.5 |
| **all 58** | **53** | 52 | **$15.73** | $32.17 | $25.66 | 2.0 / 1.6 |

One more bug fixed with one run each is chance: read it as a tie in quality. The time for a task was
about the same (median 208 against 205 seconds). We ran it on Windows and left out 13 tasks that could
not be checked there, so **these numbers cannot be compared with published SWE-bench scores**. The
models may have seen these bugs in training. [How it was run](RESULTS.md#swe-bench-verified-58-real-bug-fixes).

#### Twenty of them again, on Linux

Run later with the published script, on 20 of these tasks (19 also in the 58):

![Chart: bugs fixed, price and median time on 20 tasks run again on Linux](charts/swe-bench-linux.svg)

| 20 tasks | fixed | price, API key | price, subscription | median time |
|---|---:|---:|---:|---:|
| desk-agent | 17 | **$7.26** | **$7.26** | 124 s |
| plain Claude Code, Opus | **19** | $11.37 | $14.40 | 123 s |

**Plain fixed two more this time.** desk-agent cost 1.6 times less with an API key, 2.0 times less on
a subscription. One run each, so two bugs could be chance, and this run does not show that desk-agent
fixes as many. Plain was told which commands it may run; desk-agent's task text was not changed.
[Details](RESULTS.md#twenty-again-on-linux).

#### With Claude Sonnet

The same 58 bugs with Sonnet 5.6: alone in Claude Code, and as the thinker in desk-agent.

![Chart: bugs fixed, price and median time with Opus and with Sonnet](charts/swe-bench-sonnet.svg)

| | desk-agent, Opus | desk-agent, Sonnet | plain, Opus | plain, Sonnet |
|---|---:|---:|---:|---:|
| fixed, of 58 | **53** | 44 | 52 | 47 |
| price of 57 tasks, five-minute cache | $14.48 | **$7.12** | $24.04 | $9.63 |
| time, median task | 208 s | 138 s | 205 s | **102 s** |

- **Plain Sonnet cost a third less than desk-agent with Opus** and was about twice as fast. It fixed
  six bugs fewer.
- **Sonnet as the thinker was the cheapest and fixed the fewest.** It cost 26% less than plain Sonnet
  and fixed three bugs fewer. With one run each, three bugs could be chance.
- One plain Sonnet run has no recorded price, so that task is left out of all four prices.
  [Every task](RESULTS.md#the-same-58-with-sonnet-as-the-thinker).

#### Does the cheap searcher matter?

Six of the 58 tasks, picked at random, with Opus in the searcher's place:

![Chart: bugs fixed, price and time on six tasks](charts/swe-bench-six.svg)

| six tasks | fixed | price | time |
|---|---:|---:|---:|
| desk-agent, Haiku searching | 5 of 6 | **$1.77** | 48 min |
| desk-agent, Opus searching | 5 of 6 | $2.55 | 26 min |
| plain Claude Code, Opus | 5 of 6 | $2.84 | 44 min |
| plain Claude Code, Sonnet | 4 of 6 | $1.37 | 46 min |

It does: with Opus searching, desk-agent cost 44% more. Prices are at the five-minute cache. One run
each, so read small differences as noise.

### Six libraries written again

On [Commit0](https://github.com/commit-0/commit0), where six public libraries have their function
bodies removed and both sides write them again, three runs each:

![Chart: price per run on six libraries](charts/commit0.svg)

| library | desk-agent | plain, subscription | plain, API key | times cheaper | tests passed, both sides |
|---|---:|---:|---:|---:|---|
| `cachetools` | **$0.22** | $0.55 | $0.40 | 2.5 / 1.9 | 215 of 215 |
| `voluptuous` | **$0.83** | $1.76 | $1.42 | 2.1 / 1.7 | 148 of 148 |
| `tinydb` | **$0.61** | $1.13 | $0.90 | 1.9 / 1.5 | 201 of 201 |
| `wcwidth` | **$0.38** | $0.61 | $0.46 | 1.6 / 1.2 | 38 of 38 |
| `simpy` | **$0.75** | $1.08 | $0.85 | 1.4 / 1.1 | 137 of 137 |
| `deprecated` | **$0.28** | $0.39 | $0.28 | 1.4 / 1.0 | 169 of 176 |
| **all six** | **$3.06** | $5.51 | $4.32 | 1.8 / 1.4 | 908 of 915 |

Costs are the mean of three runs. desk-agent took about 30% longer. Both models have very likely seen
these popular libraries in training. [The setup and every run](RESULTS.md).

Our own tasks:

![Chart: price of our own tasks](charts/own-tasks.svg)

| task | desk-agent | plain Claude Code | times cheaper | how well |
|---|---:|---:|---:|---|
| a small feature with tests | **$0.10** | $0.20 | 2.0 | both passed all tests |
| four small bugs in a 297-file project, total | **$0.66** | $1.76 | 2.7 | both passed every check |
| two new features in the same project | **$0.83** | $2.46 | 3.0 | both passed 32 of 32 checks |

The two-feature task was run more often: desk-agent cost $0.82 to $1.19 in six runs, plain Claude
Code $2.06 and $2.46 in two.

This table has plain Claude Code at subscription prices. With an API key the gap on the small feature
is about 1.5 times, and the $2.06 two-feature run would be $1.62. The $1.76 and $2.46 figures were not
worked out again.

**Read these with care.** The samples are small, and most numbers in this table are one run. The agent
was also improved while we were looking at some of the tasks, which flatters it, and it has changed
since. The 297-file project is private, so those two rows cannot be rerun by others.

### Long work: 17 stages

Three programs from [SlopCodeBench](https://github.com/gabeorlanski/scb-problems), each built in
stages on the code of the stage before. Plain Claude Code keeps one chat from stage to stage.

![Chart: price and final tests passed over 17 stages](charts/long-work.svg)

| run | desk-agent | plain | final tests, of 566: desk-agent / plain | minutes: desk-agent / plain |
|---|---:|---:|---|---|
| 1, earlier version | $6.39 | $7.78 | 537 / 532 | 31 / 36 |
| 2, earlier version | $7.79 | $7.72 | 533 / 533 | 38 / 36 |
| 4, newest version | **$5.03** | not rerun | 528 / - | 27 / - |

The newest version cost about 35% less than the plain runs made before it (25% with an API key) and
passed 4 to 5 fewer final tests. It ran once, not side by side, and was improved while we were
looking at these programs. Earlier versions ranged from 1% dearer to 18% cheaper (16% dearer to 6%
cheaper with an API key). Run 3 is left out: a fault in our script stopped the agent from running
its checks. We used our own script, so these numbers cannot be compared with the SlopCodeBench
leaderboard.

On 13 of the stages we also gave plain a new chat for every stage. That was not cheaper:

![Chart: price and tests passed with one chat or a new chat for each stage](charts/long-chat.svg)

| 13 stages | price | tests passed after each stage, of 1,305 |
|---|---:|---:|
| desk-agent | **$3.74** | 1,209 |
| plain, one chat (mean of two runs) | $5.90 | 1,215 |
| plain, new chat each stage | $7.35 | 1,228 |

### Lookups in documents: use a plain model

Two sets of ten questions about made-up records kept in files on disk. This is not web search.

![Chart: correct answers, cost and time on document questions](charts/lookups.svg)

| | desk-agent | plain, Haiku | plain, Sonnet | plain, Opus |
|---|---|---|---|---|
| first set: correct | 10/10 | 10/10 | 10/10 | 10/10 |
| cost, five-minute cache | $0.58 | **$0.03** | $0.53 | $1.12 |
| median time a question | 32 s | 13 s | 14 s | 15 s |
| second set, harder: correct | 10/10 | 9/10 | 10/10, twice | not run |
| cost, five-minute cache | $1.14 | **$0.06** | $0.82 and $0.89 | not run |
| median time a question | 56 s | 22 s | 20 s and 22 s | not run |

desk-agent is the wrong tool for this: at the five-minute cache price both cheaper models cost less,
and both were two to three times as fast. [Details](RESULTS.md#lookups-in-documents-use-a-plain-model).

Details of every test are in [RESULTS.md](RESULTS.md). desk-agent is not cheaper at everything, and the
chat you start it from costs something too.

## Start here

You need Python 3.10 or newer and, for the tested setup, the Claude Code command line tool. No
Python packages to install.

1. Sign in once from a terminal: type `claude`, then `/login`. **The desktop app's sign-in is not
   enough**, because a program started from a chat cannot use it.
2. In this folder, run `python install.py`. It asks where you will use it and which two models, then
   says what is missing, if anything.
3. In your project, type:
   `/desk-agent the total at the bottom of the report is wrong, find out why and fix it`
4. It may ask you a question first. Afterwards you can say "show me the changes" or "undo it".

There is also `/desk-chat`: type it once in a chat set to Haiku, and that chat hands every job to
the agent.

To remove it: `python install.py --remove --harness claude` (or `codex`, `opencode`, `terminal`).

### From a terminal

```
python agent.py "task" --root path/to/project
python agent.py "task" --root path/to/project --test "python -m unittest"
python agent.py --root path/to/project --diff
python agent.py --root path/to/project --undo
```

`--session NAME` carries what it wrote down to the next task, `--max-cost` sets a limit in dollars,
`--plan` makes it show a plan first. `python agent.py --help` lists the rest.

### Several tasks at once

New. Tried with real models on a toy project only: two pairs of tasks, one pair adding to the same
file, merged and passed the tests.

```
python agent.py "add dark mode" --root path/to/project --parallel
python agent.py "fix the login bug" --root path/to/project --parallel
python agent.py --merge --root path/to/project --test "python -m unittest"
```

- A `--parallel` task works in its own copy of the project, under `~/.desk-agent/copies/`
  (`DESK_AGENT_COPIES` changes where). The project does not change until you merge.
- **`--merge`** puts finished tasks into the project, oldest first, or one with `--job ID`. Changes to
  different lines of a file are combined. If two changed the same or neighbouring lines, nothing of
  the later task is merged and it says which file. Where both only added lines at the same place,
  both are kept and it asks you to look at that file. `--diff` shows a task before the merge, `--undo`
  takes it back after, `--discard --job ID` throws it away unmerged.
- **Warnings:** a task is told when a file it is looking at has been changed by another one, so it
  keeps its edits small. It is a note, not a lock: nobody waits and nobody is blocked.
- A merge that succeeds can still be wrong: one task renames a function, another adds a call to the old
  name. Give `--test` with `--merge`.
- The copy has no `.git`, no `node_modules`, virtual environments or build folders, and no linked
  folders, so tests that need them fail there. Other files are copied, `.env` too. A package installed
  in editable mode (`pip install -e`) still points at the project, not the copy. Changes made by
  commands stay in the copy. Projects over 20,000 files or 500 MB are not copied.
- It saves time, not money: each task costs what it costs alone.

## Before you run it

- **It changes your files without asking.** The originals of edited files are copied to
  `.quotegate/backup/` in your project first. Use git as well.
- **It is not a sandbox.** In a terminal, each command is shown and runs only if you type `y`. A
  command you allow runs as you, and may run code the agent has just written.
- **`--test "COMMAND"` runs that command without asking**, as often as the agent wants, on code it
  has just changed. Started from a chat, this is the only command it can run.
- **Commands do not get your keys.** Environment variables that look like keys, tokens or passwords
  (by their name, or an address with a password in it) are left out of every command the agent runs.
  If your tests need one, name it in `DESK_AGENT_KEEP`, for example `DESK_AGENT_KEEP=SECRET_KEY`.
  This hides variables only: a command can still read your files.
- **Parts of your files are sent to the services you choose.** Files named like secrets are skipped:
  `.env`, `*.key` and `*.pem`; data, settings and scripts with `secret`, `password` or `credential`
  in the name; and code files named just that, such as `secrets.py`. Other code is read, so a secret
  written inside it is sent, for example in `db_password.py`. A search says which files it left out.
- With Claude Code, the conversation of a task, with the lines it read, is kept by Claude Code in your
  home folder (`~/.claude/projects/`) while the task runs, and removed when it ends. If the program is
  killed, a folder with `desk-talk` in its name stays there.
- It keeps its notes, job history and backups in `.quotegate/` inside your project. Add that folder
  to your `.gitignore`.
- There is no cost limit unless you give one. On a subscription it comes out of your usage limit.

## Choosing the models

Each model is written `SERVICE:MODEL`, using the model's name as that service spells it:

```
python install.py --harness codex --thinker codex:MODEL --searcher codex:MODEL
python install.py --harness opencode --thinker opencode:PROVIDER/MODEL --searcher ollama:MODEL
python install.py --harness terminal --thinker gemini:MODEL --searcher openrouter:MODEL
```

| SERVICE | What it uses | Tried for real |
| --- | --- | --- |
| `claude` | your Claude Code sign-in | yes |
| `codex` | your Codex sign-in | no |
| `opencode` | a model set up in opencode, written `provider/model` | no |
| `anthropic` | `ANTHROPIC_API_KEY` (needs `pip install anthropic`) | no |
| `openai` | `OPENAI_API_KEY` | no |
| `gemini` | `GEMINI_API_KEY` | no |
| `qwen` | `DASHSCOPE_API_KEY`; also give its address, `--thinker-url` | no |
| `deepseek` | `DEEPSEEK_API_KEY` | no |
| `openrouter` | `OPENROUTER_API_KEY` | no |
| `ollama`, `lmstudio` | a model on this computer, no key | no |
| `api` | any other OpenAI-compatible service: `--thinker-url`, and `--thinker-key-env NAME` if it needs a key | no |

The same options exist for the searcher (`--searcher-url` and so on). Keys stay in your environment
variables: the choice is saved in `models.json` beside the installed code, with the variable's name
only. It is never read from your project. To see the cost in dollars for a service that does not
report it, add `--thinker-price IN,OUT` and `--searcher-price IN,OUT` (per million tokens).

**For Codex**, a reasonable first pair, not yet tried: thinker `gpt-6.3-astra` (or `gpt-6.2-sol` if
your plan does not offer it), searcher `gpt-6-luna`. Model names change; check
[OpenAI's list](https://learn.chatgpt.com/docs/models). Codex adds its own instructions to every
call and can only be asked not to use tools, so it may cost more there.

A weaker thinker or searcher may do much worse, so try your pair on a small task first.

## Known limits

- Measured on small and medium Python programs, a few tasks in one project and single bug fixes in
  larger ones (SWE-bench). Long work in a large codebase and other languages are not measured.
- A cheaper model on its own costs less. On the same 58 bug fixes, plain Claude Code on Sonnet 5.6
  cost a third less than desk-agent at the five-minute cache price (17% less as run), and fixed 47
  against 53 ([details](RESULTS.md#the-same-58-with-plain-sonnet)).
- It has no web search: it works on files on your computer. For looking things up in documents you
  have there, use a plain model instead. On 20 questions over made-up records, plain Haiku answered
  19 for less than a tenth of desk-agent's cost, and plain Sonnet answered all 20, faster than
  desk-agent and cheaper at the five-minute cache price
  ([details](RESULTS.md#lookups-in-documents-use-a-plain-model)).
- It reads text source files up to 20 MB each. A file over 500 KB (usually data, a lock file or a
  bundle) gets few places in a search. Reading a big file the first time takes about a second per MB
  on a desktop PC; after an edit only the changed part is worked out again. Very long lines, as in
  minified code, do not fit in a search result.
- One task at a time in the project folder itself; more only with `--parallel`, which has had one
  small trial with real models.
- Apart from one 20-task benchmark run on Linux, only Windows has been used. The tests
  also run on macOS and Linux in GitHub Actions.
- Typing `/desk-agent` has been tried once, from the Claude Code command line on a toy project, not
  in the desktop app.

## Also in here

`quotegate.py` answers questions about a project and only shows claims backed by an exact quote
from a file (`python quotegate.py ask "question" --root path`). `loop.py` answers questions with the
same small-context idea as the agent. Both use Claude.

## Help test it

[CONTRIBUTING.md](CONTRIBUTING.md) says what we would like to know. [bench/](bench/README.md) has a
benchmark that puts the agent next to plain Claude Code or plain Codex on the same tasks.

`python -m unittest discover` runs the tests. They use stand-in models and cost nothing.

## License

[MIT](LICENSE).
