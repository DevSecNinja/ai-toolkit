#!/usr/bin/env python3
"""Home Assistant monthly release review helper.

Compares the installed HA Core version with the latest stable release, fetches the
release notes for every monthly release in between (raw Markdown from the
home-assistant.io repo), and matches breaking changes and integration improvements
against the integrations this installation uses.

Stdlib only. Usage:
  release_review.py --installed 2026.11.3 [--domains-file d.txt] [--config-dir PATH]
                    [--release 2026.12] [--board generic-x86-64]
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

VERSION_URL = "https://version.home-assistant.io/stable.json"
RAW_POST = ("https://raw.githubusercontent.com/home-assistant/home-assistant.io/"
            "current/source/_posts/{y}-{m:02d}-{d:02d}-release-{y}{m}.markdown")
BLOG_URL = "https://www.home-assistant.io/blog/{y}/{m:02d}/{d:02d}/release-{y}{m}/"

# Entity platforms/building blocks: almost every install has them, so a link to
# these alone does not prove the user is affected.
GENERIC = {
    "alarm_control_panel", "binary_sensor", "button", "calendar", "camera", "climate",
    "conversation", "cover", "date", "datetime", "device_tracker", "event", "fan",
    "homeassistant", "humidifier", "image", "infrared", "input_boolean", "input_button",
    "input_datetime", "input_number", "input_select", "input_text", "lawn_mower", "light",
    "lock", "media_player", "notify", "number", "remote", "scene", "script", "select",
    "sensor", "siren", "stt", "switch", "text", "time", "todo", "tts", "update", "vacuum",
    "valve", "wake_word", "water_heater", "weather", "automation", "timer_list",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ha-release-review"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def parse_version(v):
    m = re.match(r"(\d{4})\.(\d{1,2})(?:\.(\d+))?$", v.strip())
    if not m or not 1 <= int(m[2]) <= 12:
        sys.exit(f"Cannot parse stable version: {v!r}")
    return int(m[1]), int(m[2]), int(m[3] or 0)


def months_between(a, b):
    """Monthly releases after a (exclusive) up to b (inclusive)."""
    y, m = a
    out = []
    while (y, m) < b:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        out.append((y, m))
    return out


def find_post(y, m):
    for d in range(1, 15):
        text = get(RAW_POST.format(y=y, m=m, d=d))
        if text:
            return d, text
    return None, None


def clean(s):
    s = re.sub(r'{%\s*term\s+"[^"]*"\s+"([^"]*)"\s*%}', r"\1", s)
    s = re.sub(r'{%\s*term\s+"?([^"%]*?)"?\s*%}', r"\1", s)
    s = re.sub(r"{%[^%]*%}", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"^\[[^\]]+\]:\s*\S+\s*$", "", s, flags=re.M)
    s = re.sub(r"\(\[@[^)]*\)(\s*\(\[[^)]*\]\))*", "", s)
    s = re.sub(r",?\s*(added|provided) by \[[^\]]*\](, added by \[[^\]]*\])?,?", "", s)
    s = re.sub(r"\s*Thanks, (\[@[^\]]+\],?\s*(and\s*)?)+!", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def section(md, heading_re, level=2):
    m = re.search(rf"^{'#' * level} {heading_re}\s*$", md, flags=re.M)
    if not m:
        return ""
    nxt = re.search(rf"^#{{1,{level}}} ", md[m.end():], flags=re.M)
    return md[m.end(): m.end() + nxt.start()] if nxt else md[m.end():]


def domains_in(text, refmap):
    found = set(re.findall(r"/integrations/([a-z0-9_]+)", text))
    for label in re.findall(r"\[([^\]@#][^\]]*)\]", text):
        if label in refmap:
            found.add(refmap[label])
    return found


PACKAGES_RE = re.compile(r"^\s+packages:\s*!(include_dir_named|include_dir_merge_named|include)\s+(\S+)", re.M)


def package_files(base, conf):
    """(file, key indent) pairs for `homeassistant: packages:` includes, plus gaps."""
    files, gaps = [], []
    for kind, target in PACKAGES_RE.findall(conf):
        path = base / target.strip("'\"")
        if kind == "include":
            found = [path] if path.is_file() else []
        else:
            found = sorted(path.rglob("*.yaml")) if path.is_dir() else []
        if not found:
            gaps.append(f"packages: !{kind} {target} (not found)")
        # merge_named/include files nest domains under a package name.
        files += [(f, "  " if kind != "include_dir_named" else "") for f in found]
    for line in re.findall(r"^\s+packages:.*$", conf, flags=re.M):
        if not PACKAGES_RE.search(line):
            gaps.append(f"unsupported packages declaration: {line.strip()}")
    return files, gaps


def yaml_domains(config_dir):
    """Top-level keys and platform: values from configuration.yaml, packages and integrations/."""
    if not config_dir:
        return set(), []
    base = Path(config_dir).expanduser()
    conf_path = base / "configuration.yaml"
    conf = conf_path.read_text(errors="ignore") if conf_path.exists() else ""
    pkgs, gaps = package_files(base, conf)
    files = [(conf_path, ""), *pkgs] + [(f, "") for f in sorted((base / "integrations").glob("*.yaml"))]
    doms = set()
    for f, indent in files:
        if not f.exists():
            continue
        txt = f.read_text(errors="ignore")
        doms |= set(re.findall(rf"^{indent}([a-z_][a-z0-9_]*):", txt, flags=re.M))
        doms |= set(re.findall(r"^\s*-?\s*platform:\s*([a-z0-9_]+)", txt, flags=re.M))
        if f.parent.name == "integrations":
            doms.add(f.stem)
    return doms, gaps


def review(y, m, installed, yaml_doms):
    d, md = find_post(y, m)
    ver = f"{y}.{m}"
    if not md:
        print(f"\n## {ver}: release notes NOT FOUND (tried {y}-{m:02d}-01..14).")
        return
    used = installed | yaml_doms
    refmap = dict(re.findall(r"^\[([^\]]+)\]:\s*/integrations/([a-z0-9_]+)/?\s*$", md, flags=re.M))
    title = re.search(r'^title:\s*"?(.*?)"?\s*$', md, flags=re.M)
    desc = re.search(r'^description:\s*"?(.*?)"?\s*$', md, flags=re.M)
    print(f"\n## {ver} — {title[1] if title else ''}")
    print(f"URL: {BLOG_URL.format(y=y, m=m, d=d)}")
    if desc:
        print(f"Summary: {desc[1]}")

    print("\n### HEADLINE SECTIONS (feature candidates)")
    body = md.split("\n## Integrations", 1)[0]
    for h in re.finditer(r"^(##|###) (.+)$", body, flags=re.M):
        sec = section(md, re.escape(h[2]), level=len(h[1]))
        paras = [p for p in clean(sec).split("\n\n") if p and not p.startswith(("!", "|", "#"))]
        print(f"- {h[2]}: {' '.join(paras[0].split())[:400] if paras else ''}")
    other = section(md, r"Other noteworthy changes")
    for b in re.findall(r"^- (.+)$", clean(other.split("\n### ", 1)[0]), flags=re.M):
        print(f"- (other) {b[:300]}")
    for h in re.findall(r"^#{3,4} (.+)$", other, flags=re.M):
        print(f"- (other section) {h}")

    print("\n### BREAKING CHANGES")
    bic = section(md, r"Backward-incompatible changes")
    blocks = re.findall(r'{%\s*details\s+"([^"]+)"\s*%}(.*?){%\s*enddetails\s*%}', bic, flags=re.S)
    affected, check, general, rest = [], [], [], []
    for name, text in blocks:
        doms = domains_in(name + text, refmap)
        hit = sorted(x for x in doms if x in used and x not in GENERIC)
        generic = sorted(x for x in doms if x in GENERIC)
        custom = "custom integration" in name.lower()
        if hit or custom:
            affected.append((name, hit, custom, text))
        elif generic:
            check.append((name, generic, text))
        elif not doms:
            general.append((name, text))
        else:
            rest.append(name)
    print(f"LIKELY_AFFECTS_YOU ({len(affected)}) — confirm usage with live HA before calling it confirmed:")
    for name, hit, custom, text in affected:
        why = ", ".join(hit + (["custom-integrations"] if custom else []))
        yaml_only = [x for x in hit if x in yaml_doms and x not in installed]
        tag = f" (YAML-configured: {', '.join(yaml_only)})" if yaml_only else ""
        print(f"\n#### {name}  [matched: {why}{tag}]\n{clean(text)}")
    print(f"\nCHECK_ENTITY_PLATFORM ({len(check)}) — only generic platforms matched; "
          "verify the user has the named integration:")
    for name, generic, text in check:
        print(f"- {name} [{', '.join(generic)}]: {' '.join(clean(text).split())[:300]}")
    print(f"\nGENERAL_CHANGES ({len(general)}) — no integration linked (Core or cross-cutting); "
          "may affect any install, review each:")
    for name, text in general:
        print(f"- {name}: {' '.join(clean(text).split())[:300]}")
    print(f"\nNO_MATCH ({len(rest)}): {', '.join(rest)}")

    print("\n### IMPROVEMENTS TO YOUR INTEGRATIONS")
    imp = section(md, r"Noteworthy improvements to existing integrations", level=3)
    for bullet in re.findall(r"^\s*- (.+)$", imp, flags=re.M):
        hit = sorted(d for d in domains_in(bullet, refmap) if d in used)
        if hit:
            print(f"- [{', '.join(hit)}] {' '.join(clean(bullet).split())}")

    ui = section(md, r"Now available to set up from the UI", level=3)
    names = [n for n in re.findall(r"^- \*\*\[([^\]]+)\]\*\*", ui, flags=re.M) if refmap.get(n) in yaml_doms]
    if names:
        print(f"\n### NOW UI-CONFIGURABLE (you configure these in YAML): {', '.join(names)}")

    print("\n### REMOVED INTEGRATIONS")
    bye = section(md, r"Farewell to the following", level=3)
    print("(domains are guessed from display names; verify every removal against your domains manually)")
    for name, text in re.findall(r"^\s*- \*\*(.+?)\*\*(.*)$", bye, flags=re.M):
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        linked = domains_in(name + text, refmap) & used
        near = sorted(d for d in used - GENERIC if len(d) > 3 and d != slug and d in slug)
        if linked or slug in used:
            flag = f"  <-- YOU USE THIS ({', '.join(sorted(linked | ({slug} & used)))})"
        elif near:
            flag = f"  <-- POSSIBLY YOU ({', '.join(near)}; name-based guess)"
        else:
            flag = ""
        print(f"- {name} {' '.join(clean(text).split())[:200]}{flag}")

    print("\n### NEW INTEGRATIONS")
    new = section(md, r"New integrations", level=3)
    for name, text in re.findall(r"^- \*\*\[([^\]]+)\]\*\*(.*?)(?=^- \*\*|\Z)", new, flags=re.M | re.S):
        if "provided by" in text:
            continue
        print(f"- {name}: {' '.join(clean(text).split())[:220]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--installed", required=True, help="Installed HA Core version, e.g. 2026.11.3")
    ap.add_argument("--domains-file", help="Newline/comma separated integration + entity domains in use")
    ap.add_argument("--config-dir", help="Backup config repo, scanned for YAML-configured domains")
    ap.add_argument("--release", help="Review this monthly release (YYYY.M) instead of auto-detecting")
    ap.add_argument("--board", default="default", help="Key in stable.json 'homeassistant' map")
    a = ap.parse_args()

    iy, im, ip = parse_version(a.installed)
    stable = json.loads(get(VERSION_URL))
    feed = stable["homeassistant"]
    if a.board not in feed:
        sys.exit(f"Unknown --board {a.board!r}; stable.json keys: {', '.join(sorted(feed))}")
    latest = feed[a.board]
    ly, lm, lp = parse_version(latest)
    print(f"INSTALLED: {a.installed}\nLATEST_STABLE ({a.board}): {latest}")

    targets = [parse_version(a.release)[:2]] if a.release else months_between((iy, im), (ly, lm))
    if not targets:
        status = "patch update available" if (ly, lm, lp) > (iy, im, ip) else "up to date"
        print(f"NEW_MAJOR: no ({status})")
        return
    print(f"NEW_MAJOR: {'yes' if not a.release else 'manual review'} — "
          f"{', '.join(f'{y}.{m}' for y, m in targets)}")

    installed = set()
    if a.domains_file:
        installed = {x.strip() for x in re.split(r"[,\s]+", Path(a.domains_file).read_text()) if x.strip()}
    yaml_doms, gaps = yaml_domains(a.config_dir)
    print(f"DOMAINS: {len(installed)} from live HA, {len(yaml_doms)} from YAML backup")
    for gap in gaps:
        print(f"YAML_SCAN_GAP: {gap}")

    for y, m in targets:
        review(y, m, installed, yaml_doms)


if __name__ == "__main__":
    main()
