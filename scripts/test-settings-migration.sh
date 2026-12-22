#!/usr/bin/env bash
# Regression check for the AUR settings move to /etc/searxng-rama
# (scripts/migrate-settings.py and the helpers in searxng-rama.install).
#
# Usage: bash scripts/test-settings-migration.sh <searxng-git-checkout>
#
# The checkout needs full history: the old settings come from upstream
# 0909dbc (25 July 2026), the base of the 1.2.0-era packages. Secrets are
# synthetic. Needs python3 with PyYAML.
set -euo pipefail

[ $# -eq 1 ] || { echo "Usage: $0 <searxng-git-checkout>" >&2; exit 2; }
upstream="$(cd "$1" && pwd)"
repo="$(cd "$(dirname "$0")/.." && pwd)"
old_rev=0909dbc9efb2c6e93e2ad51e60e66417ab291710
secret=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "ok - $*"; }

git -C "$upstream" cat-file -e "$old_rev:searx/settings.yml" 2>/dev/null \
    || fail "$upstream lacks $old_rev (shallow clone?)"

# Bare or not: take the stock defaults and engine modules from HEAD.
mkdir -p "$work/lib" "$work/vendor"
cp "$repo/scripts/migrate-settings.py" "$work/lib/"
python3 -I "$repo/scripts/migrate-settings.py" history "$upstream" > "$work/lib/settings-history.json"
git -C "$upstream" archive HEAD searx/settings.yml searx/engines | tar -x -C "$work/vendor"
mv "$work/vendor/searx/settings.yml" "$work/vendor/searx/engines" "$work/vendor/"

# A 1.2.0-era live file: the old package's sed edits, a key from post_install
# and the json output format the maintainer enabled.
git -C "$upstream" show "$old_rev:searx/settings.yml" \
    | sed -e 's/port: 8888/port: 8855/' \
          -e 's/bind_address: "127.0.0.1"/bind_address: "0.0.0.0"/' \
          -e 's/instance_name: "SearXNG"/instance_name: "SearXNG RAMA Edition"/' \
          -e "s/secret_key: \"ultrasecretkey\"/secret_key: \"$secret\"/" \
    | python3 -I -c '
import sys, yaml
text = sys.stdin.read()
assert yaml.safe_load(text)["search"]["formats"] == ["html"]
sys.stdout.write(text.replace("formats:\n    - html\n", "formats:\n    - html\n    - json\n", 1))
' > "$work/july.yml"

# shellcheck source=/dev/null
. "$repo/searxng-rama.install"
_rama_lib="$work/lib"

# Lay out an installed 1.2.0 tree under $1 with $2 as the live settings.
old_tree() {
    _rama_opt="$1/opt"
    _rama_etc="$1/etc"
    mkdir -p "$_rama_opt/searx"
    cp "$2" "$_rama_opt/searx/settings.yml"
    ln -s "$work/vendor/engines" "$_rama_opt/searx/engines"
}

# What pacman does when the new package lands: the old backup file becomes
# .pacsave, stock defaults replace it and the /etc template appears.
pacman_upgrade() {
    mv "$_rama_opt/searx/settings.yml" "$_rama_opt/searx/settings.yml.pacsave"
    cp "$work/vendor/settings.yml" "$_rama_opt/searx/settings.yml"
    install -Dm640 "$repo/config/settings.yml" "$_rama_etc/settings.yml"
}

upgrade() {
    _rama_save_legacy
    pacman_upgrade
    _rama_migrate_legacy > "$1" 2>&1
    _rama_secret >> "$1"
}

# Assertions run against the merged result: stock defaults + /etc file.
check() {
    python3 -I - "$_rama_etc/settings.yml" "$work/vendor/settings.yml" "$work/vendor/engines" "$@" <<'EOF'
import sys, yaml
from pathlib import Path

conf_path, vendor_path, engines_dir, *checks = sys.argv[1:]
conf = yaml.safe_load(open(conf_path))
vendor = yaml.safe_load(open(vendor_path))
names = {e["name"] for e in vendor["engines"]}
uds = conf.get("use_default_settings")
remove = set(uds.get("engines", {}).get("remove", [])) if isinstance(uds, dict) else set()
assert uds, "use_default_settings must be set"
engines = conf.get("engines", [])
# No engine outside the defaults may point at a module SearXNG no longer has.
for e in engines:
    if e["name"] not in names:
        assert (Path(engines_dir) / f"{e['engine']}.py").is_file(), e["name"]
assert remove <= names
env = {"conf": conf, "engines": {e["name"]: e for e in engines}, "remove": remove}
for expr in checks:
    assert eval(expr, env), expr
EOF
}

# 1. The maintainer's case: July defaults with a single local edit.
old_tree "$work/july" "$work/july.yml"
upgrade "$work/july.log"
check \
    "conf['server']['secret_key'] == '$secret'" \
    "conf['server']['method'] == 'POST'" \
    "conf['server']['port'] == 8855 and conf['server']['bind_address'] == '0.0.0.0'" \
    "conf['general']['instance_name'] == 'SearXNG RAMA Edition'" \
    "conf['search'] == {'formats': ['html', 'json'], 'autocomplete': ''}" \
    "'outgoing' not in conf and 'engines' not in conf and conf['use_default_settings'] is True" \
    || fail "July defaults migrated wrongly"
