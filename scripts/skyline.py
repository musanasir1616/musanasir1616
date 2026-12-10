#!/usr/bin/env python3
"""Render a GitHub contribution calendar as an isometric skyline (SVG).

Writes skyline-dark.svg and skyline-light.svg. Standard library only.

Data source, in order:
  --json FILE   {"start": "YYYY-MM-DD", "counts": [..daily counts..]}  (offline use)
  otherwise     the public calendar at github.com/users/<user>/contributions
                (no token needed; shows exactly what a signed-out visitor sees)
"""
import argparse
import json
import math
import re
import sys
import urllib.request
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"

THEMES = {
    "dark": dict(
        bg1="#0a1020", bg2="#0e2a36", text="#f1f5f9", muted="#94a3b8",
        zero="#13202e", ramp=["#134e4a", "#0f766e", "#14b8a6", "#5eead4"],
        hot="#fbbf24", left=0.80, right=0.60,
    ),
    "light": dict(
        bg1="#f8fafc", bg2="#dcefeb", text="#0f172a", muted="#475569",
        zero="#d3e3df", ramp=["#a7d8cf", "#5fb8aa", "#1f8f81", "#0f5f56"],
        hot="#d97706", left=0.88, right=0.74,
    ),
}

# Projection: week axis U, day axis V, height straight up.
UX, UY, VX, VY = 18.0, 3.6, -7.0, 6.3
HMAX, GAP = 84.0, 0.08
W, TARGET_W, PAD_TOP, PAD_BOTTOM = 1000, 920, 30, 84


class Calendar(HTMLParser):
    """Pull (date, count) out of GitHub's contribution calendar HTML."""

    def __init__(self):
        super().__init__()
        self.cells, self.counts, self._tip = {}, {}, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "td" and "ContributionCalendar-day" in (a.get("class") or "") and a.get("data-date"):
            self.cells[a.get("id")] = a["data-date"]
        elif tag == "tool-tip":
            self._tip = a.get("for")

    def handle_data(self, data):
        text = data.strip()
        if self._tip and text:
            m = re.match(r"(\d+)\s+contribution", text)
            self.counts[self._tip] = int(m.group(1)) if m else 0

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self._tip = None


def fetch(user):
    req = urllib.request.Request(
        f"https://github.com/users/{user}/contributions",
        headers={"User-Agent": "profile-skyline/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8")
    cal = Calendar()
    cal.feed(html)
    days = sorted((date.fromisoformat(d), cal.counts.get(i, 0)) for i, d in cal.cells.items())
    if len(days) < 300:
        raise SystemExit(f"Calendar looks wrong: only {len(days)} days parsed. Keeping old files.")
    return days


def from_json(path):
    data = json.loads(Path(path).read_text())
    start = date.fromisoformat(data["start"])
    return [(start + timedelta(days=i), c) for i, c in enumerate(data["counts"])]


def rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def hexc(c):
    return "#" + "".join(f"{max(0, min(255, round(v))):02x}" for v in c)


def shade(h, f):
    return hexc([v * f for v in rgb(h)])


def ramp(stops, t):
    pos = max(0.0, min(1.0, t)) * (len(stops) - 1)
    i = min(int(pos), len(stops) - 2)
    f = pos - i
    a, b = rgb(stops[i]), rgb(stops[i + 1])
    return hexc([a[k] + (b[k] - a[k]) * f for k in range(3)])


def pt(w, d, h=0.0):
    return (w * UX + d * VX, w * UY + d * VY - h)


def poly(points, fill):
    s = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polygon points="{s}" fill="{fill}"/>'


def build(days, theme):
    t = THEMES[theme]
    first = days[0][0]
    sunday0 = first - timedelta(days=(first.weekday() + 1) % 7)
    maxc = max(c for _, c in days) or 1
    total = sum(c for _, c in days)
    best = max(days, key=lambda x: x[1])

    cells = []
    for dt, c in days:
        cells.append(((dt - sunday0).days // 7, (dt.weekday() + 1) % 7, c))
    # Back to front along the projection's view direction.
    cells.sort(key=lambda x: -VX * x[0] + UX * x[1])

    body, xs, ys = [], [], []
    for w, d, c in cells:
        hot = c == maxc
        h = 1.6 if c == 0 else 5 + (HMAX - 5) * (c / maxc) ** 0.55
        base = t["hot"] if hot else (t["zero"] if c == 0 else ramp(t["ramp"], (c / maxc) ** 0.5))
        A, B = pt(w + GAP, d + GAP, h), pt(w + 1 - GAP, d + GAP, h)
        C, D = pt(w + 1 - GAP, d + 1 - GAP, h), pt(w + GAP, d + 1 - GAP, h)
        C0, D0, B0 = pt(w + 1 - GAP, d + 1 - GAP), pt(w + GAP, d + 1 - GAP), pt(w + 1 - GAP, d + GAP)
        if c:
            body.append(poly([D, C, C0, D0], shade(base, t["left"])))
            body.append(poly([B, C, C0, B0], shade(base, t["right"])))
        body.append(poly([A, B, C, D], base))
        for p in (A, B, C, D, C0, D0, B0):
            xs.append(p[0])
            ys.append(p[1])

    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    bw, bh = maxx - minx, maxy - miny
    s = min(1.0, TARGET_W / bw)
    H = round(PAD_TOP + bh * s + PAD_BOTTOM)
    tx, ty = (W - bw * s) / 2 - minx * s, PAD_TOP - miny * s

    cap_y = H - 70
    legend_y = H - 30
    sw = 14
    legend = [f'<text x="48" y="{legend_y + 11}" font-family="{FONT}" font-size="12" fill="{t["muted"]}">Less</text>']
    x = 84
    for col in [t["zero"]] + [ramp(t["ramp"], v) for v in (0.0, 0.34, 0.67, 1.0)]:
        legend.append(f'<rect x="{x}" y="{legend_y}" width="{sw}" height="{sw}" rx="3" fill="{col}"/>')
        x += sw + 5
    legend.append(f'<text x="{x + 4}" y="{legend_y + 11}" font-family="{FONT}" font-size="12" fill="{t["muted"]}">More</text>')

    best_day = f"{best[0]:%b} {best[0].day}, {best[0].year}"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="Contribution skyline: {total:,} contributions in the last year">',
        f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{t["bg1"]}"/>'
        f'<stop offset="1" stop-color="{t["bg2"]}"/></linearGradient></defs>',
        f'<rect width="{W}" height="{H}" rx="14" fill="url(#bg)"/>',
        f'<g transform="translate({tx:.1f} {ty:.1f}) scale({s:.4f})">',
        *body,
        "</g>",
        f'<text x="48" y="{cap_y}" font-family="{FONT}" font-size="17" font-weight="600" fill="{t["text"]}">'
        f'{total:,} contributions in the last year</text>',
        f'<text x="48" y="{cap_y + 22}" font-family="{FONT}" font-size="13" fill="{t["muted"]}">'
        f'Busiest day: {best[1]} on {best_day}</text>',
        *legend,
        "</svg>",
    ]
    return "\n".join(out), total, best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="musanasir1616")
    ap.add_argument("--out", default="assets")
    ap.add_argument("--json")
    args = ap.parse_args()

    days = from_json(args.json) if args.json else fetch(args.user)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        svg, total, best = build(days, theme)
        (out / f"skyline-{theme}.svg").write_text(svg, encoding="utf-8")
    print(f"{days[0][0]} to {days[-1][0]}: {total} contributions, best day {best[1]} on {best[0]}")


if __name__ == "__main__":
    sys.exit(main())
