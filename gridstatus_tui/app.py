"""GridStatus TUI application."""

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
    fetch_fuel_mix,
    fetch_isos_latest,
    fetch_lmp,
    get_api_key,
    parse_fuel_mix_response,
    parse_isos_latest,
    parse_lmp_response,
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
    ]

    iso_index: reactive[int] = reactive(0, init=False)

    def __init__(self) -> None:
        super().__init__()
        self._time_labels: list[str] = []
        self._fuel_data: dict[str, list[float]] = {}
        self._fuel_types: list[str] = []
        self._rt_lmp: list[LMPPoint] = []
        self._dam_lmp: list[LMPPoint] = []
        self._lmp_location: str = ISO_DEFAULT_LMP_LOCATION[ISOS[0]["id"]]

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="iso-bar"):
            for i, iso in enumerate(ISOS):
                btn = Button(iso["name"], id=f"iso-{iso['id']}", classes="iso-btn")
                if i == 0:
                    btn.add_class("-active")
                yield btn
        with TabbedContent(id="tabs"):
            with TabPane("Fuel Mix", id="tab-fuel-mix"):
                yield Vertical(id="fuel-mix-content")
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

    def action_iso(self, index: int) -> None:
        if 0 <= index < len(ISOS):
            self.iso_index = index

    def action_prev_iso(self) -> None:
        self.iso_index = (self.iso_index - 1) % len(ISOS)

    def action_next_iso(self) -> None:
        self.iso_index = (self.iso_index + 1) % len(ISOS)

    def action_refresh(self) -> None:
        self._load_fuel_mix()
        self._load_isos_latest()
        self._load_lmp()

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
        self._fetch_fuel_mix()

    @work(exclusive=True, group="fuel-mix")
    async def _fetch_fuel_mix(self) -> None:
        iso = ISOS[self.iso_index]
        try:
            raw = await fetch_fuel_mix(iso["id"])
            time_labels, fuel_data, fuel_types = parse_fuel_mix_response(raw)

            if not time_labels:
                self._show_fuel_mix_message(
                    f"[bold yellow]No fuel mix data for {iso['name']}[/bold yellow]"
                )
                return

            self._time_labels = time_labels
            self._fuel_data = fuel_data
            self._fuel_types = fuel_types
            self._render_fuel_mix_chart()

        except Exception as e:
            self._show_fuel_mix_message(f"[bold red]Error:[/bold red] {e}")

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

        plt.title(f"Fuel Mix — {iso['name']} — Last 24 Hours")
        plt.ylabel("MW")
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

        table.add_columns(
            "ISO",
            "Load (MW)",
            "Net Load (MW)",
            "Price ($/MWh)",
            "Main Source",
            "Updated",
        )

        for rec in records:
            table.add_row(
                rec.iso,
                _fmt_mw(rec.load),
                _fmt_mw(rec.net_load),
                _fmt_price(rec.lmp),
                _fmt_source(rec.primary_source),
                rec.load_time,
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
            rt_raw, dam_raw = await fetch_lmp(iso["id"], self._lmp_location)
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

        plt.title(f"LMP — {iso['name']} — {location} — Last 24h")
        plt.ylabel("$/MWh")
        plt.xlabel("Time (UTC)")

        chart.refresh()


def main() -> None:
    app = GridStatusApp()
    app.run()


if __name__ == "__main__":
    main()
