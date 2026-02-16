# gridstatus-tui

A terminal UI for exploring real-time US energy market data, powered by the [GridStatus API](https://www.gridstatus.io/).

Built with [Textual](https://textual.textualize.io/) and [textual-plotext](https://github.com/Textualize/textual-plotext).

## Screenshots

### Fuel Mix
Stacked bar chart of generation by fuel type.

![Fuel Mix](docs/screenshots/fuel-mix.svg)

### Load
Load, load forecast, and net load over time.

![Load](docs/screenshots/load.svg)

### Renewables
Wind, solar, and total renewable generation with peak percentage.

![Renewables](docs/screenshots/renewables.svg)

### ISOs Latest
Summary table of load, price, and primary source across all ISOs with color-coded prices and freshness.

![ISOs Latest](docs/screenshots/isos-latest.svg)

### LMP Prices
Real-time and day-ahead locational marginal prices with a location selector.

![LMP Prices](docs/screenshots/lmp-prices.svg)

## Features

- **Fuel Mix** — Stacked bar chart of generation by fuel type
- **Load** — Load, forecast, and net load line chart
- **Renewables** — Wind and solar breakdown with peak renewable percentage
- **ISOs Latest** — Color-coded summary table across all ISOs
- **LMP Prices** — Real-time and day-ahead LMP with location selector
- **Date Navigation** — Browse historical data day by day
- **Keyboard Driven** — Full keyboard navigation for ISOs, tabs, and dates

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
| `Tab` / `Shift+Tab` | Next / previous tab |
| `←` / `→` | Previous / next ISO |
| `1`–`8` | Switch ISO directly |
| `[` / `]` | Previous / next day |
| `t` | Jump to today |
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
