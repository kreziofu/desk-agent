"""quotegate: answer questions about a project, showing only claims backed by exact quotes.

Haiku picks which excerpts Opus sees. Opus starts fresh on every call and must
quote the files. Plain code checks every quote before you see it or it is saved.
Uses the `claude` CLI and its existing login. Standard library only.
"""
import argparse
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from collections import Counter, deque
from pathlib import Path

SELECTOR_MODEL = "claude-haiku-5-5"
ANSWER_MODEL = "claude-opus-5-6"
CHUNK_LINES = 60
CHUNK_OVERLAP = 8
BUDGET_CHARS = 40_000          # excerpt text per Opus call, about 10k tokens
MAX_FILE_BYTES = 20_000_000    # larger files are not read
BIG_FILE_BYTES = 500_000       # above this a file is mostly generated: it gets few places in a search,
END_NEAR = 24                  # and its pieces end where no line this near has a lower checksum
LONG_DIFF_LINES = 4000         # line_changes takes its shortcut above this
MIN_QUOTE_CHARS = 12
STATE_DIR = ".quotegate"
EXTENSIONS = {".c", ".cc", ".cpp", ".h", ".hpp", ".ino", ".py", ".js", ".ts", ".tsx", ".jsx",
              ".java", ".kt", ".go", ".rs", ".rb", ".cs", ".php", ".swift", ".md", ".txt",
              ".ini", ".toml", ".yaml", ".yml", ".json", ".html", ".css", ".sh", ".ps1", ".sql",
              ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte", ".astro", ".scss", ".sass", ".less",
              ".cxx", ".hh", ".hxx", ".m", ".mm", ".pyi", ".pyx", ".kts", ".gradle", ".groovy", ".scala",
              ".dart", ".lua", ".ex", ".exs", ".erl", ".hs", ".clj", ".ml", ".fs", ".vb", ".r", ".jl",
              ".pl", ".pm", ".zig", ".nim", ".sol", ".bash", ".zsh", ".bat", ".cmd", ".psm1", ".cmake",
              ".mk", ".proto", ".graphql", ".tf", ".xml", ".xaml", ".csproj", ".cfg", ".conf",
              ".properties", ".jsonc", ".rst", ".tex"}
FILE_NAMES = {"makefile", "gnumakefile", "dockerfile", "containerfile", "jenkinsfile", "procfile",
              "gemfile", "rakefile", "justfile", "vagrantfile", "go.mod", ".gitignore", ".dockerignore"}
SKIP_DIRS = {".git", ".pio", ".venv", "venv", "node_modules", "build", "dist",
             "__pycache__", ".claude", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
             ".gradle", ".next", ".nuxt", ".svelte-kit", ".dart_tool", ".terraform", STATE_DIR}
CACHE_MARK = "CACHEDIR.TAG"    # programs put this file in a folder that they can make again
SECRET_NAMES = re.compile(r"(^\.env)|secret|credential|password|\.pem$|\.key$", re.I)
# Code is often about passwords without holding one, so such a file is left out only if its whole name
# says that it holds them. Data, settings and scripts are left out for the word anywhere in the name.
SOURCE_EXTENSIONS = {
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".ino", ".m", ".mm", ".py", ".pyi", ".pyx",
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro", ".html",
    ".css", ".scss", ".sass", ".less", ".java", ".kt", ".scala", ".groovy", ".go", ".rs", ".rb", ".php",
    ".swift", ".cs", ".vb", ".fs", ".dart", ".lua", ".ex", ".exs", ".erl", ".hs", ".clj", ".ml", ".r",
    ".jl", ".pl", ".pm", ".zig", ".nim", ".sol"}
HOLDS_SECRETS = {"secret", "secrets", "credential", "credentials", "password", "passwords", "secretkey",
                 "secretkeys", "secretsettings", "localsecrets", "appsecrets", "clientsecret",
                 "clientsecrets"}     # without "_" and "-"
ENVIRONMENTS = {"local", "dev", "development", "staging", "prod", "production"}  # as in secrets.prod.ts

SELECTOR_SYSTEM = (
    "You choose which parts of a project another model will read to answer a question. "
    "You never answer the question and never state facts about the project. "
    "Reply with exactly one line: PICK: id, id, id  (at most 10 ids, most useful first). "
    "Ids are chunk numbers like 12 or saved cards like C3."
)

