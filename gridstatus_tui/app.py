"""GridStatus TUI application."""

from datetime import datetime, timedelta, timezone

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    LoadingIndicator,
    Select,
    Static,
    TabbedContent,
    TabPane,
)
from textual import work
from textual_plotext import PlotextPlot

from gridstatus_tui.api import (
    LMPPoint,
    LoadPoint,
    fetch_fuel_mix,
    fetch_isos_latest,
    fetch_lmp,
    fetch_load,
    get_api_key,
    parse_fuel_mix_response,
    parse_isos_latest,
    parse_lmp_response,
    parse_load_response,
)
from gridstatus_tui.constants import (
    DEFAULT_FUEL_COLOR,
    FUEL_COLORS,
    ISO_DEFAULT_LMP_LOCATION,
    ISO_LMP_LOCATIONS,
    ISOS,
)


def _fmt_mw(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:,.0f}"


def _fmt_price(val: float | None) -> str:
    if val is None:
        return "—"
    return f"${val:,.2f}"


def _fmt_source(val: str) -> str:
    return val.replace("_", " ").title() if val else "—"


class GridStatusApp(App):
    """Terminal UI for GridStatus energy market data."""

    TITLE = "GridStatus"
    TAB_IDS = ["tab-fuel-mix", "tab-load", "tab-renewables", "tab-isos-latest", "tab-lmp"]
    CSS = """
    Screen {
        background: $surface;
    }

    #iso-bar {
        height: auto;
        layout: horizontal;
        align: center middle;
        background: $surface-darken-1;
        padding: 0 1;
    }

    .iso-btn {
        min-width: 10;
        margin: 0 1;
    }

    .iso-btn.-active {
        background: $success;
        color: $text;
        text-style: bold;
    }

    #date-bar {
        height: auto;
        layout: horizontal;
        align: center middle;
        padding: 0 1;
    }

    #date-label {
        width: auto;
        padding: 0 2;
    }

    #tabs {
        height: 1fr;
    }

    .fill {
        height: 1fr;
    }

    .center-middle {
        align: center middle;
    }

    .pad-message {
        height: 1fr;
        padding: 2 4;
        text-align: center;
        content-align: center middle;
    }

    #fuel-mix-content {
        height: 1fr;
    }

    #isos-latest-content {
        height: 1fr;
    }

    #load-content {
        height: 1fr;
    }

    #lmp-content {
        height: 1fr;
    }

    #lmp-location-bar {
        height: auto;
        layout: horizontal;
        padding: 0 1;
    }

    #lmp-location-selector {
        width: 40;
    }

    #renewables-content {
        height: 1fr;
    }

    #lmp-chart-container {
        height: 1fr;
    }

    DataTable {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("left", "prev_iso", "Prev ISO"),
        Binding("right", "next_iso", "Next ISO"),
        Binding("1", "iso(0)", "CAISO", show=False),
        Binding("2", "iso(1)", "ERCOT", show=False),
        Binding("3", "iso(2)", "ISONE", show=False),
        Binding("4", "iso(3)", "MISO", show=False),
        Binding("5", "iso(4)", "NYISO", show=False),
        Binding("6", "iso(5)", "PJM", show=False),
        Binding("7", "iso(6)", "SPP", show=False),
        Binding("8", "iso(7)", "IESO", show=False),
        Binding("[", "prev_day", "Prev Day"),
        Binding("]", "next_day", "Next Day"),
        Binding("t", "today", "Today"),
        Binding("tab", "next_tab", "Next Tab", priority=True),
        Binding("shift+tab", "prev_tab", "Prev Tab", priority=True),
    ]

    iso_index: reactive[int] = reactive(0, init=False)
    date_offset: reactive[int] = reactive(0, init=False)

    def __init__(self) -> None:
        super().__init__()
        self._time_labels: list[str] = []
        self._fuel_data: dict[str, list[float]] = {}
        self._fuel_types: list[str] = []
        self._load_points: list[LoadPoint] = []
        self._rt_lmp: list[LMPPoint] = []
        self._dam_lmp: list[LMPPoint] = []
        self._isos_latest_records: list = []
        self._lmp_location: str = ISO_DEFAULT_LMP_LOCATION[ISOS[0]["id"]]

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="iso-bar"):
            for i, iso in enumerate(ISOS):
                btn = Button(iso["name"], id=f"iso-{iso['id']}", classes="iso-btn")
                if i == 0:
                    btn.add_class("-active")
                yield btn
        with Horizontal(id="date-bar"):
            yield Button("◄ Prev", id="date-prev", classes="date-btn")
            yield Static("Last 24 Hours", id="date-label")
            yield Button("Next ►", id="date-next", classes="date-btn", disabled=True)
            yield Button("Today", id="date-today", classes="date-btn", disabled=True)
        with TabbedContent(id="tabs"):
            with TabPane("Fuel Mix", id="tab-fuel-mix"):
                yield Vertical(id="fuel-mix-content")
            with TabPane("Load", id="tab-load"):
                yield Vertical(id="load-content")
            with TabPane("Renewables", id="tab-renewables"):
                yield Vertical(id="renewables-content")
            with TabPane("ISOs Latest", id="tab-isos-latest"):
                yield Vertical(id="isos-latest-content")
            with TabPane("LMP Prices", id="tab-lmp"):
                with Vertical(id="lmp-content"):
                    with Horizontal(id="lmp-location-bar"):
                        yield Select(
                            [],
                            id="lmp-location-selector",
                            prompt="Select location",
                        )
                    yield Vertical(id="lmp-chart-container")
        yield Footer()

    def on_mount(self) -> None:
        self._load_fuel_mix()
        self._load_load()
        self._load_isos_latest()
        self._update_lmp_selector()
        self._load_lmp()

    # --- ISO switching ---

    def watch_iso_index(self, old: int, new: int) -> None:
        for i, iso in enumerate(ISOS):
            btn = self.query_one(f"#iso-{iso['id']}", Button)
            if i == new:
                btn.add_class("-active")
            else:
                btn.remove_class("-active")
        self._load_fuel_mix()
        self._load_load()
        if self._isos_latest_records:
            self._render_isos_latest_table(self._isos_latest_records)
        self._update_lmp_selector()
        self._load_lmp()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("iso-"):
            iso_id = btn_id.removeprefix("iso-")
            for i, iso in enumerate(ISOS):
                if iso["id"] == iso_id:
                    self.iso_index = i
                    break
        elif btn_id == "date-prev":
            self.action_prev_day()
        elif btn_id == "date-next":
            self.action_next_day()
        elif btn_id == "date-today":
            self.action_today()

    def action_iso(self, index: int) -> None:
        if 0 <= index < len(ISOS):
            self.iso_index = index

    def action_prev_iso(self) -> None:
        self.iso_index = (self.iso_index - 1) % len(ISOS)

    def action_next_iso(self) -> None:
        self.iso_index = (self.iso_index + 1) % len(ISOS)

    def action_next_tab(self) -> None:
        tabs = self.query_one(TabbedContent)
        current = tabs.active
        idx = self.TAB_IDS.index(current) if current in self.TAB_IDS else -1
        tabs.active = self.TAB_IDS[(idx + 1) % len(self.TAB_IDS)]

    def action_prev_tab(self) -> None:
        tabs = self.query_one(TabbedContent)
        current = tabs.active
        idx = self.TAB_IDS.index(current) if current in self.TAB_IDS else 0
        tabs.active = self.TAB_IDS[(idx - 1) % len(self.TAB_IDS)]

    def action_refresh(self) -> None:
        self._load_fuel_mix()
        self._load_load()
        self._load_isos_latest()
        self._load_lmp()

    # --- Date navigation ---

    def _get_end_time(self) -> datetime:
        return datetime.now(timezone.utc) - timedelta(days=self.date_offset)

    def _get_date_suffix(self) -> str:
        if self.date_offset == 0:
            return "Last 24 Hours"
        end = self._get_end_time()
        return end.strftime("%b %d, %Y")

    def _update_date_label(self) -> None:
        label = self.query_one("#date-label", Static)
        label.update(self._get_date_suffix())
        at_today = self.date_offset == 0
        self.query_one("#date-next", Button).disabled = at_today
        self.query_one("#date-today", Button).disabled = at_today

    def watch_date_offset(self, old: int, new: int) -> None:
        self._update_date_label()
        self._load_fuel_mix()
        self._load_load()
        self._load_lmp()

    def action_prev_day(self) -> None:
        self.date_offset += 1

    def action_next_day(self) -> None:
        self.date_offset = max(0, self.date_offset - 1)

    def action_today(self) -> None:
        self.date_offset = 0

    # --- Fuel Mix ---

    def _load_fuel_mix(self) -> None:
        if not get_api_key():
            self._show_fuel_mix_message(
                "[bold]Setup Required[/bold]\n\n"
                "Set your GridStatus API key:\n\n"
                "  [bold cyan]export GRIDSTATUS_API_KEY=your_key_here[/bold cyan]\n\n"
                "Get a free key at [bold]gridstatus.io[/bold]\n\n"
                "Then restart the app."
            )
            return
        content = self.query_one("#fuel-mix-content")
        content.remove_children()
        content.mount(Vertical(LoadingIndicator(), classes="fill center-middle"))
        renewables = self.query_one("#renewables-content")
        renewables.remove_children()
        renewables.mount(Vertical(LoadingIndicator(), classes="fill center-middle"))
        self._fetch_fuel_mix()

    @work(exclusive=True, group="fuel-mix")
    async def _fetch_fuel_mix(self) -> None:
        iso = ISOS[self.iso_index]
        try:
            raw = await fetch_fuel_mix(iso["id"], end_time=self._get_end_time())
            time_labels, fuel_data, fuel_types = parse_fuel_mix_response(raw)

            if not time_labels:
                self._show_fuel_mix_message(
                    f"[bold yellow]No fuel mix data for {iso['name']}[/bold yellow]"
                )
                self._show_renewables_message(
                    f"[bold yellow]No renewable data for {iso['name']}[/bold yellow]"
                )
                return

            self._time_labels = time_labels
            self._fuel_data = fuel_data
            self._fuel_types = fuel_types
            self._render_fuel_mix_chart()
            self._render_renewables_chart()

        except Exception as e:
            self._show_fuel_mix_message(f"[bold red]Error:[/bold red] {e}")
            self._show_renewables_message(f"[bold red]Error:[/bold red] {e}")

    def _show_fuel_mix_message(self, text: str) -> None:
        content = self.query_one("#fuel-mix-content")
        content.remove_children()
        content.mount(Static(text, classes="pad-message"))

    def _render_fuel_mix_chart(self) -> None:
        content = self.query_one("#fuel-mix-content")
        content.remove_children()
        chart = PlotextPlot(classes="fill")
        content.mount(chart)
        self.call_after_refresh(self._draw_fuel_mix_chart)

    def _draw_fuel_mix_chart(self) -> None:
        try:
            content = self.query_one("#fuel-mix-content")
            chart = content.query_one(PlotextPlot)
        except Exception:
            return

        plt = chart.plt
        plt.clear_figure()
        plt.theme("dark")

        iso = ISOS[self.iso_index]
        time_labels = self._time_labels
        fuel_data = self._fuel_data
        fuel_types = self._fuel_types

        if not time_labels or not fuel_data:
            return

        # Build series, skipping fuels that are all zeros
        x = list(range(len(time_labels)))
        series_values: list[list[float]] = []
        series_colors: list[tuple[int, int, int]] = []
        series_labels: list[str] = []

        for fuel in fuel_types:
            values = fuel_data.get(fuel, [])
            if not values or all(v == 0 for v in values):
                continue
            series_values.append(values)
            series_colors.append(FUEL_COLORS.get(fuel, DEFAULT_FUEL_COLOR))
            series_labels.append(fuel.replace("_", " ").title())

        if not series_values:
            return

        plt.stacked_bar(
            x,
            series_values,
            labels=series_labels,
            color=series_colors,
            width=1,
        )

        # X-axis: ~12 evenly spaced time labels
        n = len(time_labels)
        step = max(1, n // 12)
        ticks = list(range(0, n, step))
        plt.xticks(ticks, [time_labels[i] for i in ticks])

        plt.title(f"Fuel Mix — {iso['name']} — {self._get_date_suffix()}")
        plt.ylabel("MW")
        plt.xlabel("Time (UTC)")

        chart.refresh()

    # --- Renewables ---

    def _show_renewables_message(self, text: str) -> None:
        content = self.query_one("#renewables-content")
        content.remove_children()
        content.mount(Static(text, classes="pad-message"))

    def _render_renewables_chart(self) -> None:
        content = self.query_one("#renewables-content")
        content.remove_children()
        chart = PlotextPlot(classes="fill")
        content.mount(chart)
        self.call_after_refresh(self._draw_renewables_chart)

    def _draw_renewables_chart(self) -> None:
        try:
            content = self.query_one("#renewables-content")
            chart = content.query_one(PlotextPlot)
        except Exception:
            return

        plt = chart.plt
        plt.clear_figure()
        plt.theme("dark")

        iso = ISOS[self.iso_index]
        time_labels = self._time_labels
        fuel_data = self._fuel_data

        if not time_labels or not fuel_data:
            return

        n = len(time_labels)
        x = list(range(n))

        # Extract renewable fuel series
        wind = fuel_data.get("wind", [0] * n)
        solar = fuel_data.get("solar", [0] * n)
        btm_solar = fuel_data.get("btm_solar", [0] * n)

        # Compute total renewable at each time point
        total_renewable = [
            (wind[i] if i < len(wind) else 0)
            + (solar[i] if i < len(solar) else 0)
            + (btm_solar[i] if i < len(btm_solar) else 0)
            for i in range(n)
        ]

        # Check if there's any renewable data at all
        if all(v == 0 for v in total_renewable):
            self._show_renewables_message(
                f"[bold yellow]No renewable generation data for {iso['name']}[/bold yellow]"
            )
            return

        # Compute total generation and renewable percentage
        total_generation = [0.0] * n
        for fuel_values in fuel_data.values():
            for i in range(min(n, len(fuel_values))):
                total_generation[i] += fuel_values[i]

        renewable_pct = [
            (total_renewable[i] / total_generation[i] * 100)
            if total_generation[i] > 0
            else 0
            for i in range(n)
        ]
        max_pct = max(renewable_pct) if renewable_pct else 0

        # Plot individual renewable lines (skip if all zeros)
        has_series = False
        if wind and not all(v == 0 for v in wind):
            plt.plot(x, wind, label="Wind", color=(39, 110, 14))
            has_series = True
        if solar and not all(v == 0 for v in solar):
            plt.plot(x, solar, label="Solar", color=(255, 255, 0))
            has_series = True
        if btm_solar and not all(v == 0 for v in btm_solar):
            plt.plot(x, btm_solar, label="BTM Solar", color=(255, 233, 68))
            has_series = True

        # Plot total renewables line
        if has_series:
            plt.plot(x, total_renewable, label="Total Renewables", color=(50, 200, 200))

        # X-axis: ~12 evenly spaced time labels
        step = max(1, n // 12)
        ticks = list(range(0, n, step))
        plt.xticks(ticks, [time_labels[i] for i in ticks])

        plt.title(
            f"Renewables — {iso['name']} — {self._get_date_suffix()}"
            f" — Peak {max_pct:.0f}%"
        )
        plt.ylabel("MW")
        plt.xlabel("Time (UTC)")

        chart.refresh()

    # --- Load ---

    def _load_load(self) -> None:
        if not get_api_key():
            return
        content = self.query_one("#load-content")
        content.remove_children()
        content.mount(Vertical(LoadingIndicator(), classes="fill center-middle"))
        self._fetch_load()

    @work(exclusive=True, group="load")
    async def _fetch_load(self) -> None:
        iso = ISOS[self.iso_index]
        try:
            raw = await fetch_load(iso["id"], end_time=self._get_end_time())
            points = parse_load_response(raw)

            if not points:
                self._show_load_message(
                    f"[bold yellow]No load data for {iso['name']}[/bold yellow]"
                )
                return

            self._load_points = points
            self._render_load_chart()

        except Exception as e:
            self._show_load_message(f"[bold red]Error:[/bold red] {e}")

    def _show_load_message(self, text: str) -> None:
        content = self.query_one("#load-content")
        content.remove_children()
        content.mount(Static(text, classes="pad-message"))

    def _render_load_chart(self) -> None:
        content = self.query_one("#load-content")
        content.remove_children()
        chart = PlotextPlot(classes="fill")
        content.mount(chart)
        self.call_after_refresh(self._draw_load_chart)

    def _draw_load_chart(self) -> None:
        try:
            content = self.query_one("#load-content")
            chart = content.query_one(PlotextPlot)
        except Exception:
            return

        plt = chart.plt
        plt.clear_figure()
        plt.theme("dark")

        iso = ISOS[self.iso_index]
        points = self._load_points

        if not points:
            return

        x = list(range(len(points)))

        # Plot Load Forecast first (behind others), dashed gray
        forecast_vals = [p.load_forecast for p in points]
        if any(v is not None for v in forecast_vals):
            y = [v / 1000 if v is not None else None for v in forecast_vals]
            # Replace None with 0 for plotting; plotext doesn't support None
            y_plot = [v if v is not None else 0 for v in y]
            plt.plot(x, y_plot, label="Load Forecast", color=(150, 150, 150))

        # Plot Load, solid blue
        load_vals = [p.load for p in points]
        if any(v is not None for v in load_vals):
            y_plot = [v / 1000 if v is not None else 0 for v in load_vals]
            plt.plot(x, y_plot, label="Load", color=(50, 130, 220))

        # Plot Net Load, solid green
        net_load_vals = [p.net_load for p in points]
        if any(v is not None for v in net_load_vals):
            y_plot = [v / 1000 if v is not None else 0 for v in net_load_vals]
            plt.plot(x, y_plot, label="Net Load", color=(80, 180, 50))

        # X-axis: ~12 evenly spaced time labels
        n = len(points)
        step = max(1, n // 12)
        ticks = list(range(0, n, step))
        plt.xticks(ticks, [points[i].time_label for i in ticks])

        plt.title(f"Load — {iso['name']} — {self._get_date_suffix()}")
        plt.ylabel("GW")
        plt.xlabel("Time (UTC)")

        chart.refresh()

    # --- ISOs Latest ---

    def _load_isos_latest(self) -> None:
        if not get_api_key():
            return
        content = self.query_one("#isos-latest-content")
        content.remove_children()
        content.mount(Vertical(LoadingIndicator(), classes="fill center-middle"))
        self._fetch_isos_latest()

    @work(exclusive=True, group="isos-latest")
    async def _fetch_isos_latest(self) -> None:
        try:
            raw = await fetch_isos_latest()
            records = parse_isos_latest(raw)

            if not records:
                self._show_isos_latest_message(
                    "[bold yellow]No ISOs latest data available[/bold yellow]"
                )
                return

            self._isos_latest_records = records
            self._render_isos_latest_table(records)

        except Exception as e:
            self._show_isos_latest_message(f"[bold red]Error:[/bold red] {e}")

    def _show_isos_latest_message(self, text: str) -> None:
        content = self.query_one("#isos-latest-content")
        content.remove_children()
        content.mount(Static(text, classes="pad-message"))

    def _render_isos_latest_table(self, records) -> None:
        content = self.query_one("#isos-latest-content")
        content.remove_children()

        table = DataTable(zebra_stripes=True)
        content.mount(table)

        table.add_column("ISO", width=8)
        table.add_column("Load (MW)", width=14)
        table.add_column("Net Load (MW)", width=16)
        table.add_column("Price ($/MWh)", width=16)
        table.add_column("Main Source", width=14)
        table.add_column("Updated", width=12)

        for rec in records:
            # Bold ISO name, highlight the currently selected one
            iso_text = Text(rec.iso, style="bold")
            current_iso = ISOS[self.iso_index]["name"]
            if rec.iso == current_iso:
                iso_text = Text(f"● {rec.iso}", style="bold green")

            # Right-align numeric values
            load_text = Text(_fmt_mw(rec.load), justify="right")
            net_load_text = Text(_fmt_mw(rec.net_load), justify="right")

            # Color-code price: green for low, yellow for mid, red for high
            price_str = _fmt_price(rec.lmp)
            if rec.lmp is not None:
                if rec.lmp < 25:
                    price_style = "green"
                elif rec.lmp < 50:
                    price_style = "yellow"
                else:
                    price_style = "red"
            else:
                price_style = "dim"
            price_text = Text(price_str, style=price_style, justify="right")

            source_text = Text(_fmt_source(rec.primary_source))

            # Color-code freshness: green=recent, yellow=stale, dim=old
            time_str = rec.load_time
            if "now" in time_str or "1m" in time_str:
                time_style = "green"
            elif any(x in time_str for x in ("2m", "3m", "4m", "5m")):
                time_style = "green dim"
            elif "ago" in time_str:
                time_style = "yellow"
            else:
                time_style = "dim"
            time_text = Text(time_str, style=time_style, justify="right")

            table.add_row(
                iso_text,
                load_text,
                net_load_text,
                price_text,
                source_text,
                time_text,
            )


    # --- LMP Prices ---

    def _update_lmp_selector(self) -> None:
        """Populate the LMP location selector for the current ISO."""
        iso_id = ISOS[self.iso_index]["id"]
        locations = ISO_LMP_LOCATIONS.get(iso_id, [])
        selector = self.query_one("#lmp-location-selector", Select)
        selector.set_options(locations)
        default = ISO_DEFAULT_LMP_LOCATION.get(iso_id, "")
        selector.value = default
        self._lmp_location = default

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "lmp-location-selector":
            if event.value != Select.BLANK:
                self._lmp_location = str(event.value)
                self._load_lmp()

    def _load_lmp(self) -> None:
        if not get_api_key():
            return
        container = self.query_one("#lmp-chart-container")
        container.remove_children()
        container.mount(Vertical(LoadingIndicator(), classes="fill center-middle"))
        self._fetch_lmp()

    @work(exclusive=True, group="lmp")
    async def _fetch_lmp(self) -> None:
        iso = ISOS[self.iso_index]
        try:
            rt_raw, dam_raw = await fetch_lmp(
                iso["id"], self._lmp_location, end_time=self._get_end_time()
            )
            self._rt_lmp = parse_lmp_response(rt_raw)
            self._dam_lmp = parse_lmp_response(dam_raw)

            if not self._rt_lmp and not self._dam_lmp:
                self._show_lmp_message(
                    f"[bold yellow]No LMP data for {iso['name']}[/bold yellow]"
                )
                return

            self._render_lmp_chart()

        except Exception as e:
            self._show_lmp_message(f"[bold red]Error:[/bold red] {e}")

    def _show_lmp_message(self, text: str) -> None:
        container = self.query_one("#lmp-chart-container")
        container.remove_children()
        container.mount(Static(text, classes="pad-message"))

    def _render_lmp_chart(self) -> None:
        container = self.query_one("#lmp-chart-container")
        container.remove_children()
        chart = PlotextPlot(classes="fill")
        container.mount(chart)
        self.call_after_refresh(self._draw_lmp_chart)

    def _draw_lmp_chart(self) -> None:
        try:
            container = self.query_one("#lmp-chart-container")
            chart = container.query_one(PlotextPlot)
        except Exception:
            return

        plt = chart.plt
        plt.clear_figure()
        plt.theme("dark")

        iso = ISOS[self.iso_index]
        location = self._lmp_location

        # Plot day-ahead first (behind RT)
        if self._dam_lmp:
            x_dam = list(range(len(self._dam_lmp)))
            y_dam = [p.lmp for p in self._dam_lmp]
            plt.plot(x_dam, y_dam, label="Day Ahead", color=(69, 117, 180))

        # Plot real-time on top
        if self._rt_lmp:
            x_rt = list(range(len(self._rt_lmp)))
            y_rt = [p.lmp for p in self._rt_lmp]
            plt.plot(x_rt, y_rt, label="Real Time", color=(50, 200, 200))

        # X-axis labels from RT data (or DAM if no RT)
        points = self._rt_lmp or self._dam_lmp
        if points:
            n = len(points)
            step = max(1, n // 12)
            ticks = list(range(0, n, step))
            plt.xticks(ticks, [points[i].time_label for i in ticks])

        plt.title(f"LMP — {iso['name']} — {location} — {self._get_date_suffix()}")
        plt.ylabel("$/MWh")
        plt.xlabel("Time (UTC)")

        chart.refresh()


def main() -> None:
    app = GridStatusApp()
    app.run()


if __name__ == "__main__":
    main()
