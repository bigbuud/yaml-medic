# YAML Medic

A tiny self-hosted web app: **paste broken YAML, copy the repaired version.**

Built for [Homepage](https://gethomepage.dev) `services.yaml` files that keep breaking
because of tabs and wrong indentation (typically after pasting widget examples from docs),
but it also has a generic whitespace-only mode.

- Runs on port **2222**
- Dutch UI, dark/light aware, works on plain `http://` on your LAN (copy button has a fallback)
- Valid YAML is **never modified**
- Shows exactly which lines were changed, and warns about odd Homepage structure
  (widget without `type`, duplicate service names, unknown keys)
- Nothing is stored or logged; requests are handled in memory

## What it repairs

| Mode | Fixes |
| --- | --- |
| Homepage | everything below + re-indents by content: group `0`, service `4`, keys `8`, widget keys `10` |
| Generic | tabs → spaces, BOM, CRLF line endings, non-breaking spaces, trailing whitespace |

The result is only offered when it parses as valid YAML. If it cannot be repaired you get the
parser error with line and column.

> The Homepage re-indent is a heuristic based on the usual `services.yaml` layout. Deeply nested
> structures inside widgets may need a manual look - the "changes" list shows what was touched.

## Run it

### Docker Compose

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

The GitHub workflow in `.github/workflows/ci.yml` runs the tests and, on pushes to `main`,
publishes `ghcr.io/<owner>/yaml-medic:latest`. Use that image in `docker-compose.yml`
(e.g. in Dockhand / Portainer on a NAS).

## API

```bash
curl -s localhost:2222/api/fix \
  -H 'Content-Type: application/json' \
  -d '{"yaml": "a:\n\tb: 1\n", "mode": "generic"}'
```

Response: `status` (`valid` | `fixed` | `failed`), `fixed`, `error`, `warnings`, `changes`, `changes_total`.

## Development

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Security note

There is no authentication. Keep it on your LAN and do not expose it to the internet.
Config files often contain API keys and passwords - this app does not store them, but be
careful where you paste them.

## License

MIT
