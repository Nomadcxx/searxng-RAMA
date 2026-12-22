#!/usr/bin/python3 -I
"""Move a searxng-rama settings file from the 1.2.0 layout to /etc/searxng-rama.

Up to RAMA 1.2.0 the AUR package kept a full copy of upstream's
searx/settings.yml, secret included, as its live config. pacman never replaced
it, so the engine list went stale and engines upstream had deleted kept failing
to load. From 1.2.1 SearXNG reads the stock defaults and merges
/etc/searxng-rama/settings.yml (use_default_settings) on top.

  history  Run at package build time against the upstream git checkout. Records
           every engine definition, engine list and setting path upstream
           shipped since the first searxng-rama package.
  migrate  Run as root by post_upgrade. Writes only the local changes from the
           old file into the new config. Prints setting paths, never values.

Settings outside the engine list keep their old value whenever it differs from
the new defaults, so a default that upstream changed since the old file was
written (server.method, search.autocomplete) stays as the owner had it. Engine
entries belong to upstream: an entry matching any definition upstream shipped is
dropped so the current default takes over. Only edited or custom entries, and
engines deleted from the old list, are carried over.
"""

import argparse
import copy
import itertools
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import yaml

PLACEHOLDER = "ultrasecretkey"
# The first searxng-rama package was built from upstream master in December
# 2025, so every old settings file derives from a revision current after this.
HISTORY_SINCE = "2025-12-01"
# searx.settings_loader.update_settings replaces these blocks whole.
WHOLE_BLOCKS = ("plugins", "categories_as_tabs")
NOT_SETTINGS = ("engines", "use_default_settings") + WHOLE_BLOCKS
MAX_BYTES = 4 * 1024 * 1024
NOTE = "# Local changes carried over from the settings file used up to RAMA 1.2.0.\n"
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
MISSING = object()


class MigrationError(Exception):
    pass


def canon(value):
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def parse_yaml(text, label):
    try:
        data = yaml.load(text, Loader=LOADER)
    except yaml.YAMLError as e:
        # PyYAML quotes the offending line, which may be the secret.
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise MigrationError(f"{label}: invalid YAML{where}") from None
    if not isinstance(data, dict):
        raise MigrationError(f"{label}: not a settings mapping")
    return data


