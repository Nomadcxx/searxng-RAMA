![SearXNG RAMA Edition](brand/searxng.webp)

SearXNG fork with a redesigned UI and privacy-first defaults.

<img src="brand/screenshot.png" alt="SearXNG RAMA home" loading="lazy" style="width: 100%; border-radius: 8px;"/>

## Installation

### Arch Linux (AUR)

```bash
yay -S searxng-rama
sudo systemctl enable --now searxng-rama.service
```

Installs with the RAMA theme active. Switch variants any time:

```bash
sudo searxng-rama-theme google-dark   # no argument lists variants
```

Put your own settings in `/etc/searxng-rama/settings.yml` and restart the
service after editing it. SearXNG merges that file over the stock defaults in
`/opt/searxng-rama/searx/settings.yml`, which each upgrade replaces, so you get
new engines and engine fixes without touching your changes.

Upgrading from 1.2.0 or older moves your settings there once. Your secret key
and any setting that differs from the new defaults carry over, along with
engine edits, custom engines and engines you deleted. Engine entries that match
stock SearXNG follow upstream from then on. The upgrade lists what it kept and
saves the old file, readable by root only, as
`/etc/searxng-rama/settings.yml.legacy`.

### Docker / Docker Compose

```bash
RAMA_THEME=google-dark docker compose up -d
# or plain docker:
docker build -t searxng-rama .
docker run -d --name searxng-rama -p 8855:8855 -e RAMA_THEME=rama searxng-rama
```

Set `RAMA_THEME` in your Compose `.env` file to keep the selection across
deployments. After changing it, run `docker compose up -d` to recreate the
container with the new value. `docker compose restart` reuses the container's
existing environment. Check the startup line in
`docker compose logs searxng-rama` for `RAMA theme: google-dark`.

Each container generates its own secret key unless you pin one with
`-e SEARXNG_SECRET=<hex>`.

### Debian / Ubuntu / Fedora

```bash
curl -fsSL https://raw.githubusercontent.com/Nomadcxx/searxng-RAMA/main/install.sh | sudo bash
```

The script installs dependencies, builds every theme variant, and launches the
TUI installer. Re-run the installer to switch theme or uninstall.

### Build from source

```bash
git clone https://github.com/Nomadcxx/searxng-RAMA.git
cd searxng-RAMA
go build -o rama-installer ./cmd/rama-installer/
sudo ./rama-installer
```

Every path ends the same way: <http://localhost:8855>.

## Theme variants

Three variants, built once at install time: **rama** (dark, default),
**google-light**, **google-dark**. Each ships as a pre-built CSS bundle
(`sxng-{ltr,rtl}.<variant>.min.css`); switching publishes the chosen bundle and
restarts the service. All three share the RAMA layout and branding.
**google-dark** uses a charcoal palette and blue accents on the selected
category and the XNG capsule.

<div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; margin: 20px 0;">
  <img src="brand/screenshot_search.png" alt="SearXNG RAMA results" loading="lazy" style="width: 100%; border-radius: 8px;"/>
  <img src="brand/screenshot_preferences.png" alt="SearXNG RAMA preferences" loading="lazy" style="width: 100%; border-radius: 8px;"/>
</div>

## Details

- Everything lives in `/opt/searxng-rama`: Python venv, SearXNG source with the
  theme compiled in, systemd service on port 8855. The AUR package keeps your
  settings and secret key in `/etc/searxng-rama/settings.yml`
- Redesign covers home, results, preferences, stats and info pages;
  `design.md` holds the locked design system
- Self-hosted fonts (Inter + JetBrains Mono), no CDN calls
- Per-machine secret key, hardened systemd unit (`PrivateTmp`,
  `NoNewPrivileges`)
- WCAG AA contrast on every text/surface pair, enforced by
  `docs/redesign/check-contrast.py`

## Uninstall

- **AUR**: `sudo pacman -R searxng-rama`
- **Bare metal**: run the installer again and choose uninstall
- **Docker**: `docker compose down`

## Requirements

Each install path installs its own dependencies. For manual builds: Go ≥ 1.21,
Python ≥ 3.10 and a distro or NodeSource package for Node 24. Vite also
accepts Node 20.19+ on the 20.x branch and Node 22.12 or later.