ANSWER_SYSTEM = """You answer a question about a project using ONLY the excerpts in this message. You have no other knowledge of the project.

Reply only with blocks in this exact format:

CLAIM: <one short fact that helps answer the question>
FILE: <path exactly as shown in the excerpt header>
QUOTE:
<<<
<lines copied character for character from that file's excerpt>
>>>

Rules:
- Every number and code identifier in a CLAIM must appear in its quote. Do not convert units or mention line numbers.
- A claim may have several FILE/QUOTE pairs.
- If the excerpts do not contain what is needed, add a line: NEED: <what is missing>
- If the question assumes something the excerpts contradict, say so in a CLAIM with the quote that shows it. If they neither show it nor contradict it, use NEED.
- Write nothing outside these blocks."""


# ---------------------------------------------------------------- project files

def decode(raw):
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def read_text(path):
    return decode(path.read_bytes())


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def line_changes(old, new):
    """difflib's opcodes between two lists of lines. Its exact matching takes minutes on a long file full of
    lines like "}", so a long file is matched only between its first and last changed line, and a long
    stretch there with difflib's shortcut: the result still turns old into new, at worst in bigger pieces."""
    if len(old) + len(new) <= LONG_DIFF_LINES:
        return difflib.SequenceMatcher(None, old, new, False).get_opcodes()
    short, head, tail = min(len(old), len(new)), 0, 0
    while head < short and old[head] == new[head]:
        head += 1
    while tail < short - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    a, b = old[head:len(old) - tail], new[head:len(new) - tail]
    middle = difflib.SequenceMatcher(None, a, b, len(a) + len(b) > LONG_DIFF_LINES).get_opcodes()
    return ([("equal", 0, head, 0, head)]
            + [(tag, i1 + head, i2 + head, j1 + head, j2 + head) for tag, i1, i2, j1, j2 in middle]
            + [("equal", len(old) - tail, len(old), len(new) - tail, len(new))])


def walk(root):
    """Every file below root, in path order, without going into the folders that are skipped."""
    found = []
    for folder, names, files in os.walk(root):
        if CACHE_MARK in files and Path(folder) != Path(root):
            names[:] = []
            continue
        built = {"target"} if "pom.xml" in files or "Cargo.toml" in files else set()
        names[:] = [name for name in names if name not in SKIP_DIRS | built]
        found += [Path(folder) / name for name in files]
    return sorted(found)


def is_text(path):
    """Whether a file is of a kind that is read, by its name."""
    return path.suffix.lower() in EXTENSIONS or path.name.lower() in FILE_NAMES


def is_secret(name):
    """Whether a file is left out, by its name, because it is likely to hold secrets."""
    path = Path(name.lower())
    if not SECRET_NAMES.search(path.name):
        return False
    if path.name.startswith(".env") or path.suffix not in SOURCE_EXTENSIONS:
        return True  # keys and certificates end up here too
    first, *rest = path.stem.lstrip("._").split(".")
    return first.replace("_", "").replace("-", "") in HOLDS_SECRETS and set(rest) <= ENVIRONMENTS


def project_files(root, hidden=None):
    """hidden: a list that gets the files of a readable kind left out for their names."""
    for path in walk(root):
        if not is_text(path) or not path.is_file():
            continue
        if is_secret(path.name):
            if hidden is not None:
                hidden.append(path.relative_to(root).as_posix())
            continue
        if path.stat().st_size <= MAX_FILE_BYTES:
            yield path.relative_to(root).as_posix(), path


DEFINITION = re.compile(
    r"^(?:#define\s+(\w+)|(?:struct|class|enum)\s+(\w+)|\s*def\s+(\w+)|"
    r"[A-Za-z_][\w\s\*:<>,&\[\]]*?\b(\w+)\s*\([^;]*$|#{1,4}\s+(.{3,60}))", re.M)


