#!/usr/bin/env python3
"""Generate assets/github-dashboard.svg — an animated, self-hosted GitHub stats card.

No third-party stats service is involved. Data sources:
  * contribution calendar: the public profile calendar fragment on github.com
  * repos / followers:     GitHub REST API (uses GITHUB_TOKEN when present),
                           falling back to the public profile pages if the API is unavailable.
Standard library only.
"""
import html
import json
import os
import re
import sys
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta

USER = os.environ.get("GH_USER", "swaradadeshpande")
OUT = os.environ.get("OUT_FILE", os.path.join(os.path.dirname(__file__), "..", "assets", "github-dashboard.svg"))
TOKEN = os.environ.get("GITHUB_TOKEN", "")
UA = "Mozilla/5.0 (profile-readme-stats)"

CYAN, LILAC, AMBER = "#71D8E7", "#BDA8FF", "#F2C48F"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
SANS = "Inter, 'Segoe UI', Arial, sans-serif"
esc = html.escape


def get(url, api=False):
    headers = {"User-Agent": UA}
    if api:
        headers["Accept"] = "application/vnd.github+json"
        if TOKEN:
            headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


# --------------------------------------------------------------- contributions
def fetch_calendar():
    page = get(f"https://github.com/users/{USER}/contributions")
    cells = {}
    for m in re.finditer(r'<td[^>]*?data-date="(\d{4}-\d{2}-\d{2})"[^>]*?id="contribution-day-component-(\d+)-(\d+)"[^>]*?data-level="(\d)"', page):
        cells[(int(m.group(2)), int(m.group(3)))] = {"date": m.group(1), "level": int(m.group(4)), "count": 0, "id": f"contribution-day-component-{m.group(2)}-{m.group(3)}"}
    # some markups put attributes in a different order
    if not cells:
        for m in re.finditer(r'<td[^>]*>', page):
            tag = m.group(0)
            d, i, l = (re.search(p, tag) for p in (r'data-date="([^"]+)"', r'id="contribution-day-component-(\d+)-(\d+)"', r'data-level="(\d)"'))
            if d and i and l:
                cells[(int(i.group(1)), int(i.group(2)))] = {"date": d.group(1), "level": int(l.group(1)), "count": 0, "id": f"contribution-day-component-{i.group(1)}-{i.group(2)}"}
    by_id = {c["id"]: c for c in cells.values()}
    for m in re.finditer(r'<tool-tip[^>]*?for="([^"]+)"[^>]*>([^<]*)</tool-tip>', page):
        c = by_id.get(m.group(1))
        if c:
            n = re.match(r"(\d+)\s+contribution", m.group(2).strip())
            c["count"] = int(n.group(1)) if n else 0
    if not cells:
        raise RuntimeError("could not parse contribution calendar")
    return cells


def streaks(days):
    """days: sorted list of (date, count)"""
    longest = cur = 0
    for _, n in days:
        cur = cur + 1 if n > 0 else 0
        longest = max(longest, cur)
    cur = 0
    i = len(days) - 1
    if i >= 0 and days[i][1] == 0:  # today may not have contributions yet
        i -= 1
    while i >= 0 and days[i][1] > 0:
        cur += 1
        i -= 1
    return cur, longest


