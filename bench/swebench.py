"""The desk agent against plain Claude Code on real bug fixes from SWE-bench Verified.

Each side gets the issue text and its own copy of the project without git history, and may run only
Python. A fix counts when the tests that came with the real one pass and the old tests still do.
See README.md in this folder first: this runs code written by a model on your computer.

    python bench/swebench.py fetch
    python bench/swebench.py setup --parallel 3
    python bench/swebench.py run --name main
    python bench/swebench.py report --name main

The environment versions and the reading of test logs follow the SWE-bench harness
(https://github.com/SWE-bench/SWE-bench), MIT License, Copyright (c) 2023 Carlos E Jimenez,
John Yang, Alexander Wettig, Shunyu Yao, Kexin Pei, Ofir Press, Karthik R Narasimhan.
"""
import argparse
import io
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATA = HERE / "data" / "swebench"  # what is downloaded or built; git ignores it
ROWS, REPOS, ENVS = DATA / "verified.json", DATA / "repos", DATA / "envs"
RESULTS = HERE / "results" / "swebench"
WORK = Path(tempfile.gettempdir()) / "desk-agent-swebench"  # away from the file with the solutions
WINDOWS = os.name == "nt"

THINKER, SEARCHER = "claude-opus-5-6", "claude-haiku-5-5"
PROJECTS = {"django": "django/django", "sympy": "sympy/sympy", "sphinx": "sphinx-doc/sphinx",
            "pytest": "pytest-dev/pytest", "pylint": "pylint-dev/pylint", "xarray": "pydata/xarray"}
HARD = ("1-4 hours", ">4 hours")
MEDIUM = 30  # tasks of "15 min - 1 hour", a fixed random sample
TEST_SECONDS, SIDE_SECONDS = 1500, 3600
# dollars per million tokens that a one-hour cache write costs over a five-minute one, December 2026
WRITE_SAVING = {"claude-opus-5-6": 3.0, "claude-sonnet-5-6": 1.5}
lock = threading.Lock()


class Outage(Exception):
    """A side could not run at all. Nothing is recorded."""


def load(path, empty):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(value, indent=1), encoding="utf-8")
    partial.replace(path)


def listed(value):
    return json.loads(value) if isinstance(value, str) else value


def say(text):
    print(f"{time.strftime('%H:%M')} {text}", flush=True)


def stopped():
    return (RESULTS / "stop").exists()


def run(command, cwd=None, env=None, seconds=900):
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=seconds)
    return done.returncode, done.stdout + done.stderr


def must(command, **more):
    code, out = run(command, **more)
    if code:
        raise RuntimeError(f"{' '.join(map(str, command))[:300]}\n{out[-1500:]}")
    return out


def remove(folder):
    """rmtree that also takes the read-only files git makes."""
    def writable(function, path, _):
        os.chmod(path, 0o700)
        function(path)
    if folder.exists():
        shutil.rmtree(folder, onexc=writable)


# ---- the tasks ----

def name_of(inst):
    return inst["repo"].split("/")[1]


def rows():
    if not ROWS.exists():
        sys.exit("No task list yet. Run: python bench/swebench.py fetch")
    return {r["instance_id"]: r for r in json.loads(ROWS.read_text(encoding="utf-8"))}


def fetch():
    """The SWE-bench Verified rows from Hugging Face, and the six repositories (about 800 MB)."""
    if not ROWS.exists():
        found = []
        for offset in range(0, 500, 100):
            url = ("https://datasets-server.huggingface.co/rows?dataset=princeton-nlp%2FSWE-bench_Verified"
                   f"&config=default&split=test&offset={offset}&length=100")
            request = urllib.request.Request(url, headers={"User-Agent": "benchmark-client"})
            with urllib.request.urlopen(request, timeout=120) as answer:
                found += [one["row"] for one in json.load(answer)["rows"]]
            time.sleep(1)
        save(ROWS, found)
        print(f"{len(found)} tasks listed in {ROWS}")
    for name, repo in PROJECTS.items():
        target = REPOS / f"{name}.git"
        if not target.exists():
            print(f"cloning {repo}", flush=True)
            partial = REPOS / f"{name}.partial"
            remove(partial)
            subprocess.run(["git", "clone", "-q", "--bare", f"https://github.com/{repo}.git", partial], check=True)
            partial.replace(target)