def cuts(lines, big=False):
    """Where the pieces of a file start and end, counted from 0.

    A file is cut every so many lines. In a big one that would move every piece below an added line,
    and each would have to be worked out again. There the lines themselves say where a piece ends, so
    a change moves only the ends near it.
    """
    step = CHUNK_LINES - CHUNK_OVERLAP
    if not big:
        return [(start, min(len(lines), start + CHUNK_LINES))
                for start in range(0, max(1, len(lines) - CHUNK_OVERLAP), step)]
    sums = [zlib.crc32("\n".join(lines[i:i + 3]).encode("utf-8")) for i in range(len(lines))]
    ends, low = [], deque()  # low: the lines of the window whose sum no later line is under
    for i in range(len(lines) + END_NEAR):
        if i < len(lines):
            while low and sums[low[-1]] > sums[i]:
                low.pop()
            low.append(i)
        middle = i - END_NEAR
        if middle >= 0:
            while low[0] < middle - END_NEAR:
                low.popleft()
            if low[0] == middle:
                ends.append(middle + 1)
    spans, start = [], 0
    for end in ends + [len(lines)]:
        while end - start > CHUNK_LINES + 10:  # no line said so for a long stretch
            spans.append((start, start + CHUNK_LINES + CHUNK_OVERLAP))
            start += CHUNK_LINES
        if end > start:
            spans.append((start, min(len(lines), end + CHUNK_OVERLAP)))
            start = end
    return spans


def chunk(rel, lines, start, end):
    """One piece of a file, without its number."""
    text = "\n".join(lines[start:end])
    names = [next(g for g in m.groups() if g) for m in DEFINITION.finditer(text)]
    return {"file": rel, "start": start + 1, "end": end, "text": text,
            "names": list(dict.fromkeys(names))[:8]}


def build_chunks(root):
    chunks = []
    for rel, path in project_files(root):
        lines = read_text(path).split("\n")
        big = {"big": True} if path.stat().st_size > BIG_FILE_BYTES else {}
        for start, end in cuts(lines, bool(big)):
            chunks.append(dict(chunk(rel, lines, start, end), id=len(chunks) + 1, **big))
    return chunks


def share(items, big_file, top):
    """The first `top` items, in their order. While others want the places, one big file gets a fifth
    of them at most (two at least). big_file(item) names the item's file if it is big, else None."""
    taken, over, count = [], [], Counter()
    for at, item in enumerate(items):
        if len(taken) == top:
            break
        name = big_file(item)
        if name is not None and count[name] >= max(2, top // 5):
            over.append((at, item))
            continue
        count[name] += 1
        taken.append((at, item))
    return [item for _, item in sorted(taken + over[:top - len(taken)], key=lambda pair: pair[0])]


def big_chunk(c):
    return c["file"] if c.get("big") else None


# ---------------------------------------------------------------- retrieval

def words(text):
    out = []
    for token in re.findall(r"[A-Za-z]+|\d+", text):
        parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|[A-Z]+|\d+", token)
        out += [p.lower() for p in parts if len(p) > 1]
    return out


def rank(chunks, query, top):
    """Plain BM25 keyword ranking."""
    docs = [Counter(words(c["file"] + "\n" + c["text"])) for c in chunks]
    if not docs:
        return []
    avg = sum(sum(d.values()) for d in docs) / len(docs)
    scores = [0.0] * len(docs)
    for term in set(words(query)):
        df = sum(1 for d in docs if term in d)
        if not df:
            continue
        idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
        for i, d in enumerate(docs):
            tf = d[term]
            scores[i] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * sum(d.values()) / avg))
    order = sorted(range(len(docs)), key=lambda i: -scores[i])
    return share((chunks[i] for i in order if scores[i] > 0), big_chunk, top)


def selector_prompt(question, chunks, cards, shown_ids):
    query = set(words(question))
    lines = [f"QUESTION: {question}", "", "ALL CHUNKS (id file:lines names):"]
    lines += [f"{c['id']} {c['file']}:{c['start']}-{c['end']} {', '.join(c['names'])}" for c in chunks]
    lines += ["", "KEYWORD MATCHES (id, then matching lines):"]
    for c in rank(chunks, question, 25):
        hits = sorted(c["text"].split("\n"), key=lambda l: -len(query & set(words(l))))[:2]
        lines.append(f"{c['id']}: " + " | ".join(h.strip()[:100] for h in hits))
    if cards:
        lines += ["", "SAVED CARDS:"] + [f"C{n} {c['claim']}" for n, c in enumerate(cards, 1)]
    if shown_ids:
        lines += ["", "ALREADY SHOWN (pick others): " + ", ".join(map(str, sorted(shown_ids)))]
    return "\n".join(lines)


