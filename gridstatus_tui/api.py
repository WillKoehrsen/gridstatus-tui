"""API client for GridStatus."""

import os
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta

import httpx

from gridstatus_tui.constants import (
    API_BASE_URL,
    FUEL_ORDER,
    ISO_DAM_LMP_DATASET,
    ISO_DEFAULT_LMP_LOCATION,
    ISO_RT_LMP_DATASET,
)


def get_api_key() -> str | None:
    """Get API key from environment."""
    return os.environ.get("GRIDSTATUS_API_KEY")


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30.0)


# --- Fuel Mix ---


async def fetch_fuel_mix(
    iso_id: str, hours: int = 24, end_time: datetime | None = None
) -> dict:
    """Fetch fuel mix data for an ISO over the last N hours."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("GRIDSTATUS_API_KEY not set")

    if end_time is None:
        end_time = datetime.now(timezone.utc)
    start = end_time - timedelta(hours=hours)

    url = f"{API_BASE_URL}/datasets/{iso_id}_standardized_5_min/query"
    params = {
        "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_time": end_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "resample_frequency": "1_HOUR",
        "return_format": "json",
        "json_schema": "array-of-arrays",
        "api_key": api_key,
        "limit": 500,
    }

    async with _make_client() as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


def parse_fuel_mix_response(
    raw: dict,
) -> tuple[list[str], dict[str, list[float]], list[str]]:
    """Parse API response into chart-ready data.

    Returns:
        (time_labels, fuel_data, fuel_types) where:
        - time_labels: formatted time strings for x-axis
        - fuel_data: {fuel_type: [mw_values]} for each time point
        - fuel_types: ordered list of fuel type keys
    """
    data = raw.get("data", [])
    if len(data) < 2:
        return [], {}, []

    headers = data[0]
    rows = data[1:]

    # Find the time column and fuel mix columns
    time_idx = None
    fuel_cols: dict[str, int] = {}

    for i, col in enumerate(headers):
        if col == "interval_start_utc":
            time_idx = i
        elif col.startswith("fuel_mix."):
            fuel_name = col.removeprefix("fuel_mix.")
            fuel_cols[fuel_name] = i
        elif col.startswith("btm_solar."):
            fuel_cols["btm_solar"] = i

    if time_idx is None or not fuel_cols:
        return [], {}, []

    time_labels: list[str] = []
    fuel_data: dict[str, list[float]] = {name: [] for name in fuel_cols}

    for row in rows:
        # Parse timestamp → "HH:MM" label
        ts = row[time_idx]
        if isinstance(ts, str):
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                time_labels.append(dt.strftime("%H:%M"))
            except ValueError:
                time_labels.append(str(ts)[:5])
        else:
            time_labels.append(str(ts))

        # Extract MW values, floor negatives to 0
        for name, col_idx in fuel_cols.items():
            val = row[col_idx] if col_idx < len(row) else 0
            mw = float(val) if val is not None else 0.0
            fuel_data[name].append(max(0.0, mw))

    # Sort by the canonical stacking order
    fuel_types = sorted(
        fuel_cols.keys(),
        key=lambda x: FUEL_ORDER.index(x) if x in FUEL_ORDER else 999,
    )

    return time_labels, fuel_data, fuel_types


# --- Load ---


async def fetch_load(
    iso_id: str, hours: int = 24, end_time: datetime | None = None
) -> dict:
    """Fetch load data for an ISO over the last N hours."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("GRIDSTATUS_API_KEY not set")

    if end_time is None:
        end_time = datetime.now(timezone.utc)
    start = end_time - timedelta(hours=hours)

    url = f"{API_BASE_URL}/datasets/{iso_id}_standardized_5_min/query"
    params = {
        "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_time": end_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "resample_frequency": "1_HOUR",
        "return_format": "json",
        "json_schema": "array-of-arrays",
        "api_key": api_key,
        "limit": 500,
    }

    async with _make_client() as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


@dataclass
class LoadPoint:
    time_label: str
    load: float | None
    load_forecast: float | None
    net_load: float | None


def parse_load_response(raw: dict) -> list[LoadPoint]:
    """Parse API response into load time-series points."""
    data = raw.get("data", [])
    if len(data) < 2:
        return []

    headers = data[0]
    rows = data[1:]

    time_idx = None
    load_idx = None
    forecast_idx = None
    net_load_idx = None

    for i, col in enumerate(headers):
        if col == "interval_start_utc":
            time_idx = i
        elif col == "load.load":
            load_idx = i
        elif col == "load_forecast.load_forecast":
            forecast_idx = i
        elif col == "net_load":
            net_load_idx = i

    if time_idx is None:
        return []

    points: list[LoadPoint] = []
    for row in rows:
        ts = row[time_idx]
        if isinstance(ts, str):
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                label = dt.strftime("%H:%M")
            except ValueError:
                label = str(ts)[:5]
        else:
            label = str(ts)

        def _val(idx: int | None) -> float | None:
            if idx is None or idx >= len(row):
                return None
            v = row[idx]
            return float(v) if v is not None else None

        points.append(
            LoadPoint(
                time_label=label,
                load=_val(load_idx),
                load_forecast=_val(forecast_idx),
                net_load=_val(net_load_idx),
            )
        )

    return points


