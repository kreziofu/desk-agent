"""Which two models do the work, and how they are reached.

The agent asks for its models by the names in loop.py. Without a models.json beside this file those
are Claude models called through Claude Code, as before. install.py writes models.json:

    {"thinker":  {"provider": "codex", "model": "..."},
     "searcher": {"provider": "api", "model": "...", "url": "https://.../v1", "key_env": "NAME",
                  "price": [0.1, 0.5]}}

Every call is one question and one answer: our instructions, our text, no tools. A key is never
written here: key_env is the name of the environment variable that holds it.
"""
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import loop
import quotegate as q

CONFIG = Path(os.environ.get("DESK_AGENT_MODELS") or Path(__file__).resolve().parent / "models.json")
ROLES = ("thinker", "searcher")
DEFAULT = {"thinker": {"provider": "claude", "model": loop.BOSS_MODEL},
           "searcher": {"provider": "claude", "model": loop.WORKER_MODEL}}
MODEL_NAME = re.compile(r"[\w./:@+-]+")  # also keeps a name from meaning anything to a .cmd file
TEXT_ONLY = "Answer with text only. Run no commands and read no files: all you may use is in this message."
TIMEOUT = 900


def failed(why):
    return RuntimeError(f"model call failed: {why}")


def check(config):
    """Raises ValueError on a config the agent could not use."""
    for role in ROLES:
        entry = config.get(role) if isinstance(config, dict) else None
        if not isinstance(entry, dict):
            raise ValueError(f"no \"{role}\" in it")
        if entry.get("provider") not in PROVIDERS:
            raise ValueError(f"{role}: provider must be one of {', '.join(PROVIDERS)}")
        if not MODEL_NAME.fullmatch(str(entry.get("model", ""))):
            raise ValueError(f"{role}: \"{entry.get('model')}\" is not a model name")
        price = entry.get("price")
        if price is not None and not (isinstance(price, list) and len(price) == 2
                                      and all(isinstance(p, (int, float)) and p >= 0 for p in price)):
            raise ValueError(f"{role}: price is [input, output] in dollars per million tokens")
        if entry["provider"] == "api":
            url = urllib.parse.urlsplit(str(entry.get("url", "")))
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValueError(f"{role}: url must start with https:// (or http:// on this computer)")
            if (url.scheme == "http" and entry.get("key_env")
                    and url.hostname not in ("localhost", "127.0.0.1", "::1")):
                raise ValueError(f"{role}: a key is not sent over http:// to another computer")


def read(path=None):
    """The config in models.json, or None when there is none."""
    path = Path(path or CONFIG)
    if not path.exists():
        return None
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        check(config)
    except (OSError, ValueError) as error:
        raise ValueError(f"{path} cannot be used: {error}. Run install.py again, or delete it.") from None
    return config


def tokens(entry, sent, got, cost=0.0, cached=0):
    """What one call used. Without a price or a reported cost the dollars are not known."""
    used = {"calls": 1, "turns": 1, "cost": cost or 0.0, "input": sent, "output": got}
    if cached:  # part of the input, usually billed for less; the benchmark counts it
        used["cached"] = cached
    if entry.get("price"):
        used["cost"] = (sent * entry["price"][0] + got * entry["price"][1]) / 1e6
    elif not cost:
        used["unpriced"] = 1
    return used


