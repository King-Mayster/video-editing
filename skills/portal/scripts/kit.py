"""Where Your stuff lives: CONFIG/kit/main (the brand kit; outside the plugin data folder, so an uninstall keeps it),
CONFIG/kit/learn (reference frames the style learner cited) and CONFIG/styles/<name>/learned.json. CONFIG follows userenv (VE_CONFIG, else ~/.config/<VE_APP or video-editor>)."""
import os
from pathlib import Path

from brief import read

# userenv.CONFIG's rule, restated so the portal starts without vlog-edit installed; resolved because the core compares resolved paths
CONFIG = Path(os.environ.get("VE_CONFIG") or Path.home() / ".config" / (os.environ.get("VE_APP") or "video-editor")).resolve()
KIT = CONFIG / "kit" / "main"
LEARN = CONFIG / "kit" / "learn"
STYLES = CONFIG / "styles"


def summary():
    """What the Your video strip shows, read-only."""
    k = read(KIT / "kit.json")
    fonts = [f.get("family") or Path(str(f.get("file", ""))).stem for f in k.get("fonts", []) if isinstance(f, dict)]
    logo = k.get("logo") if isinstance(k.get("logo"), str) else None
    return {"logo": Path(logo).name if logo else None, "logo_url": f"/api/stuff/file/{logo}" if logo else None,
            "colours": [c for c in k.get("colours", []) if isinstance(c, str)], "fonts": fonts,
            "music": len(k.get("music", [])) if isinstance(k.get("music"), list) else 0,
            "intro": bool(k.get("intro")), "outro": bool(k.get("outro"))}