def pick(data):
    """All tasks of the six pure-Python projects marked as over an hour, and a fixed random sample of
    the ones marked 15 minutes to an hour. Decided before any run."""
    pure = [r for r in data.values() if name_of(r) in PROJECTS]
    hard = sorted(r["instance_id"] for r in pure if r["difficulty"] in HARD)
    medium = sorted(r["instance_id"] for r in pure if r["difficulty"] == "15 min - 1 hour")
    chosen = hard + random.Random(2026).sample(medium, MEDIUM)
    random.Random(7).shuffle(chosen)  # so that any beginning of the run is a fair sample
    return chosen


# ---- environments ----

def version_tuple(inst):
    return tuple(int(n) for n in re.findall(r"\d+", inst["version"])[:2])


def python_for(inst):
    repo, v = name_of(inst), version_tuple(inst)
    if repo == "django":
        return "3.8" if v <= (4, 0) else "3.9" if v < (5, 0) else "3.11"
    if repo == "xarray":
        return "3.10"
    if repo == "sphinx" and v >= (8, 0):
        return "3.10"
    return "3.9"


def env_name(inst):
    return f"{name_of(inst)}-{inst['version']}"


def venv_python(inst):
    return ENVS / env_name(inst) / ("Scripts/python.exe" if WINDOWS else "bin/python")


def uv(*args, version=None):
    env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(DATA / "python"), "UV_CACHE_DIR": str(DATA / "cache"),
           "UV_PYTHON_PREFERENCE": "only-managed"}
    if version:  # a copy without git history cannot tell its own version
        env["SETUPTOOLS_SCM_PRETEND_VERSION"] = version
    must([sys.executable, "-m", "uv", *args], env=env, seconds=1500)


def make_env(inst, base):
    """One environment per project version, with its dependencies but without the project itself:
    every run imports the project from its own folder through PYTHONPATH."""
    target = ENVS / env_name(inst)
    ready = target / "ready"
    if ready.exists():
        return
    remove(target)
    uv("venv", "--python", python_for(inst), target)
    repo, v = name_of(inst), version_tuple(inst)
    source = DATA / "build" / env_name(inst)  # a throwaway copy: building must not touch the base
    remove(source)
    shutil.copytree(base, source, ignore=shutil.ignore_patterns(".git"))
    package, wanted, own = None, [], True
    if repo == "django":
        package = "Django"
        wanted = [str(source), "Jinja2", "PyYAML", "Pillow", "docutils", "bcrypt", "argon2-cffi", "tblib",
                  "sqlparse", "pytz", "setuptools"]
    elif repo == "sympy":
        own, wanted = False, ["mpmath==1.3.0"]
    elif repo == "sphinx":
        package = "Sphinx"
        wanted = [f"{source}[test]", "setuptools<70"]
        if v < (5, 0):
            wanted += ["jinja2<3.0", "markupsafe<=2.0.1", "alabaster>=0.7,<0.7.12", "pytest<8",
                       "sphinxcontrib-applehelp<=1.0.4", "sphinxcontrib-devhelp<=1.0.2",
                       "sphinxcontrib-qthelp<=1.0.3", "sphinxcontrib-htmlhelp<=2.0.1",
                       "sphinxcontrib-serializinghtml<=1.1.5", "sphinxcontrib-jsmath",
                       "docutils<0.18" if v < (4, 0) else "docutils<0.19"]
    elif repo == "pytest":
        package = "pytest"
        wanted = [str(source), "hypothesis", "mock", "nose", "requests", "xmlschema", "pygments"]
    elif repo == "pylint":
        package = "pylint"
        wanted = [str(source), "pytest<7" if v < (2, 10) else "pytest<8", "pytest-benchmark",
                  "pytest-timeout", "gitpython", "setuptools<70"]
    elif repo == "xarray":
        own = False
        wanted = ["numpy==1.23.0", "packaging==23.1", "pandas==1.5.3", "pytest==7.4.0",
                  "python-dateutil==2.8.2", "pytz==2023.3", "six==1.16.0", "scipy==1.11.1",
                  "setuptools==68.0.0", "dask==2022.8.1"]
    python, version = venv_python(inst), inst["version"] + ".0"
    uv("pip", "install", "--python", python, *wanted, version=version)
    if own:
        uv("pip", "uninstall", "--python", python, package, version=version)
    remove(source)
    ready.write_text("\n".join(wanted), encoding="utf-8")


