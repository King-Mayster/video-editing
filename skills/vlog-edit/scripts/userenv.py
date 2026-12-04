"""Where things live, for the source repo and for an installed copy of the skill (H4/H10).

Layouts:
  repo     <repo>/.claude/skills/<skill>/scripts/   taste (styles/, assets/) at <repo>; data (.venv, projects/) at <repo>
  install  ~/.claude/skills/<skill>/scripts/        taste ships inside the skill (<skill>/styles exists);
                                                    data at ~/VideoEditor; settings at ~/.config/<VE_APP or video-editor>
  plugin   <root>/skills/<skill>/scripts/           <root>/.claude-plugin/plugin.json exists; taste (styles/, assets/) at
                                                    <root> (read-only, versioned); data at ~/Movies/video-editing; settings as install
Every default below is the value the scripts hard-coded before this module (the source machine stays byte-identical).
Overrides, highest first: env (VE_HOME, VE_CONFIG, VE_DRAFTS, VE_APP, VE_CLI), then <CONFIG>/config.json (paths.data,
capcut.drafts_dir, capcut.cache_dir, names, talk_style, short_style; talk_style defaults to the only style when one ships,
short_style has no default: short_style() stops with a message when neither --style nor the key is set).
names fills the {{...}} placeholders of the prompts and schemas (read(); `userenv.py <prompt>` prints one rendered), so a
creator's own wording (and the LLM caches keyed on it) stays theirs without being written into the shipped files. Wrong
types in config.json fall back to the defaults with one warning.
"""

import json
import os
import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
PLUGIN = (SKILL.parents[1] / ".claude-plugin/plugin.json").is_file()  # <root>/skills/<skill>: taste at <root>, read-only
INSTALLED = PLUGIN or (SKILL / "styles").is_dir()
REPO = SKILL.parents[1] if PLUGIN else SKILL if INSTALLED else SKILL.parents[2]  # taste root: styles/<name>/style.json, assets/
APP = os.environ.get("VE_APP") or "video-editor"
HOME = Path.home()
CONFIG = Path(os.environ.get("VE_CONFIG") or HOME / ".config" / APP)
_BAD = []


def _get(d, key, typ, default):
    v = d.get(key, default)
    if isinstance(v, typ):
        return v
    _BAD.append(key)
    return default


try:
    CFG = json.loads((CONFIG / "config.json").read_text())
except OSError:
    CFG = {}
except ValueError:
    CFG = {}
    _BAD.append("config.json (not JSON)")
if not isinstance(CFG, dict):
    CFG = {}
    _BAD.append("config.json (not an object)")
ENV_FILE = CONFIG / ".env"
_PATHS = _get(CFG, "paths", dict, {})
DATA = Path(os.environ.get("VE_HOME") or _get(_PATHS, "data", str, "")
            or (HOME / "Movies/video-editing" if PLUGIN else HOME / "VideoEditor" if INSTALLED else REPO))
# memes/, logos/, sfx-sources/ (was ~/.cache/video-editor) and the CapCut hash snapshots (was ~/.cache/vlog-edit). An explicit
# VE_CONFIG (tests, sandboxes) keeps its caches beside it, so a test never writes the real ~/.cache.
_SANDBOX = Path(os.environ["VE_CONFIG"]) / "cache" if os.environ.get("VE_CONFIG") else None
CACHE = _SANDBOX or HOME / ".cache" / APP
DRAFT_CACHE = _SANDBOX or HOME / ".cache" / (APP if INSTALLED else "vlog-edit")
_CC = _get(CFG, "capcut", dict, {})
DRAFTS = Path(os.environ.get("VE_DRAFTS") or _get(_CC, "drafts_dir", str, "") or HOME / "Movies/CapCut/User Data/Projects/com.lveditor.draft")
CAPCUT_CACHE = Path(_get(_CC, "cache_dir", str, "") or DRAFTS.parent.parent / "Cache")

