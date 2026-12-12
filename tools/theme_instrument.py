"""One-shot stylesheet conversion: flat black/white -> instrument panel (amber)."""

from __future__ import annotations

import re
from pathlib import Path

P = Path("assets/style.css")
s = P.read_text(encoding="utf-8")
orig = s

# 1) palette ---------------------------------------------------------------
s = s.replace(
    """:root {
  --bg: #000000;
  --line: #ffffff;
  --hair: rgba(255, 255, 255, 0.18);
  --text: #ffffff;
  --muted: #a7b0bc;
  --teal: #2ee6c5;
  --orange: #ffb454;
  --red: #ff5a4e;
  --blue: #4da3ff;
}""",
    """:root {
  --bg: #2b2e33;
  --panel: #1a1c1f;
  --panel2: #232629;
  --line: #3c4147;
  --hair: rgba(255, 255, 255, 0.10);
  --text: #e8e4dc;
  --muted: #9a958c;
  --accent: #f2a33c;
  --teal: #f2a33c;
  --orange: #ffb454;
  --red: #e5484d;
  --blue: #6fa8ff;
  --step: #d8cfc0;
  --radius: 6px;
}""",
)

# 2) every separator hairline was white --------------------------------
s = re.sub(r"(border(?:-(?:top|bottom|left|right))?: 1px solid) #fff(?:fff)?", r"\1 var(--line)", s)
s = s.replace("border: 1px solid #fff;", "border: 1px solid var(--line);")
s = s.replace("border: 1px solid #ffffff;", "border: 1px solid var(--line);")

# 3) surfaces -----------------------------------------------------------
s = s.replace("background: #000;", "background: var(--panel);")
s = s.replace("background: #000000;", "background: var(--panel);")
s = s.replace("background: #000 !important;", "background: var(--panel) !important;")
s = s.replace("background-color: #000 !important;", "background-color: var(--panel) !important;")
s = s.replace("background: #000000 !important;", "background: var(--panel) !important;")

# 4) text ---------------------------------------------------------------
s = s.replace("color: #fff;", "color: var(--text);")
s = s.replace("color: #ffffff;", "color: var(--text);")

# 5) active controls: amber fill, graphite label ------------------------
s = s.replace(".tab-btn.active { background: #fff; color: #000; }",
              ".tab-btn.active { background: var(--accent); color: #1a1206; }")
s = s.replace(".mini-btn.active { background: #fff; color: #000; }",
              ".mini-btn.active { background: var(--accent); color: #1a1206; }")
s = s.replace(".play-btn:hover { background: #fff; color: #000; }",
              ".play-btn:hover { background: var(--text); color: #1a1206; }")
s = s.replace(".badge.alert { color: #000; background: var(--orange); }",
              ".badge.alert { color: #1a1206; background: var(--orange); }")
s = s.replace(".badge.pass { color: #000; background: var(--teal); }",
              ".badge.pass { color: #1a1206; background: var(--teal); }")
s = s.replace("border: 2px solid #000 !important;", "border: 2px solid #1a1c1f !important;")
s = s.replace("border: 2px solid #000000 !important;", "border: 2px solid #1a1c1f !important;")

# 6) instrument skin ----------------------------------------------------
s += """

/* ==========================================================================
   SKIN: instrument panel  (graphite chassis, amber accents, inset bezels)
   ========================================================================== */
html, body {
  background-color: #2b2e33;
  background-image:
    repeating-linear-gradient(90deg, rgba(255, 255, 255, 0.020) 0 1px, transparent 1px 3px),
    linear-gradient(180deg, #3a3e44 0%, #2b2e33 46%, #24272b 100%);
  background-attachment: fixed;
}

.app { background: transparent; }

.panel {
  border-radius: var(--radius);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.07), 0 2px 6px rgba(0, 0, 0, 0.35);
}

.kpi-strip, .tabbar, .topbar, .timeline { border-color: var(--line); }

.brand-title { font-family: "Bahnschrift", "Segoe UI", sans-serif; letter-spacing: 0.9px; }

.tab-btn, .mini-btn, .btn, .play-btn { border-radius: 4px; }

.tab-btn.active, .mini-btn.active {
  box-shadow: 0 0 0 1px rgba(242, 163, 60, 0.35), 0 0 12px rgba(242, 163, 60, 0.20);
}

.live { text-shadow: 0 0 10px rgba(242, 163, 60, 0.55); }

.brand-mark {
  filter: drop-shadow(0 0 6px rgba(242, 163, 60, 0.45));
}

::-webkit-scrollbar-thumb { background: var(--line); border-radius: 3px; }

/* keep the three laser/defect hues readable on graphite */
.kind-bump { color: var(--orange) !important; }
.kind-dent { color: var(--blue) !important; }
.kind-step { color: var(--step) !important; }
"""

P.write_text(s, encoding="utf-8")

leftover = len(re.findall(r"solid #fff", s))
print("bytes", len(orig), "->", len(s))
print("remaining white borders:", leftover)
print("remaining #000:", len(re.findall(r"#000(?!\d)", s)))