def parse_picks(reply):
    match = re.search(r"PICK:(.*)", reply)
    return re.findall(r"C?\d+", match.group(1) if match else reply)[:10]


def take_within_budget(chunks, wanted_ids, budget):
    by_id = {c["id"]: c for c in chunks}
    chosen, used = [], 0
    for i in wanted_ids:
        c = by_id.get(i)
        if c and c not in chosen and used + len(c["text"]) <= budget:
            chosen.append(c)
            used += len(c["text"])
    return chosen


def to_excerpts(root, chosen):
    """Merge overlapping chunks so each excerpt is one continuous range of a file."""
    ranges = {}
    for c in chosen:
        ranges.setdefault(c["file"], []).append((c["start"], c["end"]))
    excerpts = []
    for rel, spans in ranges.items():
        lines = read_text(root / rel).split("\n")
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        excerpts += [{"file": rel, "start": s, "text": "\n".join(lines[s - 1:e])} for s, e in merged]
    return excerpts


def render(excerpts):
    return "\n\n".join(
        f"=== {e['file']} (from line {e['start']}) ===\n{e['text']}" for e in excerpts)


# ---------------------------------------------------------------- the gate

def parse_answer(reply):
    claims, needs = [], []
    for line in re.findall(r"^NEED:\s*(.+)$", reply, re.M):
        needs.append(line.strip())
    for block in re.split(r"^CLAIM:", reply, flags=re.M)[1:]:
        claim = block.split("\nFILE:")[0].split("\nNEED:")[0].strip()
        quotes = [{"file": f.strip(), "quote": q} for f, q in re.findall(
            r"^FILE:\s*(.+?)\s*\nQUOTE:\s*\n<<<\n(.*?)\n>>>", block, re.M | re.S)]
        claims.append({"claim": claim, "quotes": quotes})
    return claims, needs


def squash(text):
    return "\n".join(line.strip() for line in text.split("\n"))


def locate(quote, excerpts, filename):
    """Return the line where the quote starts in what the model was shown, or None."""
    needle = squash(quote).strip("\n")
    if len(re.sub(r"\s", "", needle)) < MIN_QUOTE_CHARS:
        return None
    for e in excerpts:
        if e["file"] != filename:
            continue
        haystack = squash(e["text"])
        at = haystack.find(needle)
        if at >= 0:
            return e["start"] + haystack[:at].count("\n")
    return None


def facts_in(claim):
    """Numbers and code identifiers: the parts of a claim that can be checked mechanically."""
    numbers = re.findall(r"(?<![\w.])\d+(?:\.\d+)?", claim)
    names = [t for t in re.findall(r"[A-Za-z_]\w*", claim)
             if "_" in t or re.search(r"[a-z][A-Z]", t)]
    return set(numbers), set(names)


def enclosing_name(line, excerpts, filename):
    """Name of the function around a line, if its header is in what the model was shown."""
    for e in excerpts:
        lines = e["text"].split("\n")
        at = line - e["start"]
        if e["file"] != filename or not 0 <= at < len(lines):
            continue
        for i in range(at, -1, -1):
            header = re.match(r"^[A-Za-z_][\w\s\*:<>,&]*?\b(\w+)\s*\([^;]*$", lines[i])
            if header:
                return header.group(1)
            if i < at and lines[i].startswith("}"):
                break
    return ""


def check(claim, excerpts, strict=True):
    """Return (ok, reason). No AI here."""
    if not claim["quotes"]:
        return False, "no quote in the required format"
    for q in claim["quotes"]:
        line = locate(q["quote"], excerpts, q["file"])
        if line is None:
            return False, f"quote not found in the shown part of {q['file']} (or too short)"
        q["line"] = line
    if strict:
        evidence = "\n".join(q["quote"] + "\n" + q["file"] for q in claim["quotes"])
        numbers, names = facts_in(claim["claim"])
        missing = sorted(n for n in numbers
                         if not re.search(rf"(?<![\d.]){re.escape(n)}(?!\.?\d)", evidence))
        around = {enclosing_name(q["line"], excerpts, q["file"]) for q in claim["quotes"]}
        missing += sorted(n for n in names if n not in evidence and n not in around)
        if missing:
            return False, "not in the quote: " + ", ".join(missing)
    return True, ""