# --- ISOs Latest ---


@dataclass
class ISOLatest:
    iso: str
    load: float | None
    net_load: float | None
    primary_source: str
    lmp: float | None
    lmp_location: str
    load_time: str
    lmp_time: str


async def fetch_isos_latest() -> dict:
    """Fetch latest status for all ISOs."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("GRIDSTATUS_API_KEY not set")

    url = f"{API_BASE_URL}/datasets/isos_latest/query"
    params = {
        "return_format": "json",
        "api_key": api_key,
    }

    async with _make_client() as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


def parse_isos_latest(raw: dict) -> list[ISOLatest]:
    """Parse isos_latest response into a list of ISOLatest records."""
    rows = raw.get("data", [])
    results: list[ISOLatest] = []

    for row in rows:
        load_time = row.get("load_time_utc", "")
        lmp_time = row.get("lmp_time_utc", "")

        # Format timestamps to relative "HH:MM" strings
        def fmt_time(ts: str) -> str:
            if not ts:
                return ""
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                now = datetime.now(timezone.utc)
                delta = now - dt
                mins = int(delta.total_seconds() / 60)
                if mins < 1:
                    return "just now"
                if mins < 60:
                    return f"{mins}m ago"
                return f"{mins // 60}h {mins % 60}m ago"
            except (ValueError, TypeError):
                return str(ts)[:16]

        results.append(
            ISOLatest(
                iso=row.get("iso", "").upper(),
                load=row.get("latest_load"),
                net_load=row.get("latest_net_load"),
                primary_source=row.get("latest_primary_power_source", ""),
                lmp=row.get("latest_lmp"),
                lmp_location=row.get("latest_lmp_location", ""),
                load_time=fmt_time(load_time),
                lmp_time=fmt_time(lmp_time),
            )
        )

    return results


# --- LMP Prices ---


async def fetch_lmp(
    iso_id: str,
    location: str | None = None,
    hours: int = 24,
    end_time: datetime | None = None,
) -> tuple[dict, dict]:
    """Fetch real-time and day-ahead LMP for an ISO location.

    Returns (rt_raw, dam_raw) response dicts.
    """
    api_key = get_api_key()
    if not api_key:
        raise ValueError("GRIDSTATUS_API_KEY not set")

    if end_time is None:
        end_time = datetime.now(timezone.utc)
    start = end_time - timedelta(hours=hours)
    if location is None:
        location = ISO_DEFAULT_LMP_LOCATION[iso_id]
    rt_dataset = ISO_RT_LMP_DATASET[iso_id]
    dam_dataset = ISO_DAM_LMP_DATASET.get(iso_id)

    base_params = {
        "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_time": end_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "filter_column": "location",
        "filter_value": location,
        "resample_frequency": "1_HOUR",
        "return_format": "json",
        "api_key": api_key,
        "limit": 500,
    }

    import asyncio

    async with _make_client() as client:

        async def _get(dataset: str) -> dict:
            url = f"{API_BASE_URL}/datasets/{dataset}/query"
            r = await client.get(url, params=base_params)
            r.raise_for_status()
            return r.json()

        rt_task = _get(rt_dataset)
        dam_task = _get(dam_dataset) if dam_dataset else asyncio.sleep(0)

        results = await asyncio.gather(rt_task, dam_task, return_exceptions=True)
        rt_raw = results[0] if not isinstance(results[0], Exception) else {}
        dam_raw = results[1] if not isinstance(results[1], (Exception, type(None))) else {}
        if dam_raw is None:
            dam_raw = {}

    return rt_raw, dam_raw


@dataclass
class LMPPoint:
    time_label: str
    lmp: float


def parse_lmp_response(raw: dict) -> list[LMPPoint]:
    """Parse LMP response into time-series points."""
    rows = raw.get("data", [])
    if not rows:
        return []

    points: list[LMPPoint] = []
    for row in rows:
        ts = row.get("interval_start_utc", "")
        lmp = row.get("lmp") or row.get("spp")  # ERCOT uses "spp"
        if lmp is None:
            continue
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            label = dt.strftime("%H:%M")
        except (ValueError, AttributeError):
            label = str(ts)[:5]
        points.append(LMPPoint(time_label=label, lmp=float(lmp)))

    return points
