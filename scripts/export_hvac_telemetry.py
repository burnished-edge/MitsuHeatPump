#!/usr/bin/env python3
"""
Thermal Glide HVAC Telemetry Archiver & Backfill Utility.

Extracts Mitsubishi MXZ-4C36NA3 zone telemetry and outdoor ambient sensors from
Home Assistant's SQLite recorder into:
  1. Permanent SQLite archive on Synology NAS (/media/HomeAssistant/Logs/hvac_archive.db)
  2. Daily 24-hour raw CSV snapshot (raw_hvac_YYYY_MM_DD.csv)
  3. Incremental monthly JSON partitions (YYYY_MM.json)
  4. Rolling 90-day web archive in a real directory (/config/www/hvac_logs/latest_archive.json)

Safety guarantees:
  - Aborts rather than overwriting nas_db if NAS mount or existing DB read fails.
  - Verifies SQLite integrity and non-decreasing row count before replacing nas_db.
  - Uses atomic temp-file + fsync + os.replace() writes for DB and JSON outputs.
  - Never creates symlinks in /config/www/hvac_logs (HA aiohttp blocks external symlinks).
  - Stores UTC epoch seconds (ts_utc) alongside local timestamps to prevent DST collisions.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from typing import Iterable, Sequence

DEFAULT_HA_DB = "/config/home-assistant_v2.db"
DEFAULT_NAS_DIR = "/media/HomeAssistant/Logs"
DEFAULT_WWW_DIR = "/config/www/hvac_logs"
DEFAULT_TMP_DB = "/tmp/hvac_archive_work.db"

CLIMATE_ENTITIES = (
    "climate.living_room",
    "climate.office_mitp_heat_pump_2_climate",
    "climate.bedroom_2_mitp_heat_pump_3_climate",
    "climate.bedroom_mitp_heat_pump_1_climate",
)

OUTDOOR_SENSOR_ENTITY = "sensor.bedroom_mitp_heat_pump_1_outdoor_temperature"
WEATHER_ENTITY = "weather.home"

ZONE_REMAP = {
    "climate.living_room": "climate.living_room",
    "climate.office": "climate.office_mitp_heat_pump_2_climate",
    "climate.office_mitp_heat_pump_2_climate": "climate.office_mitp_heat_pump_2_climate",
    "climate.bedroom_2": "climate.bedroom_2_mitp_heat_pump_3_climate",
    "climate.bedroom_2_mitp_heat_pump_3_climate": "climate.bedroom_2_mitp_heat_pump_3_climate",
    "climate.master_bedroom": "climate.bedroom_mitp_heat_pump_1_climate",
    "climate.bedroom_mitp_heat_pump_1_climate": "climate.bedroom_mitp_heat_pump_1_climate",
}

TELEMETRY_COLS = [
    "timestamp",
    "zone",
    "hvac_mode",
    "hvac_action",
    "current_temp",
    "target_temp",
    "signed_delta_t",
    "ts_utc",
]

CSV_COLS = [
    "timestamp",
    "zone",
    "hvac_mode",
    "hvac_action",
    "current_temp",
    "target_temp",
    "signed_delta_t",
]

ENV_COLS = [
    "timestamp",
    "sensor",
    "value",
    "ts_utc",
]


def atomic_write_json(target_path: str, payload: dict) -> None:
    tmp_path = f"{target_path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def atomic_write_csv(target_path: str, header: Sequence[str], rows: Iterable[Sequence]) -> None:
    tmp_path = f"{target_path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def atomic_copy_file(src_path: str, dst_path: str) -> None:
    tmp_dst = f"{dst_path}.tmp.{os.getpid()}"
    try:
        shutil.copyfile(src_path, tmp_dst)
        with open(tmp_dst, "rb") as f:
            os.fsync(f.fileno())
        os.replace(tmp_dst, dst_path)
    except Exception:
        if os.path.exists(tmp_dst):
            try:
                os.remove(tmp_dst)
            except OSError:
                pass
        raise


def verify_nas_ready(nas_dir: str, skip_mount_check: bool = False) -> None:
    """
    Prevent writing into an unmounted /media/HomeAssistant directory on the
    local HA storage volume if the Synology NAS share drops offline.
    """
    if not skip_mount_check:
        norm = os.path.normpath(nas_dir)
        if norm.startswith("/media/"):
            parts = norm.split(os.sep)
            mount_root = os.sep.join(parts[:3])  # e.g. /media/HomeAssistant
            is_mounted = os.path.ismount(mount_root) or os.path.ismount(norm)
            has_existing_db = os.path.exists(os.path.join(norm, "hvac_archive.db"))
            if not is_mounted and not has_existing_db:
                raise RuntimeError(
                    f"Refusing to export: {mount_root} is not mounted and no existing "
                    f"hvac_archive.db was found in {norm}. Check Synology NAS mount."
                )
    os.makedirs(nas_dir, exist_ok=True)


def ensure_real_www_dir(www_dir: str) -> None:
    """
    Ensure /config/www/hvac_logs is a real directory, never a symlink.
    Home Assistant's static /local/ handler sets follow_symlinks=False.
    """
    if os.path.islink(www_dir):
        os.unlink(www_dir)
    os.makedirs(www_dir, exist_ok=True)


def parse_local_ts_to_epoch(ts_str: str) -> int | None:
    ts_str = (ts_str or "").strip()
    if not ts_str:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return int(datetime.strptime(ts_str[:19], fmt).timestamp())
        except ValueError:
            continue
    return None


def check_sqlite_integrity(db_path: str) -> None:
    con = sqlite3.connect(db_path, timeout=30)
    try:
        res = con.execute("PRAGMA quick_check").fetchone()
        if not res or res[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed for {db_path}: {res}")
    finally:
        con.close()


def ensure_archive_schema(con: sqlite3.Connection) -> None:
    """
    Ensure archive has `telemetry` (with `ts_utc` and DST-safe PK) and `environment`.
    Transparently migrates legacy `telemetry` tables that lack `ts_utc`.
    """
    existing_tables = {
        r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    if "telemetry" not in existing_tables:
        con.execute(
            """
            CREATE TABLE telemetry (
              timestamp TEXT NOT NULL,
              zone TEXT NOT NULL,
              hvac_mode TEXT,
              hvac_action TEXT,
              current_temp REAL,
              target_temp REAL,
              signed_delta_t REAL,
              ts_utc INTEGER NOT NULL,
              PRIMARY KEY (ts_utc, zone)
            )
            """
        )
    else:
        col_names = [r[1] for r in con.execute("PRAGMA table_info(telemetry)").fetchall()]
        if "ts_utc" not in col_names:
            # One-time migration from legacy PRIMARY KEY (timestamp, zone)
            old_rows = con.execute(
                "SELECT timestamp, zone, hvac_mode, hvac_action, current_temp, target_temp, signed_delta_t "
                "FROM telemetry ORDER BY timestamp ASC"
            ).fetchall()
            con.execute(
                """
                CREATE TABLE telemetry_migrated (
                  timestamp TEXT NOT NULL,
                  zone TEXT NOT NULL,
                  hvac_mode TEXT,
                  hvac_action TEXT,
                  current_temp REAL,
                  target_temp REAL,
                  signed_delta_t REAL,
                  ts_utc INTEGER NOT NULL,
                  PRIMARY KEY (ts_utc, zone)
                )
                """
            )
            migrated = []
            for row in old_rows:
                ts_utc = parse_local_ts_to_epoch(row[0])
                if ts_utc is None:
                    continue
                migrated.append((*row, ts_utc))
            con.executemany(
                "INSERT OR REPLACE INTO telemetry_migrated VALUES (?,?,?,?,?,?,?,?)",
                migrated,
            )
            con.execute("DROP TABLE telemetry")
            con.execute("ALTER TABLE telemetry_migrated RENAME TO telemetry")

    con.execute("CREATE INDEX IF NOT EXISTS idx_ts ON telemetry(timestamp)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_ts_utc ON telemetry(ts_utc)")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS environment (
          timestamp TEXT NOT NULL,
          sensor TEXT NOT NULL,
          value REAL NOT NULL,
          ts_utc INTEGER NOT NULL,
          PRIMARY KEY (ts_utc, sensor)
        )
        """
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_env_ts ON environment(timestamp)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_env_ts_utc ON environment(ts_utc)")
    con.commit()