def read_text(path):
    """Read a regular file, refusing a symlink as the last path component."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        raise MigrationError(f"{path}: {e.strerror}") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise MigrationError(f"{path}: not a regular file")
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise MigrationError(f"{path}: larger than {MAX_BYTES} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise MigrationError(f"{path}: not UTF-8") from None


def leaves(node, path=()):
    """Yield (path, value) per setting; lists and empty mappings are values."""
    if isinstance(node, dict) and node:
        for key, value in node.items():
            yield from leaves(value, path + (str(key),))
    else:
        yield path, node


def plain_settings(cfg):
    return {k: v for k, v in cfg.items() if k not in NOT_SETTINGS}


def lookup(node, path):
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = node[key]
    return node


def assign(node, path, value):
    for key in path[:-1]:
        if not isinstance(node.get(key), dict):
            node[key] = {}
        node = node[key]
    node[path[-1]] = value


def merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def differs(a, b, key):
    return canon(a.get(key, MISSING)) != canon(b.get(key, MISSING))


def engine_names(engines):
    return [e["name"] for e in engines or [] if isinstance(e, dict) and isinstance(e.get("name"), str)]


def cmd_history(args):
    def git(*cmd):
        return subprocess.run(["git", "-C", args.checkout, *cmd], check=True, capture_output=True, text=True).stdout

    log = ["log", "--format=%H", "HEAD", "--", "searx/settings.yml"]
    # The revision already current on HISTORY_SINCE comes first.
    revs = git(*log[:2], "-1", f"--before={HISTORY_SINCE}", *log[2:]).split()
    revs += git(*log[:2], "--reverse", f"--since={HISTORY_SINCE}", *log[2:]).split()
    if not revs:
        raise MigrationError(f"{args.checkout}: no searx/settings.yml history (shallow clone?)")

    defs, name_sets, paths = {}, [], set()
    for rev in revs:
        cfg = parse_yaml(git("show", f"{rev}:searx/settings.yml"), rev)
        for entry in cfg.get("engines") or []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                defs.setdefault(entry["name"], {})[canon(entry)] = entry
        names = frozenset(engine_names(cfg.get("engines")))
        if names not in name_sets:
            name_sets.append(names)
        paths.update(path for path, _ in leaves(plain_settings(cfg)))
        paths.update((block,) for block in WHOLE_BLOCKS if block in cfg)

    all_names = sorted(defs)
    index = {name: i for i, name in enumerate(all_names)}
    json.dump(
        {
            "since": HISTORY_SINCE,
            "revisions": len(revs),
            "names": all_names,
            # Each distinct engine list as a bitmask over "names".
            "engine_lists": [format(sum(1 << index[n] for n in names), "x") for names in name_sets],
            "engines": {name: list(d.values()) for name, d in sorted(defs.items())},
            "paths": sorted(list(p) for p in paths),
        },
        sys.stdout,
        default=str,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return 0


class Report:
    def __init__(self):
        self.lines = []

    def add(self, label, items):
        if items:
            self.lines.append(f"    {label}: {', '.join(items)}")

    def print(self):
        print("\n".join(self.lines) if self.lines else "    nothing to carry over")


def migrate_engines(legacy, vendor, history, engines_dir, report):
    """Return (engine overrides, engines to remove from the defaults)."""

    def loadable(module):
        return isinstance(module, str) and re.fullmatch(r"\w+", module) and (engines_dir / f"{module}.py").is_file()

    current = {e["name"]: e for e in vendor.get("engines") or [] if isinstance(e, dict) and "name" in e}
    stock = {name: list(defs) for name, defs in history["engines"].items()}
    for name, entry in current.items():
        stock.setdefault(name, []).append(entry)

    out, unchanged, edited, custom, gone, lost_keys = [], 0, [], [], [], []
    for entry in legacy.get("engines") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            gone.append("(entry without a name)")
            continue
        name, known = entry["name"], stock.get(entry["name"], [])
        if any(canon(d) == canon(entry) for d in known):
            unchanged += 1
            continue
        if name not in current:
            # Custom, or edited and since removed upstream: keep it only if
            # this SearXNG release still has the module.
            if loadable(entry.get("engine")):
                out.append(entry)
                custom.append(name)
            else:
                gone.append(name)
            continue
        # The closest shipped definition is what the owner started from.
        base = min(known, key=lambda d: sum(differs(d, entry, k) for k in set(d) | set(entry)))
        new = current[name]
        edits = {k: v for k, v in entry.items() if differs(base, entry, k) and differs(new, entry, k)}
        lost_keys += [f"{name}.{k}" for k in base if k not in entry and k in new]
        if "engine" in edits and not loadable(edits["engine"]):
            gone.append(name)
        elif edits:
            out.append({"name": name, **edits})
            edited.append(name)

    remove = []
    old = set(engine_names(legacy.get("engines")))
    if old and not legacy.get("use_default_settings"):
        # A full engine list: the shipped list closest to it is where the owner
        # started, and its names missing from the old file were deleted on
        # purpose. Keep them out of the new defaults too.
        names, best = history["names"], None
        for mask in history["engine_lists"]:
            bits = int(mask, 16)
            shipped = {n for i, n in enumerate(names) if bits >> i & 1}
            if best is None or len(shipped ^ old) <= len(best ^ old):
                best = shipped
        remove = sorted((best - old) & current.keys()) if best else []

    if unchanged:
        report.lines.append(f"    {unchanged} engine entries matched stock SearXNG and now follow the current defaults")
    report.add("engine changes kept", edited)
    report.add("custom engines kept", custom)
    report.add("engines removed from the defaults, as in the old file", remove)
    report.add("not migrated, engine module no longer in SearXNG", gone)
    report.add("removed keys that cannot be expressed as an override (check by hand)", lost_keys)
    return out, remove


def cmd_migrate(args):
    config_path = Path(args.config)
    config_text = read_text(config_path)
    config = parse_yaml(config_text, str(config_path))
    if lookup(config, ("server", "secret_key")) != PLACEHOLDER:
        print(f"    {config_path} is already configured; left unchanged")
        return 0
    legacy = parse_yaml(read_text(args.legacy), "old settings")
    secret = lookup(legacy, ("server", "secret_key"))
    if not isinstance(secret, str) or secret in ("", PLACEHOLDER):
        print("    the old file has no secret key of its own, so it was never configured; nothing to carry over")
        return 0
    vendor = parse_yaml(read_text(args.defaults), str(args.defaults))
    history = json.loads(read_text(args.history))

    report = Report()
    defaults = merge(copy.deepcopy(vendor), plain_settings(config))
    known_paths = {tuple(p) for p in history["paths"]}
    out = copy.deepcopy(config)
    kept, obsolete = [], []
    for path, value in leaves(plain_settings(legacy)):
        default = lookup(defaults, path)
        if default is MISSING and path in known_paths:
            obsolete.append(".".join(path))
        elif default is MISSING or canon(default) != canon(value):
            assign(out, path, value)
            kept.append(".".join(path))
    for block in WHOLE_BLOCKS:
        if block in legacy and canon(legacy[block]) != canon(defaults.get(block)):
            out[block] = legacy[block]
            kept.append(block)
    report.add("settings kept", kept)
    report.add("dropped, no longer a SearXNG setting", obsolete)

    engines, remove = migrate_engines(legacy, vendor, history, Path(args.engines), report)
    if legacy.get("use_default_settings"):
        out["use_default_settings"] = legacy["use_default_settings"]
    elif remove:
        out["use_default_settings"] = {"engines": {"remove": remove}}
    if engines:
        out["engines"] = engines

    header = "".join(itertools.takewhile(lambda line: line.startswith("#"), config_text.splitlines(keepends=True)))
    text = header + NOTE + yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=1000)
    if canon(parse_yaml(text, "migrated settings")) != canon(out):
        raise MigrationError("migrated settings did not survive a YAML round trip")

    # Same owner and mode as the file it replaces, swapped in atomically.
    st = os.stat(config_path)
    tmp = config_path.with_name(f".{config_path.name}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchown(f.fileno(), st.st_uid, st.st_gid)
            os.fchmod(f.fileno(), stat.S_IMODE(st.st_mode))
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, config_path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    report.print()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    hist = sub.add_parser("history", help="print the upstream settings history as JSON")
    hist.add_argument("checkout", help="upstream SearXNG git checkout with full history")
    mig = sub.add_parser("migrate", help="carry local changes from an old settings file into the new config")
    mig.add_argument("--legacy", required=True, help="old full settings file")
    mig.add_argument("--config", required=True, help="new local settings file, rewritten in place")
    mig.add_argument("--defaults", required=True, help="stock searx/settings.yml of this release")
    mig.add_argument("--history", required=True, help="JSON written by the history command")
    mig.add_argument("--engines", required=True, help="searx/engines directory of this release")
    args = parser.parse_args()
    try:
        return cmd_history(args) if args.command == "history" else cmd_migrate(args)
    except MigrationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