# ---------------------------------------------------------------- memory cards

def card_dir(root):
    return root / STATE_DIR / "cards"


def load_cards(root):
    """Return (fresh cards, number dropped because a source file changed)."""
    fresh, dropped = [], 0
    for path in sorted(card_dir(root).glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        current = all((root / q["file"]).is_file() and file_hash(root / q["file"]) == q["hash"]
                      for q in card["quotes"])
        if current:
            fresh.append(card)
        else:
            path.unlink()
            dropped += 1
    return fresh, dropped


def save_card(root, claim):
    card_dir(root).mkdir(parents=True, exist_ok=True)
    quotes = [dict(q, hash=file_hash(root / q["file"])) for q in claim["quotes"]]
    card = {"claim": claim["claim"], "quotes": quotes, "saved": time.strftime("%Y-%m-%d %H:%M")}
    key = hashlib.sha256((claim["claim"] + quotes[0]["quote"]).encode()).hexdigest()[:12]
    (card_dir(root) / f"{key}.json").write_text(
        json.dumps(card, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- model calls

NO_CLAUDE = ("the `claude` program was not found. Install Claude Code "
             "(https://code.claude.com/docs/en/setup), sign in with `/login`, then run this again")
SIGN_IN = ("the `claude` program is not signed in. Open a terminal (not a chat), type `claude`, "
           "then `/login`. After that, run this again")


def find_program(name):
    """shutil.which, but only in the folders PATH names. On Windows which() also looks in the current
    folder first, which here is the project: a claude.cmd lying in it must not be what gets run.
    The endings are added here, because before Python 3.12 which() adds none to a path."""
    names = [name]
    if os.name == "nt":
        endings = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep)
        if os.path.splitext(name)[1].lower() not in [ending.lower() for ending in endings]:
            names = [name + ending for ending in endings if ending]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isabs(folder):
            for candidate in names:
                path = os.path.join(folder, candidate)
                if os.path.isfile(path) and os.access(path, os.X_OK):
                    return path
    return None


class Talk:
    """One conversation that several calls continue, so that the model keeps what it has read. What was
    sent before is read back from the prompt cache at a twentieth to a tenth of the price; the cache
    lasts five minutes from the last use. Claude Code keeps the conversation in a file in the user's
    home folder; close() removes it."""
    WARM = 280       # seconds; a little less than the cache lasts
    LONG = 120_000   # tokens; a longer conversation is started afresh

    def __init__(self):
        self.folder = tempfile.mkdtemp(prefix="desk-talk-")  # calls find a conversation by their folder
        self.start_afresh()

    def start_afresh(self):
        self.id, self.last, self.size = None, 0.0, 0
        self.counted = {}  # Claude Code reports the cost and tokens of the whole conversation so far

    def only_new(self, usage):
        """The usage of the last call alone."""
        new = {name: usage[name] - self.counted.get(name, 0) for name in usage}
        self.counted = usage
        return new

    def goes_on(self):
        return bool(self.id) and self.size < self.LONG and time.monotonic() - self.last < self.WARM

    def close(self):
        name = os.path.basename(self.folder)  # made up by mkdtemp, so nothing else has it
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        kept = re.sub(r"[^0-9A-Za-z]", "-", name)
        for folder in (home / "projects").glob("*" + kept):
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(self.folder, ignore_errors=True)
        self.start_afresh()


def call_claude(model, system, prompt, tools="", cwd=None, effort="medium", talk=None, images=()):
    """images: (media type, base64) pairs the model sees with the prompt.
    One isolated call: no CLAUDE.md, no plugins, no memory, and no history except that of talk."""
    # Never the bare name: Windows would then also look for it in the current folder, the project.
    program = find_program("claude") or os.path.join(os.sep, "not-found", "claude")
    command = [program, "-p", "--model", model, "--safe-mode",
               "--tools", tools, "--strict-mcp-config", "--disable-slash-commands",
               "--system-prompt", system, "--effort", effort, "--output-format", "json"]
    if talk is None:
        command.append("--no-session-persistence")
    elif talk.id:
        command += ["--resume", talk.id]
    if tools:
        command += ["--allowedTools", tools]
    # A one-shot call never reads its prompt cache back, and writing it costs twice the input
    # price. With tools the call has several turns that do read it, so the cache stays on.
    env = None if tools else {**os.environ, "DISABLE_PROMPT_CACHING": "1"}
    if talk:
        env = {name: value for name, value in os.environ.items()
               if not name.startswith("DISABLE_PROMPT_CACHING")}
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = "5m"  # an hour costs more to write than it saves here
        cwd = talk.folder
    sent = prompt
    if images:  # pictures go in only as a stream of messages, and the answer then comes back as one
        command[command.index("--output-format") + 1] = "stream-json"
        command += ["--input-format", "stream-json", "--verbose"]
        content = [{"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}
                   for kind, data in images]
        sent = json.dumps({"type": "user", "message": {
            "role": "user", "content": content + [{"type": "text", "text": prompt}]}}) + "\n"
    # a second try of a conversation could put the same message in it twice; the caller starts afresh
    tries = 1 if talk and talk.id else 2
    began = time.monotonic()
    for attempt in range(1, tries + 1):
        with tempfile.TemporaryDirectory() as empty:
            try:
                done = subprocess.run(command, input=sent, capture_output=True, text=True,
                                      encoding="utf-8", cwd=cwd or empty, timeout=900, env=env)
            except FileNotFoundError:
                if find_program("claude"):
                    raise  # something else is missing
                raise RuntimeError(f"claude call failed: {NO_CLAUDE}") from None
        try:
            data = json.loads(done.stdout.strip().splitlines()[-1] if images and done.stdout.strip()
                              else done.stdout)
            if not data.get("is_error"):
                break
            problem = str(data.get("result"))
        except ValueError:
            problem = (done.stderr or done.stdout)[-400:]
        if "Not logged in" in problem:  # trying again cannot help
            raise RuntimeError(f"claude call failed: {SIGN_IN}")
        if attempt == tries:
            raise RuntimeError(f"claude call failed: {problem}")
        time.sleep(5)
    used = data.get("modelUsage", {}).values()
    cached = sum(m.get("cacheReadInputTokens", 0) for m in used)  # part of the input
    if talk:
        last = data.get("usage", {})
        talk.id, talk.last = data.get("session_id"), began
        talk.size = sum(last.get(name) or 0 for name in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
    usage = {"cached": cached,
             "api_ms": data.get("duration_api_ms") or 0,  # without the time the program took to start
             "cost": data.get("total_cost_usd", 0.0),
             "input": sum(m.get("inputTokens", 0) + m.get("cacheReadInputTokens", 0)
                          + m.get("cacheCreationInputTokens", 0) for m in used),
             "output": sum(m.get("outputTokens", 0) for m in used)}
    if talk:
        usage = talk.only_new(usage)
    for name in ("cached", "api_ms"):
        if not usage[name]:
            del usage[name]
    return data.get("result", ""), {"calls": 1, "turns": data.get("num_turns", 1), **usage}


def add_usage(total, one):
    for key, value in one.items():
        total[key] = total.get(key, 0) + value


# ---------------------------------------------------------------- pipeline

def answer(root, question, llm=call_claude, strict=True, memory=True, rounds=2,
           model=ANSWER_MODEL):
    root = Path(root).resolve()
    chunks = build_chunks(root)
    cards, dropped = load_cards(root) if memory else ([], 0)
    usage, shown, accepted, rejected, needs, transcript = {}, set(), [], [], [], []
    ask_for, feedback = question, ""

    for round_number in range(1, rounds + 1):
        reply, used = llm(SELECTOR_MODEL, SELECTOR_SYSTEM,
                          selector_prompt(ask_for, chunks, cards, shown))
        add_usage(usage, used)
        picks = parse_picks(reply)
        wanted = [int(p) for p in picks if not p.startswith("C")]
        wanted += [c["id"] for c in rank(chunks, ask_for, 2)]
        chosen = take_within_budget(chunks, wanted, BUDGET_CHARS)
        shown.update(c["id"] for c in chosen)
        excerpts = to_excerpts(root, chosen)
        picked_cards = [cards[int(p[1:]) - 1] for p in picks
                        if p.startswith("C") and 0 < int(p[1:]) <= len(cards)]
        excerpts += [{"file": q["file"], "start": q["line"], "text": q["quote"]}
                     for card in picked_cards for q in card["quotes"]]

        prompt = f"{render(excerpts)}\n\nQUESTION: {question}{feedback}"
        reply, used = llm(model, ANSWER_SYSTEM, prompt)
        add_usage(usage, used)
        claims, needs = parse_answer(reply)
        transcript.append({"reply": reply, "excerpts": excerpts})

        rejected_now = []
        for claim in claims:
            ok, reason = check(claim, excerpts, strict)
            if not ok:
                rejected_now.append(dict(claim, reason=reason))
            elif claim["claim"] not in [a["claim"] for a in accepted]:
                accepted.append(claim)
        rejected += rejected_now
        # A second round costs about as much as the first, so only run it with nothing to show.
        if accepted or (not needs and not rejected_now):
            break
        ask_for = question + " " + " ".join(needs)
        feedback = "".join(f"\n\nREJECTED, fix or drop: {r['claim']} ({r['reason']})"
                           for r in rejected_now)

    if memory:
        for claim in accepted:
            save_card(root, claim)
    return {"claims": accepted, "rejected": rejected, "needs": needs, "usage": usage,
            "dropped_cards": dropped, "rounds": transcript}


def as_text(result):
    out = []
    for claim in result["claims"]:
        where = ", ".join(f"{q['file']}:{q['line']}" for q in claim["quotes"])
        out.append(f"- {claim['claim']}  [{where}]")
    if not out:
        out.append("No verified answer.")
    out += [f"Not found: {n}" for n in result["needs"]]
    return "\n".join(out)


def report(result):
    u = result["usage"]
    print(as_text(result))
    print(f"\n({len(result['rejected'])} claim(s) rejected by the checker, "
          f"{u.get('calls', 0)} calls, {u.get('input', 0):,} in / {u.get('output', 0):,} out tokens, "
          f"about ${u.get('cost', 0):.3f} at API prices)")
    if result["dropped_cards"]:
        print(f"({result['dropped_cards']} saved card(s) dropped: their files changed)")


def chat(root, strict, model):
    """Haiku turns follow-ups into standalone questions. It adds no facts to answers."""
    history = []
    print("Ask about the project. Empty line to quit.")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not question:
            return
        if history:
            question, _ = call_claude(
                SELECTOR_MODEL,
                "Rewrite the last user message as one standalone question, using the earlier "
                "exchange only to resolve references. Do not answer it. Reply with the question only.",
                "\n".join(history[-6:]) + f"\nLAST MESSAGE: {question}")
            print(f"(asking: {question})")
        result = answer(root, question, strict=strict, model=model)
        report(result)
        history += [f"USER: {question}", f"ANSWER: {as_text(result)}"]


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["ask", "chat", "cards"])
    parser.add_argument("question", nargs="?")
    parser.add_argument("--root", default=".", help="project folder")
    parser.add_argument("--loose", action="store_true",
                        help="only check that quotes exist, not that claim numbers are in them")
    parser.add_argument("--no-memory", action="store_true")
    parser.add_argument("--model", default=ANSWER_MODEL,
                        help="model that answers, for example claude-sonnet-5-6")
    args = parser.parse_args()
    if args.command == "cards":
        cards, dropped = load_cards(Path(args.root).resolve())
        for card in cards:
            print(f"- {card['claim']}  [{card['quotes'][0]['file']}:{card['quotes'][0]['line']}]")
        print(f"{len(cards)} fresh, {dropped} dropped as stale")
    elif args.command == "chat":
        chat(args.root, not args.loose, args.model)
    elif not args.question:
        parser.error("ask needs a question")
    else:
        report(answer(args.root, args.question, strict=not args.loose,
                      memory=not args.no_memory, model=args.model))


if __name__ == "__main__":
    main()