def fetch_ha_telemetry(ha_db_path: str, lookback_seconds: int | None) -> tuple[list[tuple], list[tuple]]:
    """
    Read zone telemetry and outdoor/weather temperature rows from Home Assistant's
    recorder database in read-only mode.
    """
    if not os.path.exists(ha_db_path):
        raise FileNotFoundError(f"Home Assistant recorder DB not found: {ha_db_path}")

    ha_con = sqlite3.connect(f"file:{ha_db_path}?mode=ro", uri=True, timeout=30)
    try:
        placeholders = ",".join("?" for _ in CLIMATE_ENTITIES)
        params: list = list(CLIMATE_ENTITIES)
        time_clause = ""
        if lookback_seconds is not None:
            cutoff_epoch = int(time.time()) - lookback_seconds
            time_clause = "AND s.last_updated_ts >= ?"
            params.append(cutoff_epoch)

        zone_sql = f"""
          SELECT
            datetime(CAST(s.last_updated_ts AS INTEGER), 'unixepoch', 'localtime') AS timestamp,
            sm.entity_id AS zone,
            s.state AS hvac_mode,
            COALESCE(json_extract(sa.shared_attrs, '$.hvac_action'), 'off') AS hvac_action,
            CAST(json_extract(sa.shared_attrs, '$.current_temperature') AS FLOAT) AS current_temp,
            CAST(json_extract(sa.shared_attrs, '$.temperature') AS FLOAT) AS target_temp,
            CASE
              WHEN s.state = 'cool' THEN ROUND(MAX(0, CAST(json_extract(sa.shared_attrs, '$.current_temperature') AS FLOAT) - CAST(json_extract(sa.shared_attrs, '$.temperature') AS FLOAT)), 2)
              WHEN s.state = 'heat' THEN ROUND(-1.0 * MAX(0, CAST(json_extract(sa.shared_attrs, '$.temperature') AS FLOAT) - CAST(json_extract(sa.shared_attrs, '$.current_temperature') AS FLOAT)), 2)
              ELSE 0.0
            END AS signed_delta_t,
            CAST(s.last_updated_ts AS INTEGER) AS ts_utc
          FROM states s
          INNER JOIN states_meta sm ON s.metadata_id = sm.metadata_id
          LEFT JOIN state_attributes sa ON s.attributes_id = sa.attributes_id
          WHERE sm.entity_id IN ({placeholders})
            {time_clause}
            AND json_extract(sa.shared_attrs, '$.current_temperature') IS NOT NULL
          ORDER BY s.last_updated_ts ASC
        """
        zone_rows = ha_con.execute(zone_sql, params).fetchall()

        env_params: list = [OUTDOOR_SENSOR_ENTITY, WEATHER_ENTITY]
        env_time_clause = ""
        if lookback_seconds is not None:
            env_time_clause = "AND s.last_updated_ts >= ?"
            env_params.append(int(time.time()) - lookback_seconds)

        env_sql = f"""
          SELECT
            datetime(CAST(s.last_updated_ts AS INTEGER), 'unixepoch', 'localtime') AS timestamp,
            sm.entity_id AS sensor,
            s.state AS raw_state,
            json_extract(sa.shared_attrs, '$.temperature') AS weather_temp,
            CAST(s.last_updated_ts AS INTEGER) AS ts_utc
          FROM states s
          INNER JOIN states_meta sm ON s.metadata_id = sm.metadata_id
          LEFT JOIN state_attributes sa ON s.attributes_id = sa.attributes_id
          WHERE sm.entity_id IN (?, ?)
            {env_time_clause}
          ORDER BY s.last_updated_ts ASC
        """
        env_rows = []
        for ts_str, sensor, raw_state, weather_temp, ts_utc in ha_con.execute(env_sql, env_params):
            val_raw = weather_temp if sensor == WEATHER_ENTITY else raw_state
            if val_raw is None or val_raw in ("", "unknown", "unavailable", "none"):
                continue
            try:
                val = round(float(val_raw), 2)
            except (TypeError, ValueError):
                continue
            env_rows.append((ts_str, sensor, val, ts_utc))

        return zone_rows, env_rows
    finally:
        ha_con.close()


