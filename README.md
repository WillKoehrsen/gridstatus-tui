# gridstatus-tui

A terminal UI for exploring real-time US energy market data, powered by the [GridStatus API](https://www.gridstatus.io/).

Built with [Textual](https://textual.textualize.io/) and [textual-plotext](https://github.com/Textualize/textual-plotext).

## Features

- **Fuel Mix** — Stacked bar chart of generation by fuel type (last 24 hours)
- **ISOs Latest** — Summary table of load, price, and primary source across all ISOs
- **LMP Prices** — Real-time and day-ahead locational marginal prices with a location selector

Supports all major US ISOs: CAISO, ERCOT, ISONE, MISO, NYISO, PJM, SPP, and IESO.

## Setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
# Clone and install
git clone https://github.com/WillKoehrsen/gridstatus-tui.git
cd gridstatus-tui
uv sync

# Set your API key (get a free one at https://www.gridstatus.io/)
export GRIDSTATUS_API_KEY=your_key_here
```

## Usage

```bash
uv run gridstatus-tui
```

### Keyboard shortcuts

| Key | Action |
|-----|--------|
| `1`–`8` | Switch ISO directly |
| `←` / `→` | Previous / next ISO |
| `r` | Refresh data |
| `q` | Quit |

## Development

```bash
# Install in development mode
uv sync

# Run directly
uv run python -m gridstatus_tui
```

## License

MIT
