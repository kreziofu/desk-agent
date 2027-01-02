# What has been measured

Unless a table or section says otherwise, everything here ran with Claude Opus 5.6 (thinker, medium effort) and
Claude Haiku 5.5 (searcher) through Claude Code, on Windows, in December 2026. Prices are what Claude Code reports, at API prices.
These are small samples: apart from the Commit0 tables, most numbers are one run.

**Which cache price.** All runs were on a claude.ai subscription, where plain Claude Code keeps its
cache for one hour. With an API key it
[keeps it for five minutes](https://code.claude.com/docs/en/prompt-caching), and storing text is then
cheaper: $5 instead of $8 per million tokens on Opus 5.6
([prices](https://platform.claude.com/docs/en/about-claude/pricing)). Plain's figures below are at the
one-hour price unless they say otherwise. The five-minute figures come from the token counts of the
same runs, not from new runs. desk-agent now uses the five-minute cache (see
[this comparison](#one-conversation-instead-of-fresh-calls)). In the runs made before that it stored
nothing, so those figures of its do not change.

## SWE-bench Verified: 58 real bug fixes

[SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified) takes real bug
reports from open-source Python projects. A fix counts when the tests that came with the real one pass
and the old tests still do. Neither side sees those tests or the real fix.

**Which tasks.** All tasks on pure-Python projects that the benchmark marks as taking over an hour
(41), and a fixed random sample of 30 marked 15 minutes to an hour. Of these 71, 58 could be checked on
our computer: the new tests fail without the real fix and pass with it, and at least 80% of the old
tests run. The other 13 are left out.

**How.** Each side got the issue text in its own copy of the project without its git history. Both
could run only Python commands. Plain Claude Code ran as `claude -p --safe-mode` on Opus 5.6, medium
effort, with Read, Edit, Write, Grep, Glob and Bash. desk-agent was this version, with Opus 5.6 medium
and Haiku 5.5. One run each.

![Chart: bugs fixed, price and median time on all 58, desk-agent against plain Claude Code](charts/swe-bench.svg)

| | desk-agent | plain Claude Code |
|---|---:|---:|
| fixed | 53 of 58 | 52 of 58 |
| price, plain keeping its cache for one hour | $15.73 | $32.17 |
| price, both keeping it for five minutes | $15.73 | $25.66 |
| time, all tasks added up | 312 min | 384 min |
| time, median task | 208 s | 205 s |
| Opus calls (desk-agent) and turns (plain) | 184 | 1,087 |
| text sent to Opus, in tokens | 3.8 million | 20.7 million |

- Only desk-agent fixed `xarray-6938`, `django-12325` and `django-13212`; only plain fixed
  `sympy-20438` and `django-14011`.
- desk-agent was cheaper on 54 of the 58 tasks at the five-minute price. The median task cost it 65% of
  what it cost plain.
- Haiku's share of desk-agent's price is $0.51. How much it matters that the searcher is cheap was
  tested afterwards on six of these tasks: see below.
- Plain had 155 commands refused by the permission rules, desk-agent 11. That probably cost plain
  something. On the 6 tasks where plain had none refused, the price ratio was about the same.
- The five-minute price only changes what storing text costs. It assumes plain's cache would not have
  expired between two turns.
- Run on Windows, not in the official containers, so the scores cannot be compared with published
  ones. The models may have seen these bugs and their fixes in training.
- Times were measured with one to three tasks running at once.
- [bench/swebench.py](bench/swebench.py) is a cleaned copy of the script that ran this. See
  [how to run it](bench/README.md#swe-bench-verified-real-bug-fixes).

### Six of them again: Opus as searcher, and plain Sonnet

Six of the 58 tasks, picked at random, run two more ways: desk-agent with Opus 5.6 medium in the
searcher's place, and plain Claude Code on Sonnet 5.6 medium.

![Chart: bugs fixed, price and time on six tasks](charts/swe-bench-six.svg)

| six tasks | fixed | price | time |
|---|---:|---:|---:|
| desk-agent, Haiku searching | 5 of 6 | $1.77 | 48 min |
| desk-agent, Opus searching | 5 of 6 | $2.55 | 26 min |
| plain Claude Code, Opus | 5 of 6 | $2.84 | 44 min |
| plain Claude Code, Sonnet | 4 of 6 | $1.37 | 46 min |

- Plain is priced here with a five-minute cache. With one hour it was $3.65 on Opus and $1.71 on Sonnet.
- **The cheap searcher matters.** With Opus searching, the agent cost 44% more. About three quarters of
  what it saved against plain Opus on these six went away.
- **Plain Sonnet cost less than desk-agent** and fixed one task fewer. The run on all 58 is below.
- One run each, so read small differences as noise. Four of the tasks run a second time with Haiku
  cost $0.82 against $0.88, and single tasks moved by about a quarter.
- The times say little: those four tasks took 16 minutes in one Haiku run and 33 in the other.

### The same 58 with plain Sonnet

Plain Claude Code on Sonnet 5.6 medium, run the same way on all 58, a day later and one task at a time.

| | desk-agent | plain, Opus | plain, Sonnet |
|---|---:|---:|---:|
| fixed, of 58 | 53 | 52 | 47 |
| fixed, of the 33 marked over an hour | 29 | 28 | 25 |
| price of 57 tasks, five-minute cache | $14.48 | $24.04 | $9.63 |
| price of 57 tasks, plain keeping its cache for one hour | $14.48 | $30.20 | $12.00 |
| time, median task | 208 s | 205 s | 102 s |

- **Sonnet cost less:** a third less than desk-agent at the five-minute price, cheaper on 51 of the 57
  tasks, and 17% less at the price it ran with. It was also about twice as fast on the median task.
- **desk-agent fixed more:** six tasks Sonnet did not (`django-12325`, `django-15252`, `xarray-6938`,
  `pylint-8898`, `sympy-14248`, `sympy-17630`), and Sonnet fixed none that desk-agent missed.
- For each fixed bug, at the five-minute price, Sonnet cost $0.21 and desk-agent $0.28.
- One Sonnet run hit the one-hour limit after making a change that passed. It counts as fixed, but no
  price was recorded, so that task is left out of the prices for all three.
- Sonnet had 109 commands refused by the permission rules, which may have raised its price. On the 13
  tasks with none refused it cost about half as much as desk-agent.
- One run each.

### The same 58 with Sonnet as the thinker

desk-agent again, with Sonnet 5.6 medium as the thinker in place of Opus and Haiku 5.5 still
searching. Same version of the agent as in the first run, one task at a time, one run each.

![Chart: bugs fixed, price and median time for desk-agent and plain Claude Code, each with Opus and with Sonnet](charts/swe-bench-sonnet.svg)

| | desk-agent, Opus | desk-agent, Sonnet | plain, Opus | plain, Sonnet |
|---|---:|---:|---:|---:|
| fixed, of 58 | 53 | 44 | 52 | 47 |
| price of 57 tasks, five-minute cache | $14.48 | $7.12 | $24.04 | $9.63 |
| time, median task | 208 s | 138 s | 205 s | 102 s |
| time, all tasks added up | 312 min | 223 min | 384 min | 336 min |

- **Fewer fixed than plain Sonnet:** 44 against 47. Only this setup fixed `xarray-6938`, `pylint-8898`, `sympy-17630`;
  only plain Sonnet fixed `django-10554`, `django-13212`, `django-16560`, `sphinx-9229`, `sphinx-9602`, `sympy-13852`.
- **Cheaper than plain Sonnet:** 26% less in total at the five-minute price, and cheaper on
  42 of the 57 tasks.
- **Slower on a typical task:** median 138 s against 102 s. The totals point the other way because a few
  plain Sonnet tasks ran very long, one of them into the one-hour limit. The first run, with Opus, had
  one to three tasks running at once.
- **Against Opus as the thinker:** 49% of the price, 9 fewer fixed, and it fixed nothing that Opus missed.
- The Sonnet thinker needed more calls than Opus, 299 against 184, and was sent 6.5 million tokens
  against 3.8 million.
- On the six tasks that plain Sonnet passed and this setup failed, plain Sonnet's saved fixes were
  graded again the same day and still passed.
- One run each, so a difference of three fixes could be noise.

<details>
<summary>All 58 tasks, each setup</summary>

✓ fixed, ✗ not fixed, then price (five-minute cache) and time. A dash means no price was recorded.

| task | desk-agent, Opus | desk-agent, Sonnet | plain, Opus | plain, Sonnet |
|---|---|---|---|---|
| `django-10554` | ✓ $0.39, 258 s | ✗ $0.09, 130 s | ✓ $0.39, 123 s | ✓ $0.27, 2213 s |
| `django-10973` | ✓ $0.12, 152 s | ✓ $0.06, 104 s | ✓ $0.17, 61 s | ✓ $0.05, 33 s |
| `django-11848` | ✓ $0.08, 137 s | ✓ $0.04, 93 s | ✓ $0.14, 55 s | ✓ $0.07, 47 s |
| `django-11885` | ✓ $0.21, 233 s | ✓ $0.13, 158 s | ✓ $0.33, 206 s | ✓ $0.13, 223 s |
| `django-12262` | ✓ $0.09, 85 s | ✓ $0.05, 102 s | ✓ $0.11, 48 s | ✓ $0.06, 50 s |
| `django-12325` | ✓ $0.18, 255 s | ✗ $0.06, 129 s | ✗ $0.19, 225 s | ✗ $0.05, 48 s |
| `django-13128` | ✓ $0.19, 119 s | ✓ $0.11, 121 s | ✓ $0.36, 197 s | ✓ $0.07, 64 s |
| `django-13212` | ✓ $0.36, 249 s | ✗ $0.13, 162 s | ✗ $0.48, 272 s | ✓ $0.11, 160 s |
| `django-13344` | ✓ $0.24, 269 s | ✓ $0.11, 316 s | ✓ $0.46, 204 s | ✓ $0.13, 225 s |
| `django-13837` | ✓ $0.13, 162 s | ✓ $0.07, 119 s | ✓ $0.33, 680 s | ✓ $0.14, 82 s |
| `django-13925` | ✓ $0.11, 135 s | ✓ $0.05, 95 s | ✓ $0.13, 125 s | ✓ $0.07, 43 s |
| `django-14007` | ✓ $0.13, 191 s | ✓ $0.08, 121 s | ✓ $0.21, 112 s | ✓ $0.08, 50 s |
| `django-14011` | ✗ $0.37, 602 s | ✗ $0.16, 199 s | ✓ $0.71, 1051 s | ✗ $0.25, 267 s |
| `django-14053` | ✓ $0.17, 142 s | ✓ $0.07, 125 s | ✓ $0.36, 157 s | ✓ $0.07, 61 s |
| `django-14631` | ✓ $0.14, 195 s | ✓ $0.08, 202 s | ✓ $0.29, 223 s | ✓ $0.11, 139 s |
| `django-14672` | ✓ $0.14, 116 s | ✓ $0.07, 94 s | ✓ $0.13, 60 s | ✓ $0.03, 23 s |
| `django-15128` | ✓ $0.42, 574 s | ✓ $0.20, 193 s | ✓ $0.44, 179 s | ✓ $0.28, 2147 s |
| `django-15161` | ✓ $0.22, 239 s | ✓ $0.16, 185 s | ✓ $0.37, 180 s | ✓ $0.16, 88 s |
| `django-15252` | ✓ $0.46, 676 s | ✗ $0.08, 124 s | ✓ $0.47, 690 s | ✗ $0.16, 492 s |
| `django-15268` | ✓ $0.16, 188 s | ✓ $0.11, 156 s | ✓ $0.36, 120 s | ✓ $0.13, 79 s |
| `django-15503` | ✓ $0.18, 221 s | ✓ $0.08, 137 s | ✓ $0.27, 87 s | ✓ $0.07, 37 s |
| `django-15629` | ✓ $0.43, 317 s | ✓ $0.26, 244 s | ✓ $0.87, 252 s | ✓ $0.39, 203 s |
| `django-15957` | ✓ $0.55, 338 s | ✓ $0.24, 189 s | ✓ $0.76, 241 s | ✓ $0.46, 187 s |
| `django-16263` | ✗ $0.41, 379 s | ✗ $0.21, 202 s | ✗ $0.99, 994 s | ✗ $0.33, 127 s |
| `django-16560` | ✓ $0.36, 383 s | ✗ $0.19, 211 s | ✓ $0.40, 173 s | ✓ $0.24, 112 s |
| `django-16631` | ✓ $0.23, 322 s | ✓ $0.07, 139 s | ✓ $0.27, 240 s | ✓ $0.12, 98 s |
| `django-16661` | ✓ $0.14, 301 s | ✓ $0.08, 182 s | ✓ $0.11, 127 s | ✓ $0.06, 157 s |
| `django-16901` | ✓ $0.07, 110 s | ✓ $0.07, 109 s | ✓ $0.17, 73 s | ✓ $0.11, 63 s |
| `django-17084` | ✓ $0.11, 159 s | ✓ $0.08, 117 s | ✓ $0.34, 152 s | ✓ $0.10, 54 s |
| `xarray-6599` | ✓ $0.13, 90 s | ✓ $0.08, 93 s | ✓ $0.29, 161 s | ✓ $0.18, 104 s |
| `xarray-6938` | ✓ $0.12, 132 s | ✓ $0.06, 93 s | ✗ $0.21, 125 s | ✗ $0.16, 494 s |
| `xarray-6992` | ✗ $0.24, 106 s | ✗ $0.06, 79 s | ✗ $0.37, 251 s | ✗ $0.10, 84 s |
| `xarray-7393` | ✓ $0.17, 164 s | ✓ $0.08, 110 s | ✓ $0.34, 416 s | ✓ $0.08, 87 s |
| `pylint-8898` | ✓ $0.11, 131 s | ✓ $0.06, 99 s | ✓ $0.37, 395 s | ✗ $0.22, 308 s |
| `pytest-5787` | ✓ $0.23, 267 s | ✓ $0.13, 337 s | ✓ $0.37, 497 s | ✓ $0.21, 317 s |
| `pytest-6197` | ✓ $0.46, 1456 s | ✓ $0.14, 238 s | ✓ $0.64, 1538 s | ✓ $0.17, 1103 s |
| `pytest-7236` | ✓ $0.09, 65 s | ✓ $0.08, 137 s | ✓ $0.21, 87 s | ✓ $0.09, 77 s |
| `pytest-7490` | ✓ $0.18, 88 s | ✓ $0.07, 51 s | ✓ $0.21, 90 s | ✓ $0.06, 54 s |
| `sphinx-7590` | ✓ $0.26, 195 s | ✓ $0.11, 106 s | ✓ $0.38, 151 s | ✓ $0.12, 82 s |
| `sphinx-7757` | ✓ $0.13, 73 s | ✓ $0.06, 62 s | ✓ $0.13, 44 s | ✓ $0.07, 32 s |
| `sphinx-8056` | ✓ $0.17, 103 s | ✓ $0.07, 76 s | ✓ $0.29, 62 s | ✓ $0.11, 51 s |
| `sphinx-8548` | ✓ $0.50, 363 s | ✓ $0.20, 146 s | ✓ $0.93, 330 s | ✓ $0.38, 143 s |
| `sphinx-8593` | ✓ $0.10, 111 s | ✓ $0.06, 69 s | ✓ $0.21, 101 s | ✓ $0.10, 63 s |
| `sphinx-9229` | ✓ $0.21, 128 s | ✗ $0.18, 152 s | ✓ $0.56, 206 s | ✓ $0.12, 74 s |
| `sphinx-9461` | ✓ $0.55, 250 s | ✓ $0.28, 205 s | ✓ $0.96, 1044 s | ✓ $0.24, 126 s |
| `sphinx-9602` | ✓ $0.37, 180 s | ✗ $0.09, 79 s | ✓ $0.44, 214 s | ✓ $0.21, 92 s |
| `sympy-12489` | ✓ $0.37, 333 s | ✓ $0.26, 296 s | ✓ $0.49, 421 s | ✓ $0.21, 232 s |
| `sympy-13091` | ✓ $1.25, 1230 s | ✓ $0.68, 2015 s | ✓ $1.62, 2263 s | ✓ -, 3600 s |
| `sympy-13852` | ✓ $0.35, 425 s | ✗ $0.18, 477 s | ✓ $0.59, 1019 s | ✓ $0.21, 195 s |
| `sympy-13878` | ✓ $0.76, 792 s | ✓ $0.44, 1205 s | ✓ $1.12, 335 s | ✓ $0.65, 1293 s |
| `sympy-14248` | ✓ $0.41, 297 s | ✗ $0.20, 245 s | ✓ $0.89, 233 s | ✗ $0.39, 190 s |
| `sympy-14531` | ✓ $0.51, 1223 s | ✓ $0.34, 661 s | ✓ $0.70, 1654 s | ✓ $0.40, 881 s |
| `sympy-15349` | ✓ $0.09, 133 s | ✓ $0.05, 88 s | ✓ $0.08, 73 s | ✓ $0.08, 740 s |
| `sympy-16597` | ✓ $0.42, 1994 s | ✓ $0.19, 1137 s | ✓ $1.37, 1730 s | ✓ $0.24, 1587 s |
| `sympy-17630` | ✓ $0.23, 248 s | ✓ $0.15, 181 s | ✓ $0.35, 358 s | ✗ $0.18, 99 s |
| `sympy-18199` | ✗ $0.08, 139 s | ✗ $0.06, 132 s | ✗ $0.10, 107 s | ✗ $0.08, 90 s |
| `sympy-20438` | ✗ $0.33, 338 s | ✗ $0.18, 205 s | ✓ $0.66, 1692 s | ✗ $0.20, 306 s |
| `sympy-21379` | ✓ $0.12, 185 s | ✓ $0.07, 143 s | ✓ $0.18, 159 s | ✓ $0.07, 81 s |

</details>

### Twenty again, on Linux

A second run in January 2027, on a Linux cloud machine, with `bench/swebench.py`: the first 20 tasks
in the script's order that pass its check there. desk-agent was the version at commit `5c80334`.
Plain Claude Code was Opus 5.6 as before. Both sides ran at the same time, two tasks each. 19 of the
20 are among the 58 above. One run each.

![Chart: bugs fixed, price and median time on 20 tasks run again on Linux](charts/swe-bench-linux.svg)

| 20 tasks | desk-agent | plain Claude Code |
|---|---:|---:|
| fixed | 17 | 19 |
| price, plain keeping its cache for one hour | $7.26 | $14.40 |
| price, both keeping it for five minutes | $7.26 | $11.37 |
| time, all tasks added up | 128 min | 153 min |
| time, median task | 124 s | 123 s |

- **Plain fixed two more:** `sympy-20438` and `sphinx-8548`. desk-agent fixed nothing that plain missed.
- On the 19 tasks that are also in the first run, desk-agent fixed 17 then and 16 here, plain 18 both
  times. `sphinx-8548`, which desk-agent missed here, it fixed then.
- **Price:** about 1.6 times less at the five-minute price, 2.0 times less than plain cost as run.
- **One change against the first run:** plain's task text got a paragraph saying which commands run:
  only those that start with `python`, how to read and edit files, and where to put a scratch script.
  It had 4 commands refused. desk-agent's text was not changed, and it had 38 refused, 29 of them
  on two SymPy tasks that it still fixed. The first run had 155 for plain and 11 for desk-agent.
- Afterwards `bench/swebench.py` got a paragraph for both sides on which commands run. With it, and a
  slightly newer desk-agent, `sphinx-8548` was run three more times and fixed all three, with no
  command refused. The table keeps the run above.
- The two runs share almost all their tasks, so do not add them up.
- Three tasks failed the check on this machine before any model saw them: `pylint-4551`,
  `sphinx-11510` and `xarray-3993`.

<details>
<summary>All 20 tasks</summary>

✓ fixed, ✗ not fixed, then price (five-minute cache) and time.

| task | desk-agent | plain Claude Code |
|---|---|---|
| `django-10554` | ✓ $0.41, 143 s | ✓ $0.67, 956 s |
| `django-11138` | ✓ $0.41, 169 s | ✓ $0.51, 131 s |
| `django-13837` | ✓ $0.12, 53 s | ✓ $0.22, 173 s |
| `django-14007` | ✓ $0.14, 71 s | ✓ $0.21, 48 s |
| `django-15161` | ✓ $0.17, 100 s | ✓ $0.47, 115 s |
| `django-15252` | ✓ $0.37, 279 s | ✓ $0.46, 212 s |
| `django-15503` | ✓ $0.15, 63 s | ✓ $0.20, 35 s |
| `django-16560` | ✓ $0.36, 148 s | ✓ $0.50, 91 s |
| `django-16661` | ✓ $0.12, 105 s | ✓ $0.14, 73 s |
| `django-17084` | ✓ $0.13, 72 s | ✓ $0.18, 41 s |
| `pytest-6197` | ✓ $0.26, 215 s | ✓ $0.34, 583 s |
| `sphinx-8548` | ✗ $0.49, 169 s | ✓ $0.92, 248 s |
| `sphinx-8593` | ✓ $0.08, 45 s | ✓ $0.25, 85 s |
| `sympy-13091` | ✓ $2.10, 2233 s | ✓ $1.97, 2326 s |
| `sympy-14531` | ✓ $0.33, 223 s | ✓ $0.82, 949 s |
| `sympy-15349` | ✓ $0.06, 44 s | ✓ $0.16, 25 s |
| `sympy-16597` | ✓ $0.90, 2941 s | ✓ $2.24, 2070 s |
| `sympy-20438` | ✗ $0.33, 463 s | ✓ $0.60, 833 s |
| `xarray-6599` | ✓ $0.18, 59 s | ✓ $0.21, 94 s |
| `xarray-6992` | ✗ $0.14, 87 s | ✗ $0.30, 68 s |

</details>

## Commit0: six public libraries, three runs each

[Commit0](https://github.com/commit-0/commit0) takes real Python libraries, empties the bodies of
their functions and asks for them to be written again. The library's own tests say how well it went.
Each side got a fresh copy of the `commit0_combined` branch without its git history, so without the
original code, and the same prompt:

> This is the Python library NAME. The bodies of many of its functions have been removed (they are
> `pass` or empty). Implement them so that the library works as its documentation and tests describe.
> Do not change the tests or the test settings. Run the tests with: `python -m pytest TESTS -q -o
> addopts= -p no:cacheprovider` . Do not install packages.

Scored: how many of the tests that the original library passes here also pass with the written code,
with the original tests put back. Plain Claude Code ran as `claude -p --safe-mode` on Opus 5.6, medium
effort, with Read, Edit, Write, Grep, Glob and Bash; only Python commands were allowed for both sides.

![Chart: price per run on six libraries](charts/commit0.svg)

| library (commit) | desk-agent, three runs | plain Claude Code, three runs | tests passed, every run |
|---|---|---|---|
| `cachetools` (a0a7e2b) | $0.19, $0.20, $0.26 | $0.61, $0.50, $0.53 | 215 of 215 |
| `deprecated` (b7e2114) | $0.34, $0.24, $0.26 | $0.37, $0.43, $0.36 | 169 of 176 |
| `simpy` (2549671) | $0.71, $0.84, $0.69 | $1.10, $0.87, $1.26 | 137 of 137 |
| `tinydb` (ed761a7) | $0.58, $0.63, $0.61 | $1.10, $0.99, $1.31 | 201 of 201 |
| `voluptuous` (d98e0a0) | $0.93, $0.79, $0.77 | $1.81, $1.74, $1.72 | 148 of 148 |
| `wcwidth` (0d00541) | $0.49, $0.27, $0.39 | $0.61, $0.67, $0.54 | 38 of 38 |
| **all six, per run** | **$3.24, $2.96, $2.99** | **$5.61, $5.20, $5.73** | **908 of 915** |

The same runs at the five-minute price, means of three:

| library | desk-agent | plain, one hour | plain, five minutes | times cheaper |
|---|---:|---:|---:|---:|
| `cachetools` | $0.22 | $0.55 | $0.40 | 1.9 |
| `deprecated` | $0.28 | $0.39 | $0.28 | 1.0 |
| `simpy` | $0.75 | $1.08 | $0.85 | 1.1 |
| `tinydb` | $0.61 | $1.13 | $0.90 | 1.5 |
| `voluptuous` | $0.83 | $1.76 | $1.42 | 1.7 |
| `wcwidth` | $0.38 | $0.61 | $0.46 | 1.2 |
| **all six** | $3.06 | $5.51 | $4.32 | 1.4 |

- Both sides passed exactly the same number of tests on every library in every run. The seven
  `deprecated` tests that both miss pass with the original code.
- desk-agent was slower: 51 minutes for its eighteen runs against 39.
- Plain Claude Code had 1 to 6 commands per run refused by the permission rules, desk-agent at most
  one. That probably cost the plain side something.
- These are popular libraries, so both models have very likely seen the original code in training.
  This measures the cost of writing it again, not of solving something new.
- One test of `simpy` that fails at random is left out of the score.
- The six were chosen before the first run, all are shown, and the agent's code was not changed for
  them.

## Long work: 17 stages, three programs

Three problems from [SlopCodeBench](https://github.com/gabeorlanski/scb-problems) (`xjq`,
`cfgpipe`, `textdrop`). Each is built in stages; every stage adds requirements to the program from
the stages before. After each stage the tests of all stages so far are run. Neither side sees them.

Plain is Claude Code with Opus, one chat resumed from stage to stage. The agent is `agent.py` with
`--session`. We ran them with our own script on our own machine, so **these numbers cannot be
compared with the SlopCodeBench leaderboard**.

![Chart: price and final tests passed over 17 stages](charts/long-work.svg)

| run | agent | plain | final tests: agent / plain (of 566) | minutes: agent / plain |
|---|---|---|---|---|
| 1, earlier version | $6.39 | $7.78 | 537 / 532 | 31 / 36 |
| 2, earlier version | $7.79 | $7.72 | 533 / 533 | 38 / 36 |
| 4, newest version | $5.03 | (not rerun) | 528 / - | 27 / - |

(Run 3 is left out: a fault in our script stopped the agent from running its checks.)

So the newest agent cost about 35% less than the plain runs recorded before it, and passed 4 to 5
fewer final tests. Counting the tests after every stage: 1,730 of 1,846 against 1,739 and 1,740.

At the five-minute price the two plain runs would be about $6.80 and $6.73. The newest agent is then
about 25% cheaper, and runs 1 and 2 go from 6% cheaper to 16% dearer.

**What this does not show.** The newest version was run once, and against plain runs made earlier,
not side by side. The agent was also improved while we were looking at these three problems, so
they flatter it.

### Subagents: tried, and not added

We tried letting the thinker start subagents (`--subagents`, on the branch
[`claude/subagents`](https://github.com/kreziofu/desk-agent/tree/claude/subagents), not in this
version), and ran the 5 stages of `xjq` four ways, on Linux, once each. "Forced" added one sentence
to every stage's task, for both sides: "You must use subagents for this stage: give the
implementation to at least one subagent (you choose its model), then check its work yourself."

| | agent | agent, forced | plain | plain, forced |
|---|---|---|---|---|
| final tests (of 167) | 160 | 160 | 160 | 161 |
| tests after every stage (of 459) | 437 | 440 | 437 | 441 |
| price | $1.18 | $1.44 | $1.64 | $3.32 |
| minutes | 7 | 9 | 7 | 21 |

- With `--subagents` and no forcing, the thinker never started one: $1.18 and 160 of 167, as without
  the flag.
- Forced, each side used one subagent in every stage. The agent chose Sonnet four times and Haiku
  once, plain chose Sonnet every time.
- The agent paid 22% more and plain about twice as much. With one run, differences of 1 to 4 tests
  are probably noise.

One small program does not tell what happens on much larger work.

### Is it only the long chat that is expensive?

We also ran plain with a new chat for every stage, on 13 of the stages:

![Chart: price and tests passed with one chat or a new chat for each stage](charts/long-chat.svg)

| | price | tests after every stage (of 1,305) |
|---|---|---|
| plain, new chat each stage | $7.35 | 1,228 |
| plain, one chat (two runs) | $5.87, $5.93 | 1,215 |
| agent | $3.74 | 1,209 |

Starting fresh was not cheaper: each new chat has to read the project again.

### Pauses

The runs above were back to back, so plain's chat stayed in the service's cache. With more than an
hour between stages the history has to be paid for again. We have not measured a whole run that
way; one resume after the cache had expired rewrote 109,382 tokens ($0.88).

With an API key that happens after five minutes instead of an hour. The five-minute figures in this
file count no such pause, so a user who stops to read or think would pay plain more than they show.

## Single tasks

![Chart: price of single tasks](charts/single-tasks.svg)

| task | agent | plain | note |
|---|---|---|---|
| a small feature with tests | $0.10 | $0.20 | both passed all tests |
| four small planted bugs in a 297-file project | $0.05, $0.08, $0.13, $0.40 | $0.26, $0.50, $0.43, $0.58 | both passed all 5 checks of each |
| two new features in the same project | $0.82 to $1.19 (six runs) | $2.06, $2.46 (two runs) | side by side once at $0.83 and $2.46, both 32 of 32 |

The limits of these:

- The agent was fixed using the two-feature task: before that it ran out of its cost limit on it. So
  that task is not an independent test. In the first run made after the fix, both passed the same
  behaviour checks and the agent missed one document.
- A later prompt change made the four small bugs cheaper still ($0.27 in total, mean of three runs),
  but it was chosen by looking at two of them, so the table has the figures from before it.
- The 297-file project is private.
- Plain Claude Code had a few commands refused by the test's permission rules (1 to 6 a task), which
  may have added turns.
- At the five-minute price, plain's $0.20 in the first task would be $0.15 and the $2.06 run would be
  $1.62. Its other figures in this table were not worked out again.

### The four small bugs again, before and after the unreleased changes

The version before the changes and the one after them ran side by side on fresh copies. Three rounds
were planned; the cost limit stopped them after 11 runs before and 10 after. All 21 passed all 5
checks. In the 10 pairs where both ran:

![Chart: price of the four small bugs before and after](charts/four-bugs-again.svg)

| bug | pairs | before | after |
|---|---|---|---|
| 1 | 3 | $0.21 | $0.23 |
| 2 | 3 | $0.34 | $0.32 |
| 3 | 2 | $0.30 | $0.18 |
| 4 | 2 | $0.32 | $0.59 |
| all | 10 | $1.17 | $1.32 |

So the changes did not make these tasks cheaper: 13% dearer in total, and with so few runs that can
be chance. The extra cost is all in bug 4. There Haiku's first search came back empty in both runs
after the changes, so Opus read whole files. Repeating only that search for two of the bugs, 10 times
with each version, gave one empty answer for each bug with each version. So it was not new. In 3 of
those 4 Haiku had named the right lines but left the folder out of the path, and the program threw
them away. That is fixed now: the same 3 answers give their lines. The four tasks were not run again
with that fix, so its effect on cost is not measured.

### One conversation instead of fresh calls

The thinker used to get a fresh call for every step, and on tasks whose files do not fit on its desk it
read some of them again. Now the steps are one conversation that uses the five-minute cache. Both
versions ran at the same time on fresh copies; the hidden tests are the same for both:

![Chart: price before and after one conversation](charts/one-conversation.svg)

| task | before: cost, steps | after: cost, steps | hidden tests, before / after |
|---|---|---|---|
| two new features, run 1 | $0.74, 4 | $0.65, 4 | all / all |
| two new features, run 2 | $1.08, 7 | $0.72, 3 | all / all |
| `simpy` | $0.96, 7 | $0.67, 5 | 136 / 137 of 137 |
| `voluptuous` | $0.91, 6 | $0.76, 4 | 148 / 148 of 148 |
| `cachetools` | $0.21, 2 | $0.23, 2 | 215 / 215 of 215 |
| **all** | **$3.90, 26** | **$3.02, 18** | |

That is 22% cheaper and 17% faster in total, and project text read a second time fell from about 27,800
to 6,400 characters.

The limits: one run each, or two. Short tasks get slightly dearer, because storing text costs a quarter
more than sending it. Against the three earlier runs of `simpy` ($0.69 to $0.84) and `voluptuous`
($0.77 to $0.93) the gain is smaller than in this table. None of the ten runs in the table was long enough to be started afresh.
Two of the runs after the change (feature run 1 and `simpy`) had half as much room for new lines in one
message as the version that is here now.

### The task's own words in messages

One sentence was added to the thinker's instructions: error messages, output and names use the words
of the task. We wrote three small tasks for it (a rota, an account book, a package list), each with
five kinds of error that the task names, and fixed the expected words before running anything. Two
runs of each, before and after:

![Chart: errors worded as the task words them, right results and price, before and after](charts/task-words.svg)

| | before | after |
|---|---|---|
| errors called what the task calls them | 13 of 30 | 30 of 30 |
| right result or refusal | 36 of 36 | 36 of 36 |
| price of the six runs | $0.40 | $0.41 |

**It did not help on the long task that gave us the idea.** We ran `cfgpipe` (six stages) once with
each version. All stages together, of 752 tests: 682 with the last release, 674 with the unreleased
changes, 680 with this sentence as well. Prices: $1.62, $1.54, $1.55. One run each cannot separate
these numbers. Several of its tests look for a word that the task uses only at a later stage, when
the message already exists.

## Questions instead of changes

On 15 linked questions about a project (`loop.py --strict --session`, the same idea without
editing): 15 correct for $0.81, against 15 correct for $1.15 from plain Opus in one chat and 14
correct for $0.03 from plain Haiku. We had set the bar at 70% of plain Opus's price before the run;
it came in at 70.1%. At the five-minute price plain Opus would be about $0.88, which puts the agent at
about 92% of it.

![Chart: correct answers and price for 15 questions](charts/questions.svg)

| 15 questions | desk-agent | plain, Opus | plain, Haiku |
|---|---:|---:|---:|
| correct | 15 | 15 | 14 |
| price as run | $0.81 | $1.15 | $0.03 |

## Lookups in documents: use a plain model

Two sets of ten questions about the made-up records of a small water cooperative, all Markdown files,
so that no model could know the answers beforehand. The second set is messier: rules that changed
partway through the year, a temporary exception, a false instrument reading, a replaced hour meter, an
invoice paid twice, counts across many files (226 files, 781 KB; the first had 306 files, 409 KB).
"Plain" is Claude Code at medium effort searching the files itself.

These were searches through files on disk, **not web searches**. desk-agent has no web search, and
nothing here says how it or the plain models would do on the web.

![Chart: correct answers, cost and time on document questions](charts/lookups.svg)

| | desk-agent | plain, Haiku 5.5 | plain, Sonnet 5.6 | plain, Opus 5.6 |
|---|---|---|---|---|
| First set: correct | 10/10 | 10/10 | 10/10 | 10/10 |
| cost, five-minute cache | $0.58 | $0.03 | $0.53 | $1.12 |
| cost as run | $0.58 | $0.04 | $0.73 | $1.60 |
| median time a question | 32 s | 13 s | 14 s | 15 s |
| Second set: correct | 10/10 | 9/10 | 10/10, twice | not run |
| cost, five-minute cache | $1.14 | $0.06 | $0.82 and $0.89 | not run |
| cost as run | $1.14 | $0.08 | $1.11 and $1.19 | not run |
| median time a question | 56 s | 22 s | 20 s and 22 s | not run |

- **Haiku cost far less than anything else** and missed one question of 20: asked which pumps were
  overdue for service, it named one of the four.
- **Sonnet got every question right,** in all three of its runs.
- **Both were two to three times as fast as desk-agent.**
- **Sonnet against desk-agent on cost:** at the five-minute price Sonnet cost 8% less on the first set,
  and 29% and 22% less in its two runs on the second. As run on a subscription, where plain Claude Code
  uses the one-hour cache, desk-agent was cheaper on the first set and about the same on the second.
- We wrote both the records and the questions. Each ran once, except Sonnet on the second set. In the
  first set three right answers were at first marked wrong for their wording; we widened the patterns
  and regraded the saved answers.
- Not tested: Opus handing the searching to Sonnet sub-agents. The records and the script for these two
  sets are not in this repository.

## Not measured

Other models, other services, macOS, use of the agent on Linux beyond one benchmark run, long work in large codebases, languages other than
Python to any serious extent. [bench/](bench/README.md) is there to change that. It is the public version of the
script behind the first table, not the identical one. The SWE-bench
script has been run with real models; the other has only been run with stand-in models.