def run_program(name, arguments, text, env=None):
    program = q.find_program(name)
    if not program:
        raise failed(f"the `{name}` program was not found. Install it, sign in, then run this again")
    with tempfile.TemporaryDirectory() as empty:  # no project here for it to read
        try:
            return subprocess.run([program, *arguments], input=text, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", cwd=empty, timeout=TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            raise failed(f"`{name}` did not answer in {TIMEOUT // 60} minutes") from None


def events(output):
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def call_claude(entry, system, prompt, effort):
    return q.call_claude(entry["model"], system, prompt, effort=effort)


def call_codex(entry, system, prompt, effort):
    """`codex exec`. It keeps its own instructions; ours go in front of the question."""
    done = run_program("codex", ["exec", "--model", entry["model"], "--sandbox", "read-only", "--ephemeral",
                                 "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
                                 "--json", "-"], f"{system}\n\n{TEXT_ONLY}\n\n{prompt}")
    text, usage, problem = None, {}, None
    for event in events(done.stdout):
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            text = item.get("text", "")
        elif event.get("type") == "turn.completed":
            usage = event.get("usage") or {}
        elif event.get("type") in ("error", "turn.failed"):
            problem = event.get("message") or (event.get("error") or {}).get("message")
    if text is None or done.returncode:
        raise failed(f"codex: {problem or done.stderr[-400:] or 'no answer'}")
    return text, tokens(entry, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                        cached=usage.get("cached_input_tokens", 0))


def call_opencode(entry, system, prompt, effort):
    """`opencode run` as an agent of our own: our instructions, every tool denied."""
    ours = {"agent": {"desk-bare": {"mode": "primary", "description": "one answer, no tools",
                                    "prompt": system, "permission": {"*": "deny"}}}}
    done = run_program("opencode", ["run", "--pure", "--agent", "desk-bare", "--model", entry["model"],
                                    "--format", "json"], prompt,
                       env={**os.environ, "OPENCODE_CONFIG_CONTENT": json.dumps(ours)})
    text, sent, got, cost, problem, cached = [], 0, 0, 0.0, None, 0
    for event in events(done.stdout):
        part = event.get("part") or {}
        if event.get("type") == "text":
            text.append(part.get("text", ""))
        elif event.get("type") == "step_finish":
            used = part.get("tokens") or {}
            cache = used.get("cache") or {}
            sent += used.get("input", 0) + cache.get("read", 0) + cache.get("write", 0)
            got += used.get("output", 0) + used.get("reasoning", 0)
            cached += cache.get("read", 0)
            cost += part.get("cost", 0)
        elif event.get("type") == "error":
            error = event.get("error") or {}
            problem = (error.get("data") or {}).get("message") or error.get("name")
    if problem or done.returncode or not text:
        raise failed(f"opencode: {problem or done.stderr[-400:] or 'no answer'}")
    return "\n".join(text), tokens(entry, sent, got, cost, cached)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # following one would hand the key to another address
        return None


def call_api(entry, system, prompt, effort):
    """The chat/completions form that OpenAI, Gemini, Qwen, DeepSeek, OpenRouter, Ollama and others take."""
    headers = {"Content-Type": "application/json"}
    name = entry.get("key_env")
    if name:
        if not os.environ.get(name):
            raise failed(f"the environment variable {name} is empty. Put your API key in it, open a new "
                         "terminal or chat, and run this again")
        headers["Authorization"] = f"Bearer {os.environ[name]}"
    body = json.dumps({"model": entry["model"], "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": prompt}]}).encode("utf-8")
    request = urllib.request.Request(entry["url"].rstrip("/") + "/chat/completions", body, headers)
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in (1, 2, 3):
        try:
            with opener.open(request, timeout=TIMEOUT) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:300]}"
            again = error.code == 429 or error.code >= 500
        except (urllib.error.URLError, OSError, ValueError) as error:
            problem, again = str(getattr(error, "reason", error)), True
        if not again or attempt == 3:
            raise failed(f"{entry['url']}: {problem}")
        time.sleep(5 * attempt)
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise failed(f"{entry['url']}: an answer with no text in it: {json.dumps(data)[:300]}") from None
    if not text:
        raise failed(f"{entry['url']}: an empty answer")
    used = data.get("usage") or {}
    details = used.get("prompt_tokens_details") or {}  # DeepSeek names it differently
    return text, tokens(entry, used.get("prompt_tokens", 0), used.get("completion_tokens", 0),
                        cached=details.get("cached_tokens") or used.get("prompt_cache_hit_tokens", 0))


def call_anthropic(entry, system, prompt, effort):
    """An Anthropic API key, through Anthropic's own package."""
    try:
        import anthropic
    except ImportError:
        raise failed("the `anthropic` package is missing: pip install anthropic") from None
    try:
        with anthropic.Anthropic().messages.stream(
                model=entry["model"], max_tokens=32000, system=system,
                messages=[{"role": "user", "content": prompt}]) as stream:
            message = stream.get_final_message()
    except (anthropic.AnthropicError, TypeError) as error:  # TypeError: it found no key at all
        raise failed(f"Anthropic API: {error}") from None
    used = message.usage
    sent = used.input_tokens + (used.cache_read_input_tokens or 0) + (used.cache_creation_input_tokens or 0)
    text = "".join(block.text for block in message.content if block.type == "text")
    return text, tokens(entry, sent, used.output_tokens, cached=used.cache_read_input_tokens or 0)


PROVIDERS = {"claude": call_claude, "codex": call_codex, "opencode": call_opencode,
             "api": call_api, "anthropic": call_anthropic}


def llm(config):
    """A function with the form of quotegate.call_claude that uses the models in config."""
    if config is None:
        return q.call_claude
    roles = {loop.BOSS_MODEL: config["thinker"], loop.WORKER_MODEL: config["searcher"]}

    def call(model, system, prompt, tools="", cwd=None, effort="medium", talk=None, **more):
        if tools:
            raise failed("this can only be done with Claude Code")
        entry = roles.get(model) or {**config["thinker"], "model": model}  # --model names another thinker
        if talk and entry["provider"] == "claude":  # only Claude Code can go on with a conversation
            return q.call_claude(entry["model"], system, prompt, effort=effort, talk=talk, **more)
        if more:  # pictures; run() asks for them only when the thinker is a Claude Code model
            return q.call_claude(entry["model"], system, prompt, effort=effort, **more)
        return PROVIDERS[entry["provider"]](entry, system, prompt, effort)
    return call