grep -q "outgoing.pool_maxsize" "$work/july.log" || fail "obsolete setting not reported"
! grep -q "$secret" "$work/july.log" || fail "secret printed"
[ ! -e "$_rama_etc/settings.yml.pending" ] || fail "pending copy left behind"
[ ! -e "$_rama_opt/searx/settings.yml.pacsave" ] || fail "world-readable .pacsave left in /opt"
cmp -s "$_rama_etc/settings.yml.legacy" "$work/july.yml" || fail "legacy copy differs"
[ "$(stat -c %a "$_rama_etc/settings.yml.legacy")" = 600 ] || fail "legacy copy not 0600"
[ "$(stat -c %a "$_rama_etc/settings.yml")" = 640 ] || fail "config mode changed"
pass "July defaults keep secret and local settings, drop every stock engine entry"

# 2. Repeated upgrade: nothing is saved, migrated or rewritten again.
cp "$_rama_etc/settings.yml" "$work/july.migrated"
_rama_save_legacy
[ ! -e "$_rama_etc/settings.yml.pending" ] || fail "second upgrade saved the stock defaults"
cp "$work/vendor/settings.yml" "$_rama_opt/searx/settings.yml"
_rama_migrate_legacy
_rama_secret
python3 -I "$work/lib/migrate-settings.py" migrate --legacy "$work/july.yml" \
    --config "$_rama_etc/settings.yml" --defaults "$work/vendor/settings.yml" \
    --history "$work/lib/settings-history.json" --engines "$work/vendor/engines" > /dev/null
cmp -s "$_rama_etc/settings.yml" "$work/july.migrated" || fail "repeated upgrade changed the config"
pass "repeated upgrade leaves /etc/searxng-rama/settings.yml alone"

# 3. Custom settings: engine edits, custom engines, a deleted engine and an
# edit to an engine upstream has since removed.
python3 -I - "$work/july.yml" > "$work/custom.yml" <<'EOF'
import sys, yaml
cfg = yaml.safe_load(open(sys.argv[1]))
cfg["valkey"]["url"] = "valkey://localhost:6379/0"
cfg["general"]["rama_local_note"] = "kept"
engines = {e["name"]: e for e in cfg["engines"]}
engines["bing"]["timeout"] = 9.0
engines["reddit"]["timeout"] = 7.0
cfg["engines"] = [e for e in cfg["engines"] if e["name"] != "yahoo"]
cfg["engines"] += [
    {"name": "local wiki", "engine": "mediawiki", "shortcut": "lw", "base_url": "https://wiki.example.org/"},
    {"name": "gone", "engine": "no_such_engine", "shortcut": "gn"},
]
yaml.safe_dump(cfg, sys.stdout, sort_keys=False)
EOF
old_tree "$work/custom" "$work/custom.yml"
upgrade "$work/custom.log"
check \
    "conf['server']['secret_key'] == '$secret'" \
    "conf['valkey'] == {'url': 'valkey://localhost:6379/0'}" \
    "conf['general']['rama_local_note'] == 'kept'" \
    "set(engines) == {'bing', 'local wiki'}" \
    "engines['bing'] == {'name': 'bing', 'timeout': 9.0}" \
    "engines['local wiki']['base_url'] == 'https://wiki.example.org/'" \
    "remove == {'yahoo'}" \
    || fail "custom settings migrated wrongly"
grep -q "no longer in SearXNG: reddit, gone$" "$work/custom.log" || fail "dropped engines not reported"
pass "custom engine edits, custom engines and deleted engines survive; dead modules do not"

# 4. Fresh install: the template gets a key of its own, once.
_rama_etc="$work/fresh/etc"
install -Dm640 "$repo/config/settings.yml" "$_rama_etc/settings.yml"
_rama_secret > /dev/null
key="$(python3 -I -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["server"]["secret_key"])' "$_rama_etc/settings.yml")"
[[ "$key" =~ ^[0-9a-f]{64}$ ]] || fail "fresh install key not generated"
cp "$_rama_etc/settings.yml" "$work/fresh.yml"
_rama_secret
cmp -s "$_rama_etc/settings.yml" "$work/fresh.yml" || fail "key regenerated"
pass "fresh install generates a per-machine key once"

# 5. A malformed old file fails safely: the error hides the secret and the new
# config still gets a key.
printf 'server:\n  secret_key: "%s\n  bad: [\n' "$secret" > "$work/broken.yml"
old_tree "$work/broken" "$work/broken.yml"
upgrade "$work/broken.log"
grep -q "invalid YAML" "$work/broken.log" || fail "malformed file not reported"
! grep -q "$secret" "$work/broken.log" || fail "secret printed on error"
check "conf['server']['secret_key'] not in ('ultrasecretkey', '$secret')" || fail "no key after failed migration"
[ "$(stat -c %a "$_rama_etc/settings.yml.legacy")" = 600 ] || fail "legacy copy not 0600"
pass "malformed old file: key generated, old file kept root-only, secret not printed"

# 6. A symlinked old file is not followed.
mkdir -p "$work/link/opt/searx"
_rama_opt="$work/link/opt"
_rama_etc="$work/link/etc"
ln -s "$work/july.yml" "$_rama_opt/searx/settings.yml"
_rama_save_legacy 2> "$work/link.log"
[ ! -e "$_rama_etc/settings.yml.pending" ] || fail "followed a symlink"
pass "symlinked old file is refused"

echo "All settings migration checks passed."
