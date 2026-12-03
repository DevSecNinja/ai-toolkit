#!/usr/bin/env python3
"""Compare installed Home Assistant automation blueprints with their upstream source_url.

Reports, per blueprint: version change, compatibility problems for the automations
that use it, and new inputs/options introduced upstream.

Usage: compare_blueprints.py CONFIG_DIR
CONFIG_DIR is a local copy of the Home Assistant /config directory (read-only; never modified).
"""
import os
import re
import sys
import urllib.request

import yaml


class TagTolerantSafeLoader(yaml.SafeLoader):
    """SafeLoader that maps Home Assistant tags (!input, !include, ...) to None."""


TagTolerantSafeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def load(text):
    loader = TagTolerantSafeLoader(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def raw_url(url):
    m = re.match(r"https://gist\.github\.com/([^/]+)/([0-9a-f]+)", url)
    if m:
        return f"https://gist.githubusercontent.com/{m[1]}/{m[2]}/raw"
    m = re.match(r"https://github\.com/([^/]+)/([^/]+)/blob/(.+)", url)
    if m:
        return f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{m[3]}"
    return url


def fetch(url):
    if not url.startswith("https://"):
        raise ValueError("only https source_url values are fetched")
    req = urllib.request.Request(raw_url(url), headers={"User-Agent": "ha-blueprint-updates"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def inputs(doc):
    out = {}

    def walk(section):
        for key, val in (section or {}).items():
            if isinstance(val, dict) and isinstance(val.get("input"), dict):
                walk(val["input"])
            else:
                out[key] = val or {}

    section = doc["blueprint"].get("input")
    if section is not None and not isinstance(section, dict):
        raise ValueError("blueprint input is not a mapping")
    walk(section)
    for key, spec in out.items():
        if not isinstance(spec, dict):
            raise ValueError(f"input {key!r} is not a mapping")
    return out


def blueprint_doc(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("blueprint"), dict):
        raise ValueError("not a blueprint YAML file")
    return doc


def options(spec):
    sel = spec.get("selector") or {}
    if "select" in sel:
        return [o["value"] if isinstance(o, dict) else o for o in (sel["select"] or {}).get("options", [])]
    return None


def closed_options(spec):
    """Allowed values, or None when the selector also accepts custom values."""
    sel = (spec.get("selector") or {}).get("select") or {}
    return None if sel.get("custom_value") else options(spec)


def default_of(spec):
    """(has_default, value): a null default differs from no default (required)."""
    return ("default" in spec, spec.get("default"))


def version(doc):
    m = re.search(r"Version:?\**\s*([0-9][0-9.]*)", str(doc["blueprint"].get("description", "")))
    return m[1] if m else "n/a"


def min_ha(doc):
    return (doc["blueprint"].get("homeassistant") or {}).get("min_version")


def short(text, n=200):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:n]


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: compare_blueprints.py CONFIG_DIR")
    config = os.path.expanduser(sys.argv[1])
    bp_root = os.path.join(config, "blueprints", "automation")
    automations = load(open(os.path.join(config, "automations.yaml"), encoding="utf-8")) or []

    for dirpath, _, files in sorted(os.walk(bp_root)):
        for name in sorted(files):
            if not name.endswith(".yaml"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, bp_root)
            old = load(open(path, encoding="utf-8"))
            users = [a for a in automations if (a.get("use_blueprint") or {}).get("path") == rel]
            src = old["blueprint"].get("source_url")
            print(f"\n### {old['blueprint'].get('name')}  [{rel}]")
            print(f"used_by: {len(users)} -> {[a.get('alias') for a in users]}")
            if not src:
                print("status: NO source_url (local/custom blueprint, skip)")
                continue
            try:
                new = blueprint_doc(load(fetch(src)))
                oi, ni = inputs(old), inputs(new)
            except Exception as exc:  # noqa: BLE001
                print(f"status: CANNOT CHECK {src} ({short(exc, 80)}); source is not a raw blueprint file or is gone")
                continue
            same = set(oi) == set(ni) and all(options(oi[k]) == options(ni[k]) for k in oi)
            print(f"version: {version(old)} -> {version(new)} | min_ha: {min_ha(old)} -> {min_ha(new)}")
            print(f"same_inputs_and_options: {same}")
            print(f"removed_inputs: {sorted(set(oi) - set(ni))}")
            print(f"new_required_inputs: {[k for k in ni if k not in oi and 'default' not in ni[k]]}")
            print(f"now_required_inputs: {[k for k in ni if k in oi and 'default' in oi[k] and 'default' not in ni[k]]}")
            print(f"changed_defaults: {[k for k in ni if k in oi and default_of(oi[k]) != default_of(ni[k])]}")
            for a in users:
                given = (a.get("use_blueprint") or {}).get("input") or {}
                problems = []
                for key, val in given.items():
                    if key not in ni:
                        problems.append(f"{key}: input removed")
                        continue
                    opts = closed_options(ni[key])
                    if opts is not None:
                        bad = [v for v in (val if isinstance(val, list) else [val]) if v not in opts]
                        if bad:
                            problems.append(f"{key}: option(s) removed {bad}")
                problems += [f"{k}: required input not set" for k in ni if k not in given and "default" not in ni[k]]
                changed = [
                    (k, oi[k].get("default"), ni[k].get("default"))
                    for k in ni
                    if k in oi and k not in given and "default" in ni[k] and default_of(oi[k]) != default_of(ni[k])
                ]
                print(f"  - {a.get('alias')}: problems={problems or 'none'}; changed_defaults_on_unset={changed or 'none'}")
            for key, spec in ni.items():
                if key not in oi:
                    print(f"  NEW_INPUT {key} | {spec.get('name')} | default={spec.get('default')} | {short(spec.get('description'))}")
                else:
                    added = [o for o in (options(spec) or []) if o not in (options(oi[key]) or [])]
                    if added:
                        print(f"  NEW_OPTIONS {key} | {spec.get('name')} | {added}")


if __name__ == "__main__":
    main()