# --------------------------------------------------------------- repos / profile
def fetch_via_api():
    user = json.loads(get(f"https://api.github.com/users/{USER}", api=True))
    repos, page = [], 1
    while True:
        chunk = json.loads(get(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner&page={page}", api=True))
        repos += chunk
        if len(chunk) < 100:
            break
        page += 1
    own = [r for r in repos if not r.get("fork")]
    langs = Counter(r["language"] for r in own if r.get("language"))
    return {"repos": len(own), "followers": user.get("followers", 0), "langs": langs, "source": "api"}


def fetch_via_html():
    langs, repos, page = Counter(), 0, 1
    while page <= 10:
        h = get(f"https://github.com/{USER}?tab=repositories&page={page}")
        items = re.findall(r'<li[^>]*itemprop="owns"[^>]*>(.*?)</li>', h, re.S)
        if not items:
            items = re.split(r'itemprop="name codeRepository"', h)[1:]
        if not items:
            break
        for it in items:
            if "Forked from" in it:
                continue
            repos += 1
            m = re.search(r'itemprop="programmingLanguage">([^<]+)<', it)
            if m:
                langs[m.group(1)] += 1
        if 'rel="next"' not in h and "next_page" not in h:
            break
        page += 1
    prof = get(f"https://github.com/{USER}")
    m = re.search(r'text-bold color-fg-default">(\d+)</span>\s*followers', prof)
    return {"repos": repos, "followers": int(m.group(1)) if m else 0, "langs": langs, "source": "html"}


def fetch_profile():
    try:
        return fetch_via_api()
    except Exception as e:  # rate limit, network, ...
        print("API unavailable, falling back to HTML:", e, file=sys.stderr)
        return fetch_via_html()


# --------------------------------------------------------------- svg
LEVEL = ["#27456A", "#2F6E94", "#3F9DB8", "#71D8E7", "#BDA8FF"]
LANG_COLORS = [CYAN, LILAC, AMBER, "#7EE0B5", "#9FB8FF", "#F29BB5", "#8FA6BF"]


def build(cells, prof):
    days = sorted((c["date"], c["count"]) for c in cells.values())
    total = sum(n for _, n in days)
    active = sum(1 for _, n in days if n)
    best = max(days, key=lambda d: d[1]) if days else ("", 0)
    cur, longest = streaks(days)
    avg = (total / active) if active else 0

    W, H = 1200, 690
    parts = []

    # ---- stat cards
    stats = [
        ("CONTRIBUTIONS", f"{total:,}", "last 12 months", CYAN),
        ("CURRENT STREAK", str(cur), "days in a row" if cur != 1 else "day", AMBER),
        ("LONGEST STREAK", str(longest), "days in a row", LILAC),
        ("PUBLIC REPOS", str(prof["repos"]), "own repositories", "#7EE0B5"),
        ("FOLLOWERS", str(prof["followers"]), "on GitHub", "#9FB8FF"),
    ]
    cw, gap = 204, 15
    for i, (lab, val, sub, col) in enumerate(stats):
        x = 60 + i * (cw + gap)
        parts.append(f'''
  <g class="rise" style="animation-delay:{i * .12:.2f}s">
    <rect x="{x}" y="86" width="{cw}" height="124" rx="20" fill="#FFFFFF" fill-opacity=".06" stroke="#9FC5E8" stroke-opacity=".26"/>
    <rect x="{x}" y="86" width="{cw}" height="124" rx="20" fill="url(#grid)"/>
    <clipPath id="sc{i}"><rect x="{x}" y="86" width="{cw}" height="124" rx="20"/></clipPath>
    <rect clip-path="url(#sc{i})" x="{x}" y="86" width="{cw}" height="4" fill="{col}"/>
    <circle class="breathe" cx="{x + cw - 34}" cy="122" r="6" fill="{col}"/>
    <text x="{x + 22}" y="126" font-family="{MONO}" font-size="11" letter-spacing="2.2" fill="{col}">{lab}</text>
    <text x="{x + 22}" y="172" font-family="{SANS}" font-size="46" font-weight="800" letter-spacing="-1.5" fill="#FFFFFF">{val}</text>
    <text x="{x + 22}" y="196" font-family="{SANS}" font-size="13" fill="#B9D0E6">{sub}</text>
  </g>''')

    # ---- heatmap
    x0, y0, step = 100, 292, 17
    cols = max(k[1] for k in cells) + 1
    hm, months, seen = [], [], set()
    for (r, c), cell in sorted(cells.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        d = datetime.strptime(cell["date"], "%Y-%m-%d")
        if r == 0 and (d.year, d.month) not in seen and d.day <= 21:
            seen.add((d.year, d.month))
            months.append((c, d.strftime("%b").upper()))
    for c in range(cols):
        col_cells = []
        for r in range(7):
            cell = cells.get((r, c))
            if not cell:
                continue
            lv = cell["level"]
            dl = c * 0.022 + r * 0.012
            col_cells.append(f'<rect class="cell" style="animation-delay:{dl:.3f}s" x="{x0 + c * step}" y="{y0 + r * step}" width="14" height="14" rx="3.5" fill="{LEVEL[lv]}"/>')
        hm.append(f'<g class="wave" style="animation-delay:{c * 0.09:.2f}s">{"".join(col_cells)}</g>')
    months = [m for i, m in enumerate(months) if i + 1 >= len(months) or months[i + 1][0] - m[0] >= 3]
    ml = "".join(f'<text x="{x0 + c * step}" y="{y0 - 14}" font-family="{MONO}" font-size="10.5" letter-spacing="1.5" fill="#B9D0E6">{m}</text>' for c, m in months)
    wl = "".join(f'<text x="60" y="{y0 + r * step + 11.5}" font-family="{MONO}" font-size="10" letter-spacing="1" fill="#8FA6BF">{n}</text>' for r, n in ((1, "MON"), (3, "WED"), (5, "FRI")))
    right = x0 + cols * step + 24
    bd = ""
    if best[1]:
        bd_dt = datetime.strptime(best[0], "%Y-%m-%d")
        bd = bd_dt.strftime("%b ") + str(bd_dt.day)
    ins = [("BEST DAY", f"{best[1]}", bd or "—", CYAN), ("ACTIVE DAYS", f"{active}", f"of {len(days)}", LILAC), ("AVG / ACTIVE DAY", f"{avg:.1f}", "per day", AMBER)]
    insx = []
    for i, (lab, val, sub, col) in enumerate(ins):
        yy = y0 - 12 + i * 44
        insx.append(f'<text x="{right}" y="{yy}" font-family="{MONO}" font-size="9.5" letter-spacing="1.6" fill="{col}">{lab}</text><text x="{right}" y="{yy + 20}" font-family="{SANS}" font-size="20" font-weight="800" fill="#fff">{val}<tspan font-size="11.5" font-weight="500" fill="#B9D0E6" dx="6">{esc(sub)}</tspan></text>')
    legend_x = x0 + cols * step - 5 * 17 - 70
    leg = f'<text x="{legend_x}" y="{y0 + 7 * step + 22}" text-anchor="end" font-family="{MONO}" font-size="10" letter-spacing="1.5" fill="#8FA6BF">LESS</text>' + "".join(
        f'<rect x="{legend_x + 8 + i * 17}" y="{y0 + 7 * step + 12}" width="14" height="14" rx="3.5" fill="{LEVEL[i]}"/>' for i in range(5)) + f'<text x="{legend_x + 8 + 5 * 17 + 6}" y="{y0 + 7 * step + 22}" font-family="{MONO}" font-size="10" letter-spacing="1.5" fill="#8FA6BF">MORE</text>'
    parts.append(f'''
  <g class="rise" style="animation-delay:.7s">
    <rect x="60" y="232" width="1080" height="228" rx="24" fill="#FFFFFF" fill-opacity=".05" stroke="#9FC5E8" stroke-opacity=".24"/>
    <text x="84" y="262" font-family="{MONO}" font-size="12" letter-spacing="3" fill="#D5E6F5" opacity=".85">CONTRIBUTION PULSE</text>
  </g>
  {ml}{wl}{"".join(hm)}{"".join(insx)}{leg}''')

    # ---- languages
    langs = prof["langs"].most_common()
    top = langs[:6]
    rest = sum(n for _, n in langs[6:])
    if rest:
        top.append(("Other", rest))
    tot = sum(n for _, n in top) or 1
    bx, bw = 84, 1032
    seg, leg2, cx = [], [], bx
    for i, (nm, n) in enumerate(top):
        wd = bw * n / tot
        col = LANG_COLORS[i % len(LANG_COLORS)]
        seg.append(f'<rect class="grow" style="animation-delay:{1.0 + i * .12:.2f}s;transform-origin:{cx}px 0" x="{cx:.1f}" y="540" width="{max(wd - 3, 2):.1f}" height="20" rx="7" fill="{col}"/>')
        cx += wd
        lx = 84 + (i % 4) * 258
        ly = 598 + (i // 4) * 34
        leg2.append(f'<circle cx="{lx + 6}" cy="{ly - 4}" r="6" fill="{col}"/><text x="{lx + 20}" y="{ly}" font-family="{SANS}" font-size="14.5" font-weight="650" fill="#fff">{esc(nm)}</text><text x="{lx + 20 + len(nm) * 9.4 + 14}" y="{ly}" font-family="{MONO}" font-size="12" fill="#B9D0E6">{n} · {n * 100 / tot:.0f}%</text>')
    parts.append(f'''
  <g class="rise" style="animation-delay:.9s">
    <rect x="60" y="480" width="1080" height="176" rx="24" fill="#FFFFFF" fill-opacity=".05" stroke="#9FC5E8" stroke-opacity=".24"/>
    <text x="84" y="512" font-family="{MONO}" font-size="12" letter-spacing="3" fill="#D5E6F5" opacity=".85">LANGUAGES · {prof["repos"]} OWN REPOSITORIES</text>
  </g>
  {"".join(seg)}{"".join(leg2)}''')

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="GitHub statistics for {USER}: {total} contributions in the last 12 months, current streak {cur} days, longest streak {longest} days, {prof["repos"]} repositories, {prof["followers"]} followers.">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#172C49"/><stop offset=".6" stop-color="#1E3858"/><stop offset="1" stop-color="#2B4A70"/></linearGradient>
    <linearGradient id="edge" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{CYAN}"/><stop offset=".5" stop-color="{LILAC}"/><stop offset="1" stop-color="{AMBER}"/></linearGradient>
    <pattern id="grid" width="36" height="36" patternUnits="userSpaceOnUse"><path d="M36 0H0V36" fill="none" stroke="#C7DAF0" stroke-opacity=".06"/></pattern>
    <filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="22"/></filter>
    <style>
      .rise{{animation:rise .8s cubic-bezier(.2,.8,.2,1) both}}
      @keyframes rise{{from{{opacity:0;transform:translateY(18px)}}to{{opacity:1;transform:none}}}}
      .cell{{animation:pop .5s cubic-bezier(.2,.9,.3,1.3) both;transform-box:fill-box;transform-origin:center}}
      @keyframes pop{{from{{opacity:0;transform:scale(.2)}}to{{opacity:1;transform:scale(1)}}}}
      .wave{{animation:wave 6s ease-in-out infinite}}
      @keyframes wave{{0%,100%{{opacity:1}}50%{{opacity:.62}}}}
      .grow{{animation:grow 1.1s cubic-bezier(.2,.8,.2,1) both;transform-box:view-box}}
      @keyframes grow{{from{{transform:scaleX(0);opacity:0}}to{{transform:scaleX(1);opacity:1}}}}
      .breathe{{animation:breathe 2.4s ease-in-out infinite}}
      @keyframes breathe{{0%,100%{{opacity:.35}}50%{{opacity:1}}}}
      .sweep{{animation:sweep 5s linear infinite}}
      @keyframes sweep{{from{{transform:translateX(0)}}to{{transform:translateX(1200px)}}}}
    </style>
    <linearGradient id="sw" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{CYAN}" stop-opacity="0"/><stop offset=".5" stop-color="{CYAN}" stop-opacity=".9"/><stop offset="1" stop-color="{LILAC}" stop-opacity="0"/></linearGradient>
  </defs>
  <rect width="{W}" height="{H}" rx="28" fill="url(#bg)"/>
  <rect width="{W}" height="{H}" rx="28" fill="url(#grid)"/>
  <circle cx="1040" cy="60" r="150" fill="{CYAN}" opacity=".10" filter="url(#blur)"/>
  <circle cx="120" cy="640" r="140" fill="{LILAC}" opacity=".12" filter="url(#blur)"/>
  <clipPath id="top"><rect width="{W}" height="6" rx="3"/></clipPath>
  <g clip-path="url(#top)"><rect class="sweep" x="-300" y="0" width="300" height="3" fill="url(#sw)"/></g>
  <g font-family="{MONO}" font-size="13" letter-spacing="3" fill="#D5E6F5" opacity=".8">
    <text x="60" y="52">GITHUB IN NUMBERS</text>
    <text x="1140" y="52" text-anchor="end">@{USER.upper()} · SYNCED DAILY</text>
  </g>
  {"".join(parts)}
</svg>
'''
    return svg


def main():
    cells = fetch_calendar()
    prof = fetch_profile()
    svg = build(cells, prof)
    out = os.path.abspath(OUT)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"wrote {out} ({len(svg)} bytes) — source={prof['source']}, repos={prof['repos']}, followers={prof['followers']}, langs={dict(prof['langs'])}")


if __name__ == "__main__":
    main()