def read_legacy_csv_files(nas_dir: str) -> list[tuple]:
    """Read historical raw_hvac_*.csv files for backfill."""
    csv_rows: list[tuple] = []
    for csv_file in sorted(glob.glob(os.path.join(nas_dir, "raw_hvac_*.csv"))):
        with open(csv_file, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for r in reader:
                ts = (r.get("timestamp") or "").strip()
                z_raw = (r.get("zone") or "").strip()
                zone = ZONE_REMAP.get(z_raw)
                if not ts or not zone:
                    continue
                ts_utc = parse_local_ts_to_epoch(ts)
                if ts_utc is None:
                    continue
                mode = (r.get("hvac_mode") or "off").strip()
                action = (r.get("hvac_action") or "off").strip() or "off"
                try:
                    curr = float(r["current_temp"]) if r.get("current_temp") not in (None, "") else None
                except ValueError:
                    curr = None
                if curr is None:
                    continue
                try:
                    targ = float(r["target_temp"]) if r.get("target_temp") not in (None, "") else None
                except ValueError:
                    targ = None
                try:
                    delta = float(r["signed_delta_t"]) if r.get("signed_delta_t") not in (None, "") else 0.0
                except ValueError:
                    delta = 0.0
                csv_rows.append((ts, zone, mode, action, curr, targ, delta, ts_utc))
    return csv_rows


def read_daily_glide_summary(nas_dir: str, max_rows: int = 180) -> list[dict]:
    """Read recent rows from daily_glide_summary.csv for the auditor self-tuner view."""
    summary_path = os.path.join(nas_dir, "daily_glide_summary.csv")
    if not os.path.exists(summary_path):
        return []
    rows: list[dict] = []
    with open(summary_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            date_val = (r.get("date") or "").strip()
            if not date_val:
                continue
            rows.append({k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k})
    return rows[-max_rows:]


def run_sync(
    mode: str,
    ha_db: str,
    nas_dir: str,
    www_dir: str,
    tmp_db: str,
    lookback_hours: int,
    retention_days: int,
    skip_mount_check: bool,
) -> dict:
    verify_nas_ready(nas_dir, skip_mount_check=skip_mount_check)
    ensure_real_www_dir(www_dir)

    nas_db = os.path.join(nas_dir, "hvac_archive.db")
    if os.path.exists(tmp_db):
        os.remove(tmp_db)

    prior_telemetry_count = 0
    if os.path.exists(nas_db):
        nas_size = os.path.getsize(nas_db)
        if nas_size == 0:
            raise RuntimeError(
                f"Existing archive {nas_db} is 0 bytes; aborting to avoid clobbering a damaged file."
            )
        # Strict copy: never swallow exceptions here, or we risk overwriting nas_db with a 72h stub!
        shutil.copyfile(nas_db, tmp_db)
        check_sqlite_integrity(tmp_db)
        check_con = sqlite3.connect(tmp_db, timeout=30)
        try:
            tbl = check_con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='telemetry'"
            ).fetchone()
            if tbl:
                prior_telemetry_count = check_con.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0]
        finally:
            check_con.close()

    lookback_seconds = None if mode == "backfill" else lookback_hours * 3600
    ha_zone_rows, ha_env_rows = fetch_ha_telemetry(ha_db, lookback_seconds)

    csv_backfill_rows: list[tuple] = []
    if mode == "backfill":
        csv_backfill_rows = read_legacy_csv_files(nas_dir)

    now_epoch = int(time.time())
    now_local_str = datetime.fromtimestamp(now_epoch).strftime("%Y-%m-%d %H:%M:%S")

    # Write daily 24h raw CSV snapshot on normal export
    if mode == "export":
        cutoff_24h_epoch = now_epoch - 86400
        csv_path = os.path.join(nas_dir, datetime.fromtimestamp(now_epoch).strftime("raw_hvac_%Y_%m_%d.csv"))
        rows_24h = [r[:7] for r in ha_zone_rows if r[7] >= cutoff_24h_epoch]
        atomic_write_csv(csv_path, CSV_COLS, rows_24h)

    daily_summary_rows = read_daily_glide_summary(nas_dir)

    arch_con = sqlite3.connect(tmp_db, timeout=30)
    try:
        ensure_archive_schema(arch_con)

        if csv_backfill_rows:
            arch_con.executemany(
                "INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?,?)",
                csv_backfill_rows,
            )
        if ha_zone_rows:
            arch_con.executemany(
                "INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?,?)",
                ha_zone_rows,
            )
        if ha_env_rows:
            arch_con.executemany(
                "INSERT OR REPLACE INTO environment VALUES (?,?,?,?)",
                ha_env_rows,
            )
        arch_con.commit()

        new_telemetry_count = arch_con.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0]
        if new_telemetry_count < prior_telemetry_count:
            raise RuntimeError(
                f"Monotonic archive guard triggered: row count dropped from "
                f"{prior_telemetry_count} to {new_telemetry_count}. Aborting before NAS write."
            )

        all_months = [
            r[0]
            for r in arch_con.execute(
                "SELECT DISTINCT substr(timestamp, 1, 7) FROM telemetry ORDER BY 1"
            ).fetchall()
            if r[0]
        ]

        if mode == "backfill":
            months_to_write = set(all_months)
        else:
            touched_months = {r[0][:7] for r in ha_zone_rows if r[0]} | {
                r[0][:7] for r in ha_env_rows if r[0]
            }
            missing_months = {
                ym for ym in all_months if not os.path.exists(os.path.join(nas_dir, ym.replace("-", "_") + ".json"))
            }
            months_to_write = touched_months | missing_months

        for ym in sorted(months_to_write):
            m_rows = arch_con.execute(
                "SELECT timestamp, zone, hvac_mode, hvac_action, current_temp, target_temp, signed_delta_t, ts_utc "
                "FROM telemetry WHERE substr(timestamp, 1, 7) = ? ORDER BY ts_utc ASC, zone ASC",
                (ym,),
            ).fetchall()
            m_env = arch_con.execute(
                "SELECT timestamp, sensor, value, ts_utc "
                "FROM environment WHERE substr(timestamp, 1, 7) = ? ORDER BY ts_utc ASC, sensor ASC",
                (ym,),
            ).fetchall()
            fname = ym.replace("-", "_") + ".json"
            payload = {
                "month": ym,
                "updated_at": now_local_str,
                "columns": TELEMETRY_COLS,
                "rows": m_rows,
                "env_columns": ENV_COLS,
                "env_rows": m_env,
            }
            atomic_write_json(os.path.join(nas_dir, fname), payload)

        # Rolling N-day web archive in real /config/www/hvac_logs/ directory
        cutoff_web_epoch = now_epoch - (retention_days * 86400)
        recent_rows = arch_con.execute(
            "SELECT timestamp, zone, hvac_mode, hvac_action, current_temp, target_temp, signed_delta_t, ts_utc "
            "FROM telemetry WHERE ts_utc >= ? ORDER BY ts_utc ASC, zone ASC",
            (cutoff_web_epoch,),
        ).fetchall()
        recent_env = arch_con.execute(
            "SELECT timestamp, sensor, value, ts_utc "
            "FROM environment WHERE ts_utc >= ? ORDER BY ts_utc ASC, sensor ASC",
            (cutoff_web_epoch,),
        ).fetchall()

        latest_payload = {
            "updated_at": now_local_str,
            "updated_ts_utc": now_epoch,
            "columns": TELEMETRY_COLS,
            "rows": recent_rows,
            "env_columns": ENV_COLS,
            "env_rows": recent_env,
            "daily_summary": daily_summary_rows,
        }
        atomic_write_json(os.path.join(www_dir, "latest_archive.json"), latest_payload)

        # Keep manifest.json up to date on NAS for external tooling
        manifest = {
            "updated_at": now_local_str,
            "months": [ym.replace("-", "_") for ym in all_months],
        }
        atomic_write_json(os.path.join(nas_dir, "manifest.json"), manifest)
    finally:
        arch_con.close()

    check_sqlite_integrity(tmp_db)
    atomic_copy_file(tmp_db, nas_db)
    os.remove(tmp_db)

    return {
        "mode": mode,
        "prior_rows": prior_telemetry_count,
        "total_rows": new_telemetry_count,
        "ingested_ha_zone_rows": len(ha_zone_rows),
        "ingested_ha_env_rows": len(ha_env_rows),
        "ingested_csv_rows": len(csv_backfill_rows),
        "months_written": sorted(months_to_write),
        "web_rows": len(recent_rows),
        "web_env_rows": len(recent_env),
        "web_daily_summary_rows": len(daily_summary_rows),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thermal Glide HVAC telemetry archiver")
    parser.add_argument(
        "mode",
        choices=("export", "backfill"),
        nargs="?",
        default="export",
        help="export: incremental 72h sync + daily CSV; backfill: full CSV + HA recorder import",
    )
    parser.add_argument("--ha-db", default=DEFAULT_HA_DB, help="Path to Home Assistant recorder SQLite DB")
    parser.add_argument("--nas-dir", default=DEFAULT_NAS_DIR, help="Path to Synology NAS Logs directory")
    parser.add_argument("--www-dir", default=DEFAULT_WWW_DIR, help="Path to HA /config/www/hvac_logs directory")
    parser.add_argument("--tmp-db", default=DEFAULT_TMP_DB, help="Temporary working SQLite DB path")
    parser.add_argument("--lookback-hours", type=int, default=72, help="Lookback hours for incremental export")
    parser.add_argument("--retention-days", type=int, default=90, help="Rolling window days for latest_archive.json")
    parser.add_argument("--skip-mount-check", action="store_true", help="Skip /media mountpoint safety check")
    args = parser.parse_args(argv)

    summary = run_sync(
        mode=args.mode,
        ha_db=args.ha_db,
        nas_dir=args.nas_dir,
        www_dir=args.www_dir,
        tmp_db=args.tmp_db,
        lookback_hours=args.lookback_hours,
        retention_days=args.retention_days,
        skip_mount_check=args.skip_mount_check,
    )
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