# ---- folders ----

def git(folder, *args, **more):
    return must(["git", "--no-optional-locks", "-C", folder, "-c", "core.autocrlf=false",
                 "-c", "core.safecrlf=false", "-c", "user.name=bench", "-c", "user.email=bench@localhost",
                 *args], **more)


def base_folder(inst):
    """The project as it was before the fix, with one commit and no other history."""
    base = WORK / inst["instance_id"] / "base"
    mark = base / ".git" / "bench-ready"
    # a clean-up of the temp folder can take some of the files and leave the mark
    if mark.exists() and not git(base, "status", "--porcelain").strip():
        return base
    remove(base)
    base.mkdir(parents=True)
    packed = subprocess.run(["git", "-C", REPOS / f"{name_of(inst)}.git", "-c", "core.autocrlf=false",
                             "-c", "core.eol=lf", "archive", "--format=tar", inst["base_commit"]],
                            capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
        tar.extractall(base, members=[m for m in tar.getmembers() if m.isfile() or m.isdir()], filter="data")
    if name_of(inst) == "pytest" and (base / "src" / "_pytest").is_dir():  # written by a build otherwise
        (base / "src" / "_pytest" / "_version.py").write_text(f'version = "{inst["version"]}.0"\n',
                                                              encoding="utf-8")
    must(["git", "init", "-q", base])
    git(base, "config", "core.autocrlf", "false")
    git(base, "add", "-A", "-f", seconds=1500)
    git(base, "commit", "-q", "-m", "base", seconds=900)
    mark.write_text("")
    return base


def fresh(inst, label):
    base = base_folder(inst)
    target = WORK / inst["instance_id"] / label
    try:
        remove(target)
    except OSError:  # a program left over from a stopped run still sits in it
        target = target.with_name(f"{label}-{int(time.time())}")
    shutil.copytree(base, target)
    return target


def patched_files(patch):
    return sorted(set(re.findall(r"^diff --git a/(\S+) b/\S+", patch, re.M)))


def apply(folder, patch, exclude=()):
    if not patch.strip():
        return
    options = [f"--exclude={name}" for name in exclude]
    subprocess.run(["git", "-C", folder, "apply", "--whitespace=nowarn", *options, "-"],
                   input=patch.encode("utf-8", errors="surrogateescape"), check=True, capture_output=True)


def diff_of(folder):
    """What a side changed, new files included."""
    git(folder, "add", "-A", "--", ".", ":(exclude,glob)**/.quotegate/**", ":(exclude,glob)**/__pycache__/**",
        ":(exclude,glob)**/*.pyc", seconds=900)
    done = subprocess.run(["git", "-C", folder, "diff", "--cached", "--binary", "--no-renames", "HEAD"],
                          capture_output=True, check=True)
    return done.stdout.decode("utf-8", errors="surrogateescape")


# ---- tests ----

def env_for(inst, folder, temp=None):
    env = dict(os.environ)
    for name in ("VIRTUAL_ENV", "PYTHONHOME"):
        env.pop(name, None)
    roots = [str(folder / "src")] if (folder / "src").is_dir() and name_of(inst) in ("pytest", "pylint") else []
    env.update(PATH=str(venv_python(inst).parent) + os.pathsep + env.get("PATH", ""),
               PYTHONPATH=os.pathsep.join(roots + [str(folder)]), PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    if temp:
        env["SPHINX_TEST_TEMPDIR"] = str(temp)
    return env


def test_files(inst):
    repo, changed = name_of(inst), patched_files(inst["test_patch"])
    if repo == "django":
        labels = set()
        for path in changed:
            if path.startswith("tests/") and path.endswith(".py"):
                parts = path[len("tests/"):-3].split("/")
                labels.add(".".join(parts[:-1] or parts))
        return sorted(labels)
    if repo == "sympy":
        return [p for p in changed if re.search(r"(^|/)test_[^/]*\.py$", p)]
    named = {t.split("::")[0] for key in ("FAIL_TO_PASS", "PASS_TO_PASS") for t in listed(inst[key]) if "::" in t}
    return sorted(named) or [p for p in changed if p.endswith(".py")]


def test_command(inst, folder, targets):
    python = str(venv_python(inst))
    if name_of(inst) == "django":
        return [python, "tests/runtests.py", "--settings=test_sqlite", "--parallel", "1", "--verbosity", "2",
                *targets]
    targets = [t for t in targets if (folder / t).exists()]
    if name_of(inst) == "sympy":
        return [python, "bin/test", "-C", "--verbose", *targets]
    return [python, "-m", "pytest", "-rA", "--tb=short", "-p", "no:cacheprovider", *targets]


def statuses(inst, log):
    repo, found = name_of(inst), {}
    log = re.sub(r"\x1b\[[0-9;]*m", "", log).replace("\r", "")
    if repo == "django":
        previous = None
        for line in log.split("\n"):
            line = line.strip()
            if " ... " in line:
                previous = line.split(" ... ")[0]
            for ending, status in ((" ... ok", "PASSED"), (" ... OK", "PASSED"), (" ...  OK", "PASSED"),
                                   (" ... FAIL", "FAILED"), (" ... ERROR", "ERROR")):
                if line.endswith(ending):
                    found[line[:-len(ending)]] = status
            if " ... skipped" in line:
                found[line.split(" ... skipped")[0]] = "SKIPPED"
            if line.startswith(("FAIL:", "ERROR:")):
                found[line.split(":", 1)[1].strip()] = "FAILED"
            elif line.startswith("ok") and previous is not None:
                found[previous] = "PASSED"
        for pattern in (r"^(.*?)\s\.\.\.\sTesting against Django installed in (?s:.*?) silenced\)\.\nok$",
                        r"^(.*?)\s\.\.\.\sInternal Server Error: /.*/\nok$",
                        r"^(.*?)\s\.\.\.\sSystem check identified no issues \(0 silenced\)\nok$"):
            for match in re.finditer(pattern, log, re.M):
                found[match.group(1)] = "PASSED"
    elif repo == "sympy":
        for match in re.findall(r"(_*) (.*)\.py:(.*) (_*)", log):
            found[f"{match[1]}.py:{match[2]}"] = "FAILED"
        for line in log.split("\n"):
            line = line.strip()
            if line.startswith("test_"):
                for ending, status in ((" E", "ERROR"), (" F", "FAILED"), (" ok", "PASSED")):
                    if line.endswith(ending):
                        found[line.split()[0]] = status
    else:
        for line in log.split("\n"):
            word = line.split(" ", 1)[0]
            if word in ("PASSED", "FAILED", "ERROR", "XFAIL", "SKIPPED", "XPASS") and " " in line:
                rest = line.split(" ", 1)[1].strip()
                if word in ("FAILED", "ERROR", "XFAIL"):
                    rest = rest.split(" - ", 1)[0]
                if word == "XFAIL" and " " in rest and "::" in rest.split(" ")[0] and "[" not in rest:
                    rest = rest.split(" ")[0]
                found[rest] = word
    return found


def run_tests(inst, folder, log_path):
    """{test name: status} after the hidden tests of this task, in this folder."""
    targets = test_files(inst)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        try:
            _, out = run(test_command(inst, folder, targets), cwd=folder, env=env_for(inst, folder, temp),
                         seconds=TEST_SECONDS)
        except subprocess.TimeoutExpired:
            out = "(the tests ran too long and were stopped)"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(out, encoding="utf-8", errors="replace")
    return statuses(inst, out)


GOOD = ("PASSED", "XFAIL")


def validate(inst):
    """The unfixed code must fail the new tests and the official fix must pass them, on this computer."""
    wanted, keep = listed(inst["FAIL_TO_PASS"]), listed(inst["PASS_TO_PASS"])
    logs = RESULTS / "setup-logs" / inst["instance_id"]
    before = fresh(inst, "check")
    apply(before, inst["test_patch"])
    unfixed = run_tests(inst, before, logs / "unfixed.txt")
    apply(before, inst["patch"])
    fixed = run_tests(inst, before, logs / "fixed.txt")
    shutil.rmtree(before, ignore_errors=True)
    missing = [t for t in wanted if fixed.get(t) not in GOOD]
    kept = [t for t in keep if fixed.get(t) in GOOD]
    reason = None
    if missing:
        reason = f"the official fix does not pass {len(missing)} of {len(wanted)} new tests here"
    elif all(unfixed.get(t) in GOOD for t in wanted):
        reason = "the new tests pass without the fix"
    elif keep and len(kept) < len(keep) * 0.8:
        reason = f"only {len(kept)} of {len(keep)} old tests run here"
    return {"ok": reason is None, "reason": reason, "new": len(wanted), "old": len(keep), "old_kept": kept}


def setup(args):
    """Build the environments and keep the tasks where the official fix passes on this computer."""
    data = rows()
    path = RESULTS / "valid.json"
    valid = load(path, {})
    chosen = args.only.split(",") if args.only else pick(data)
    todo = [i for i in chosen if not valid.get(i, {}).get("ok")][: args.limit or None]
    envs = {}  # one lock for each environment, so that two tasks do not build it at once

    def check(one):
        if stopped():
            return
        inst = data[one]
        try:
            base = base_folder(inst)
            with lock:
                building = envs.setdefault(env_name(inst), threading.Lock())
            with building:
                make_env(inst, base)
            result = validate(inst)
        except Exception as error:
            result = {"ok": False, "reason": f"setup: {type(error).__name__}: {str(error)[-700:]}"}
        with lock:
            valid[one] = result
            save(path, valid)
        say(f"{one}: " + (f"OK, {len(result['old_kept'])} old tests" if result["ok"] else result["reason"]))

    with ThreadPoolExecutor(args.parallel) as pool:
        list(pool.map(check, todo))
    print(f"usable: {sum(v['ok'] for v in valid.values())} of {len(valid)}")


# ---- the two sides ----

def prompt(inst):
    hint = {"django": "python tests/runtests.py --settings=test_sqlite --parallel 1 <app label>",
            "sympy": "python bin/test <path of a test file>"}.get(
        name_of(inst), "python -m pytest -p no:cacheprovider <path of a test file>")
    system = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    return (f"You are fixing an issue in the {name_of(inst)} project; its source is in this folder. It runs on "
            f"Python {python_for(inst)} on {system}, and `python` is already set up with what it needs, so do not "
            f"install packages. Tests run with: {hint}\n"
            "Only commands that start with `python` or `python3` run: no shell loops, `cd` or other programs. "
            "Several test files can go into one command. Read and edit files with your own tools, and put a "
            "scratch script in this folder and delete it when done.\nChange the project's source so that the issue below is "
            "solved and existing behaviour keeps working. Nobody can answer questions.\n\nISSUE:\n"
            + inst["problem_statement"])


def plain(inst, folder, env, out, models):
    command = [shutil.which("claude"), "-p", "--model", models["plain"], "--effort", "medium", "--safe-mode",
               "--strict-mcp-config", "--disable-slash-commands", "--tools", "Read,Edit,Write,Grep,Glob,Bash",
               "--allowedTools", "Read", "Grep", "Glob", "Bash(python:*)", "Bash(python3:*)",
               "--disallowedTools", "Bash(python -m pip:*)", "--permission-mode", "acceptEdits",
               "--output-format", "json"]
    try:
        done = subprocess.run(command, input=prompt(inst), cwd=folder, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=SIDE_SECONDS)
    except subprocess.TimeoutExpired:
        return {"cost": None, "error": "ran past the time limit"}
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise Outage(f"plain gave no result: {done.stderr[-300:]}{done.stdout[-300:]}") from None
    if data.get("is_error") or data.get("subtype") != "success":
        raise Outage(f"plain: {data.get('subtype')}: {str(data.get('result'))[:300]}")
    return {"cost": data.get("total_cost_usd", 0), "turns": data.get("num_turns"), "usage": data.get("usage"),
            "models": data.get("modelUsage", {}), "api_seconds": (data.get("duration_api_ms") or 0) / 1000,
            "refused": [str(d.get("tool_input"))[:200] for d in data.get("permission_denials", [])],
            "report": str(data.get("result"))[-1500:]}


def desk(inst, folder, env, out, models):
    out.unlink(missing_ok=True)
    spec = out.with_name("spec.json")
    save(spec, {"project": str(folder), "task": prompt(inst), "session": str(out.with_name("session.json")),
                "out": str(out), "searcher": models["searcher"], "thinker": models["thinker"]})
    error = None
    try:
        done = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "child", str(spec)],
                              cwd=out.parent, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=SIDE_SECONDS)
    except subprocess.TimeoutExpired:
        done, error = None, "ran past the time limit"
    result = load(out, None)
    if result is None:
        raise Outage(f"the desk agent gave no result: {done.stderr[-800:] if done else error}")
    if "call failed" in result.get("report", ""):
        raise Outage(result["report"][:400])
    calls = result["calls"]
    summed = {"cost": sum(c.get("cost", 0) for c in calls),
              "api_seconds": sum(c.get("api_ms", 0) for c in calls) / 1000, **result}
    if error:
        summed["error"] = error
    return summed


