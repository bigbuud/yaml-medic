<p align="center"><img src="static/logo.png" width="120" alt="YAML Medic logo"></p>

# YAML Medic

A tiny self-hosted web app: **paste broken YAML, copy the repaired version.**

Made for the YAML you keep in a homelab: **Docker Compose (Dockhand, Portainer, ...), Home Assistant,
ESPHome, Homepage**, Kubernetes, GitHub Actions, or anything else.

- Runs on port **2222**, no database, no accounts
- Dutch UI, dark/light aware, works on plain `http://` on your LAN (copy button has a fallback)
- Detects what kind of file you pasted and shows it ("Herkend: Docker Compose / Dockhand")
- Valid and sensible YAML is **never modified**
- Also catches YAML that parses but is structurally wrong (a flattened compose file, an over-indented port)
- Optional **AI repair** with Google Gemini
- Shows exactly which lines were changed, and warns about things that parse but are probably wrong
- Nothing is stored or logged; requests are handled in memory

## What it repairs

| Problem | Example | Fix |
| --- | --- | --- |
| Tabs / mixed indentation | `<TAB>image: nginx` | re-indented to match the surrounding structure |
| Misaligned keys & list items | `ports:` one space off | snapped to the right level |
| Unquoted templates (Home Assistant) | `message: {{ states('sensor.x') }}` | `message: "{{ states('sensor.x') }}"` |
| Colon inside a plain value | `name: Energy: total` | `name: "Energy: total"` |
| Missing space after colon | `image:nginx` (when it breaks parsing) | `image: nginx` |
| BOM, CRLF, non-breaking spaces, trailing spaces | pasted from Word / chat apps | cleaned |
| Lost or wrong indentation (Compose, Home Assistant) | everything pasted flush left | rebuilt from the meaning of the keys |
| Unclosed quote / bracket, missing colon | `latitude 50.1` | `latitude: 50.1` |
| `*` values that are not aliases | `cron: */5 * * * *` | quoted |
| Markdown fences, curly quotes | copied from chat or docs | removed / straightened |
| Homepage `services.yaml` layout | widget keys at the wrong level | group `0`, service `4`, keys `8`, widget keys `10` |

The result is only offered when it parses as valid YAML. If it cannot be fully repaired you get the
partial repair plus the parser error with line and column.

Multi-line blocks (`|` and `>`, e.g. templates, scripts, ESPHome `!lambda`) are never touched, only
moved along with their parent. Custom tags like `!secret`, `!include` and `!lambda` are understood.

### Warnings (valid YAML, probably not what you want)

- Duplicate keys (the last one silently wins)
- Compose: `- 22:22` ports that YAML reads as a number, services without `image`/`build`, obsolete `version:`
- Homepage: widget without `type`, duplicate service names, unknown keys

> The re-indenting is heuristic. Structure that was ambiguous in the input can end up differently than
> you meant, so check the "changes" list before you paste the result back.

## AI repair (optional)

For files the local rules cannot solve. Create a key in [Google AI Studio](https://aistudio.google.com/apikey)
and put it in a `.env` file next to `docker-compose.yml` (never commit it):

```
GEMINI_API_KEY=your-key
# GEMINI_MODEL=gemini-3.8-flash
```

A **"Repareer met AI"** button then appears. Nothing is sent to Google unless you click it.
Before sending, values of keys such as password, token, key, user and email, credentials in URLs,
private keys and long random strings are replaced by placeholders and put back afterwards.
This is pattern based, so it can miss a secret with an unusual name; hostnames and IP addresses are
sent as they are. The answer is only accepted when it parses, and words that disappeared or appeared
are listed as a warning. On a free-tier key Google may use submitted data to improve its products.

## Run it

### Docker Compose (also works as a stack in Dockhand / Portainer)

```bash
docker compose up -d --build
```

Open <http://localhost:2222>.

### Docker

```bash
docker build -t yaml-medic .
docker run -d --name yaml-medic -p 2222:2222 --restart unless-stopped yaml-medic
```

### Plain Python

```bash
pip install -r requirements.txt
python app.py            # PORT=3333 python app.py to change the port
```

### Prebuilt image

The workflow in `.github/workflows/ci.yml` runs the tests and, on pushes to `main`, publishes
`ghcr.io/<owner>/yaml-medic:latest` (amd64 + arm64). Use that image in `docker-compose.yml`.

## Logo / icon

The logo is served by the app itself:

| URL | Use |
| --- | --- |
| `http://<host>:2222/logo.png` | 512x512 PNG |
| `http://<host>:2222/logo.svg` | scalable SVG |

Files live in `static/` (`logo.svg`, `logo.png`).

**Homepage** (`services.yaml`):

```yaml
- Tools:
    - YAML Medic:
        icon: http://192.168.1.201:2222/logo.png
        href: http://192.168.1.201:2222/
        description: Repareer kapotte YAML
        ping: http://192.168.1.201:2222/
```

Or copy `logo.png` to Homepage's `/app/public/icons/yaml-medic.png` and use `icon: yaml-medic.png`.

**Homepage with Docker labels** (add to the service in `docker-compose.yml`):

```yaml
    labels:
      - homepage.group=Tools
      - homepage.name=YAML Medic
      - homepage.icon=http://192.168.1.201:2222/logo.png
      - homepage.href=http://192.168.1.201:2222/
      - homepage.description=Repareer kapotte YAML
```

Other dashboards (Dashy, Heimdall, Homarr, Portainer, Dockhand, a bookmark) can use the same
`/logo.png` URL as their icon.

## API

```bash
curl -s localhost:2222/api/fix \
  -H 'Content-Type: application/json' \
  -d '{"yaml": "a:\n\tb: 1\n", "mode": "auto"}'
```

`mode`: `auto` (default), `homepage` (force Homepage layout), `generic` (no Homepage-specific repair).

`POST /api/ai` takes the same body and adds `explanation`, `masked` and `model` to the response.

Response: `status` (`valid` | `fixed` | `suspect` | `failed`), `fixed`, `error`, `warnings`, `changes`,
`changes_total`, `kind`, `kind_label`.

## Development

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Security note

There is no authentication. Keep it on your LAN and do not expose it to the internet.
Config files often contain API keys and passwords - this app does not store or log them, but be
careful where you paste them.

## License

MIT
