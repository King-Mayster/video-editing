"""claude_frames backend: contact sheets -> `claude -p` (Read tool only, lean context, plan quota)."""

import glob
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

NAME, MEDIA = "claude_frames", "frames"
MODEL = os.environ.get("CLAUDE_LOG_MODEL", "claude-sonnet-5")
LEAN = ["--safe-mode", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands",
        "--setting-sources", "project", "--no-session-persistence", "--tools", "Read", "--allowedTools", "Read"]
DROP_ENV = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_MESSAGING_SOCKET",
            "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_ENTRYPOINT")


def claude_bin():
    if os.environ.get("CLAUDE_BIN"):
        return os.environ["CLAUDE_BIN"]
    ext = sorted(glob.glob(os.path.expanduser(
        "~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude")),
        key=lambda p: [int(x) for x in p.split("claude-code-")[1].split("-")[0].split(".")])
    return ext[-1] if ext else shutil.which("claude")


def media_line(item, workdir):
    """Sheets are symlinked into a neutral dir so the job path (which names the trip) never reaches the model."""
    paths = []
    for s in item["sheets"]:
        link = Path(workdir) / Path(s).name
        link.symlink_to(Path(s).resolve())
        paths.append(str(link))
    return ("contact sheets (3x3 tiles, left-to-right then top-to-bottom, each tile labelled with clip id and "
            "clip-relative MM:SS.s) - Read every one: " + ", ".join(paths))


def run(items, system, render_user, llm_schema):
    """items: prepared clip dicts. render_user(items, media_fn) -> user prompt. Returns dict."""
    workdir = tempfile.mkdtemp(prefix="shotlog-")
    try:
        user = render_user(items, lambda it: media_line(it, workdir))
        schema = {"type": "object", "required": ["logs"], "additionalProperties": False,
                  "properties": {"logs": {"type": "array", "items": llm_schema}}}
        env = {k: v for k, v in os.environ.items() if k not in DROP_ENV}
        t0 = time.time()
        r = subprocess.run([claude_bin(), "-p", *LEAN, "--output-format", "json", "--model", MODEL,
                            "--system-prompt", system, "--json-schema", json.dumps(schema), user],
                           cwd=workdir, env=env, capture_output=True, text=True, timeout=900)
        elapsed = time.time() - t0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude -p exit {r.returncode}: {(r.stderr or r.stdout)[-500:]}")
    if d.get("is_error"):
        raise RuntimeError(f"claude -p error: {str(d.get('result'))[:500]}")
    out = d.get("structured_output")
    if out is None:
        out = json.loads(d.get("result") or "{}")
    u = d.get("usage", {})
    tok_in = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
    models = [m for m in d.get("modelUsage", {}) if "haiku" not in m] or [MODEL]
    return {"logs": out.get("logs", []), "tokens": {"in": tok_in, "out": u.get("output_tokens", 0)},
            "elapsed_s": elapsed, "model": models[0], "cost_usd": d.get("total_cost_usd", 0)}