def child(spec_file):
    """One run of the desk agent, in its own process so that its environment is the task's."""
    spec = json.loads(Path(spec_file).read_text(encoding="utf-8"))
    sys.path[:0] = [str(REPO), str(HERE)]  # -I leaves them out
    import agent
    import benchmark
    import loop
    import people
    import quotegate as q
    import scout
    calls, refused, report = [], [], ["(not finished)"]
    other = spec["searcher"] if spec["searcher"] != SEARCHER else None
    if other:
        # every place that names the searcher; a name of its own keeps the roles apart
        loop.WORKER_MODEL = scout.MODEL = q.SELECTOR_MODEL = "searcher-place"

    def keep():
        Path(spec["out"]).write_text(json.dumps(
            {"calls": calls, "refused": refused, "report": report[0]}, default=str), encoding="utf-8")

    def llm(model, system, prompt, tools="", cwd=None, effort="medium", **more):
        real = other if other and model == loop.WORKER_MODEL else model
        text, usage = q.call_claude(real, system, prompt, tools=tools, cwd=cwd, effort=effort, **more)
        calls.append(dict(usage, role="searcher" if model == loop.WORKER_MODEL else "thinker"))
        keep()
        return text, usage

    def confirm(command):
        ok = benchmark.allowed(command)
        if not ok:
            refused.append(command[:300])
        return ok

    job = people.Job.new(spec["project"], spec["task"], "benchmark", False, False, questions=False, reader=None)
    chat = q.Talk()
    try:
        result = agent.run(spec["project"], spec["task"], llm=llm, confirm=confirm, job=job, model=spec["thinker"],
                           session=loop.Memory(Path(spec["session"])), chat=chat)
        report[0] = str(result.get("report"))[-3000:]
    except Exception as error:  # recorded, so the money already spent is not lost
        report[0] = f"{type(error).__name__}: {error}"
    finally:
        chat.close()
        keep()