NAMES = {"creator": "the creator", "handle": "", "creator_id": "creator", "cli": "ve",
         "he": "the creator", "He": "The creator", "him": "the creator", "himself": "themselves", "man": "person",
         "his": "the creator's", "His": "The creator's", "HIS": "THE CREATOR'S",
         "series_name": "named in the style's series-title", "series_phrase": "the style's series_phrase (the sign-off)",
         "talk_show": "the creator's talking-head series", "show": "talking-head", "show_paren": "", "skill_dir": "the installed skill folder",
         "clip_example": "C0001", "swap_clip_example": "C0002",
         "companion_example": '"Sam, met them in Lisbon"',
         "sizzle_vo_example": "the shots each line describes under that line, people under the line that introduces them, "
                              "the most telling detail shots under the line about why the trip mattered.",
         "relabel_example": "(a label naming a performance over a recap with no performance on screen is wrong)",
         "label_rank_example": "(arriving somewhere new beats the ride there)",
         "episode_rules": "- An anecdote told twice keeps only its better telling; cut the other.\n- Every sizzle pick must visibly show its subject in the logged best moment: no backs of heads, no empty walls. Include the trip's stated highlight in the sizzle.\n- A protected reflection may run past 90 s, but cut mid-reflection tangents that are not the ending button, using cut_spans or a narrower take.",
         "promise_example": "('I'll show you around later')",
         "emotional_examples": "(a personal turning point, a family story, a line that clearly moves the speaker)",
         "emotional_short": "personal turning point",
         "footage_language": "(non-English or mixed speech,",
         "intro_shape": "Prefer the take that says where and with whom in one breath; if several clips say it, take the LAST recording.",
         "intro_opener": "a \"here is where we are, and with whom\" opener",
         "label_examples": "\"Dinner\", \"Old Town\", \"The Last Day\", \"Market Morning\", \"Reflections\"",
         "place_example": "LISBON", "place_sub_example": "PORTUGAL",
         "sizzle_example": "a calm opening shot under the line that sets the scene; people shots under the line that "
                           "introduces them; the one shot that shows the thing a line names, exactly under that line. A "
                           "night shot only under a line it fits. Show any one stinger at most once."}
for _k, _v in _get(CFG, "names", dict, {}).items():
    if _k in NAMES and isinstance(_v, str):
        NAMES[_k] = _v
    else:
        _BAD.append(f"names.{_k}")
ON_CAMERA = f"{NAMES['creator_id']}_on_camera"
CLI = os.environ.get("VE_CLI") or NAMES["cli"]
_STYLES = sorted(p.parent.name for p in (REPO / "styles").glob("*/style.json"))
TALK_STYLE = _get(CFG, "talk_style", str, "")
if TALK_STYLE and not re.fullmatch(r"[A-Za-z0-9_-]+", TALK_STYLE):
    _BAD.append("talk_style")
    TALK_STYLE = ""
TALK_STYLE = TALK_STYLE or (_STYLES[0] if len(_STYLES) == 1 else "talking-head")
SHORT_STYLE = _get(CFG, "short_style", str, "")
if SHORT_STYLE and not re.fullmatch(r"[A-Za-z0-9_-]+", SHORT_STYLE):
    _BAD.append("short_style")
    SHORT_STYLE = ""
if _BAD:
    print(f"warning: {CONFIG / 'config.json'}: ignored {', '.join(_BAD)} (wrong type or unknown); using defaults", file=sys.stderr)


def read(path):
    """A prompt or schema with the names placeholders filled (JSON-escaped in .json files)."""
    t = Path(path).read_text()
    js = str(path).endswith(".json")
    for k, v in NAMES.items() | {"talk_style": TALK_STYLE}.items():
        t = t.replace("{{" + k + "}}", json.dumps(v)[1:-1] if js else v)
    return t


def short_style(flag):
    """--style if given, else config.json short_style, else exit 1 with what to set."""
    return flag or SHORT_STYLE or sys.exit(f"no short-form style: pass --style <name> or set short_style in {CONFIG / 'config.json'}")


def vlog_route():
    """Stop the travel-vlog route before any work when this install has no vlog style (the plugin ships none yet)."""
    if not (REPO / "styles/vlog/style.json").is_file():
        sys.exit("the travel-vlog route isn't available yet in this version; talking-head and short-form videos are")


def env(name):
    """A setting from the environment, else from <CONFIG>/.env (KEY=value lines). Callers never print the value."""
    v = os.environ.get(name)
    if not v and ENV_FILE.is_file():
        for line in ENV_FILE.read_text().splitlines():
            if line.strip().startswith(f"{name}="):
                v = line.split("=", 1)[1].strip().strip("'\"")
    return v


if __name__ == "__main__":
    print(read(sys.argv[1]), end="")