def grade(inst, folder_label, diff, logs, kept):
    target = fresh(inst, folder_label)
    hidden = patched_files(inst["test_patch"])
    try:
        apply(target, diff, exclude=hidden)
    except subprocess.CalledProcessError as error:
        return {"resolved": False, "why": f"the diff did not apply: {error.stderr[-300:]}"}
    apply(target, inst["test_patch"])
    after = run_tests(inst, target, logs)
    shutil.rmtree(target, ignore_errors=True)
    wanted = listed(inst["FAIL_TO_PASS"])
    new = sum(after.get(t) in GOOD for t in wanted)
    broken = [t for t in kept if after.get(t) not in GOOD]
    return {"resolved": new == len(wanted) and not broken, "new_passed": f"{new}/{len(wanted)}",
            "old_broken": len(broken), "broken": broken[:10]}


def one_side(inst, side, kept, out, models):
    """Run one side and grade it. Returns its record."""
    folder = fresh(inst, side)
    home = WORK / inst["instance_id"] / f"{side}-run"
    temp = home / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    start = time.time()
    runner = {"plain": plain, "agent": desk}[side]
    result = runner(inst, folder, env_for(inst, folder, temp), home / "out.json", models)
    result["seconds"] = round(time.time() - start)
    diff = diff_of(folder)
    logs = out / "logs" / inst["instance_id"]
    logs.mkdir(parents=True, exist_ok=True)
    (logs / f"{side}.diff").write_text(diff, encoding="utf-8", errors="surrogateescape", newline="")
    result["files"] = patched_files(diff)
    result.update(grade(inst, f"grade-{side}", diff, logs / f"{side}-tests.txt", kept))
    shutil.rmtree(folder, ignore_errors=True)
    return result


def run_all(args):
    sides = args.sides.split(",")
    if set(sides) - {"agent", "plain"}:
        sys.exit("--sides takes agent, plain or both")
    if "plain" in sides and not shutil.which("claude"):
        sys.exit("The claude command was not found")
    data, valid = rows(), load(RESULTS / "valid.json", {})
    chosen = args.only.split(",") if args.only else [i for i in pick(data) if valid.get(i, {}).get("ok")]
    unchecked = [i for i in chosen if not valid.get(i, {}).get("ok")]
    if unchecked or not chosen:
        sys.exit(f"Not checked on this computer, run setup first: {', '.join(unchecked) or 'all tasks'}")

    out = RESULTS / args.name
    models = {"thinker": args.thinker, "searcher": args.searcher, "plain": args.plain}
    before = load(out / "models.json", models)
    if before != models:
        sys.exit(f"--name {args.name} was run with {before}. Use another name for other models.")
    save(out / "models.json", models)
    path = out / "runs.json"
    runs = load(path, {})
    todo = [i for i in chosen if set(sides) - set(runs.get(i, {}))][: args.limit or None]
    print(f"{len(todo)} tasks to run", flush=True)

    def side_of(one, side):
        with lock:
            if side in runs.get(one, {}):
                return
        failures = 0
        while not stopped():
            try:
                result = one_side(data[one], side, valid[one]["old_kept"], out, models)
                break
            except Outage as error:  # no answer from the model: never counted as a failed fix
                limited = re.search(r"limit|429|overload|529", str(error), re.I)
                say(f"{one} {side}: outage {str(error)[:250]!r}")
            except Exception as error:
                say(f"{one} {side}: {type(error).__name__}: {str(error)[:500]!a}")
                return
            failures += not limited
            if failures >= 3:
                return
            for _ in range(90 if limited else 3):  # 15 minutes or 30 seconds
                if stopped():
                    return
                time.sleep(10)
        else:
            return
        with lock:
            runs.setdefault(one, {})[side] = result
            save(path, runs)
        cost = "?" if result["cost"] is None else f"${result['cost']:.2f}"
        say(f"{one} {side}: {'RESOLVED' if result['resolved'] else 'not resolved'} "
            f"(new {result.get('new_passed')}, broke {result.get('old_broken')}) {cost} {result['seconds']} s")

    def task(one):
        if stopped():
            return
        base_folder(data[one])  # once, before the sides copy it
        with ThreadPoolExecutor(len(sides)) as pool:
            list(pool.map(lambda side: side_of(one, side), sides))

    with ThreadPoolExecutor(args.parallel) as pool:
        list(pool.map(task, todo))
    print("stopped" if stopped() else "finished", flush=True)


def regrade(args):
    """Apply the saved diffs of a run again and run the tests. Calls no model."""
    data, valid = rows(), load(RESULTS / "valid.json", {})
    out = RESULTS / args.name
    runs = load(out / "runs.json", {})
    chosen = args.only.split(",") if args.only else list(runs)
    for one in chosen[: args.limit or None]:
        for side, old in runs.get(one, {}).items():
            logs = out / "logs" / one
            diff = (logs / f"{side}.diff").read_text(encoding="utf-8", errors="surrogateescape")
            new = grade(data[one], "regrade", diff, logs / f"{side}-regrade.txt", valid[one]["old_kept"])
            same = "same as before" if new["resolved"] == old["resolved"] else "DIFFERENT from before"
            say(f"{one} {side}: {'RESOLVED' if new['resolved'] else 'not resolved'}, {same}")


# ---- the report ----

def five_minute(result):
    """The price had the cache been kept for five minutes, as it is with an API key. A claude.ai
    subscription keeps it for one hour, where storing text costs more. None if it cannot be told."""
    cost = result["cost"]
    for model, used in result.get("models", {}).items():
        stored = used.get("cacheCreationEphemeral1hInputTokens", 0)
        if cost is None or not stored:
            continue
        saving = next((s for name, s in WRITE_SAVING.items() if model.startswith(name)), None)
        cost = None if saving is None else cost - stored * saving / 1e6
    return cost


def table(columns, difficulty):
    """columns: {title: {task: result}}. Only the tasks every column has are counted."""
    ids = sorted(set.intersection(*(set(c) for c in columns.values())))
    hard = [i for i in ids if difficulty[i] in HARD]
    out = [f"{len(ids)} tasks that every side ran, {len(hard)} of them marked as over an hour"]
    priced = [i for i in ids if all(five_minute(c[i]) is not None for c in columns.values())]
    if len(priced) < len(ids):
        out.append(f"prices are for the {len(priced)} tasks that have one on every side")
    out.append(f"{'':24}{'fixed':>6}{'hard':>6}{'price':>10}{'5-min':>10}{'median s':>10}{'all min':>9}")
    for title, runs in columns.items():
        out.append(f"{title:24}{sum(runs[i]['resolved'] for i in ids):6}{sum(runs[i]['resolved'] for i in hard):6}"
                   f"{sum(runs[i]['cost'] for i in priced):10.2f}{sum(five_minute(runs[i]) for i in priced):10.2f}"
                   f"{statistics.median(runs[i]['seconds'] for i in ids) if ids else 0:10.0f}"
                   f"{sum(runs[i]['seconds'] for i in ids) / 60:9.0f}")
    for title, runs in columns.items():
        alone = [i for i in ids if runs[i]["resolved"] and not any(
            other[i]["resolved"] for name, other in columns.items() if name != title)]
        out.append(f"only {title} fixed: {', '.join(alone) or 'none'}")
    return "\n".join(out)


def report(args):
    columns = {}
    for name in args.name.split(","):
        runs = load(RESULTS / name / "runs.json", {})
        for side in ("agent", "plain"):
            mine = {one: both[side] for one, both in runs.items() if side in both}
            if mine:
                columns[f"{name} {side}"] = mine
    if not columns:
        sys.exit("No results under that name")
    print(table(columns, {one: r["difficulty"] for one, r in rows().items()}))


def main():
    if sys.version_info < (3, 12):
        sys.exit("This benchmark needs Python 3.12 or newer (the agent itself needs 3.10)")
    if sys.argv[1:2] == ["child"]:
        return child(sys.argv[2])
    parser = argparse.ArgumentParser(description="desk-agent against plain Claude Code on SWE-bench Verified")
    parser.add_argument("what", choices=("fetch", "setup", "run", "grade", "report"))
    parser.add_argument("--name", default="main", help="of the run; report takes several, with commas")
    parser.add_argument("--sides", default="agent,plain")
    parser.add_argument("--thinker", default=THINKER)
    parser.add_argument("--searcher", default=SEARCHER)
    parser.add_argument("--plain", default=THINKER, help="the model of plain Claude Code")
    parser.add_argument("--only", help="task names, with commas")
    parser.add_argument("--limit", type=int, help="at most this many tasks")
    parser.add_argument("--parallel", type=int, default=1, help="tasks at once")
    args = parser.parse_args()
    commands = {"fetch": lambda _: fetch(), "setup": setup, "run": run_all, "grade": regrade, "report": report}
    commands[args.what](args)


if __name__ == "__main__":
    main()
