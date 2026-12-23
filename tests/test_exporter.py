#!/usr/bin/env python3
"""Automated tests for scripts/export_hvac_telemetry.py."""

import json
import os
import sqlite3
import sys
import tempfile
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import export_hvac_telemetry as exp


def seed_ha_db(ha_db_path: str, now_ts: int) -> None:
    con = sqlite3.connect(ha_db_path)
    con.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    con.execute("CREATE TABLE state_attributes (attributes_id INTEGER PRIMARY KEY, shared_attrs TEXT)")
    con.execute(
        "CREATE TABLE states (state_id INTEGER PRIMARY KEY, metadata_id INTEGER, attributes_id INTEGER, state TEXT, last_updated_ts REAL)"
    )
    entities = [
        (1, "climate.living_room"),
        (2, "climate.office_mitp_heat_pump_2_climate"),
        (3, "climate.bedroom_2_mitp_heat_pump_3_climate"),
        (4, "climate.bedroom_mitp_heat_pump_1_climate"),
        (5, "sensor.bedroom_mitp_heat_pump_1_outdoor_temperature"),
        (6, "weather.home"),
    ]
    con.executemany("INSERT INTO states_meta VALUES (?,?)", entities)
    attrs = [
        (1, json.dumps({"hvac_action": "cooling", "current_temperature": 78.5, "temperature": 76.0})),
        (2, json.dumps({"hvac_action": "off", "current_temperature": 76.0, "temperature": 76.0})),
        (3, json.dumps({})),
        (4, json.dumps({"temperature": 54.0})),
    ]
    con.executemany("INSERT INTO state_attributes VALUES (?,?)", attrs)
    rows = [
        (1, 1, 1, "cool", now_ts - 3600),
        (2, 2, 1, "cool", now_ts - 3600),
        (3, 1, 2, "off", now_ts - 1800),
        (4, 2, 2, "off", now_ts - 1800),
        (5, 5, 3, "55.4", now_ts - 3600),
        (6, 6, 4, "cloudy", now_ts - 3600),
    ]
    con.executemany("INSERT INTO states VALUES (?,?,?,?,?)", rows)
    con.commit()
    con.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        ha_db = os.path.join(td, "home-assistant_v2.db")
        nas_dir = os.path.join(td, "nas_logs")
        www_dir = os.path.join(td, "www", "hvac_logs")
        tmp_db = os.path.join(td, "work.db")
        os.makedirs(nas_dir, exist_ok=True)
        os.makedirs(os.path.dirname(www_dir), exist_ok=True)

        # Create broken symlink at www_dir to verify self-healing
        os.symlink(nas_dir, www_dir)
        assert os.path.islink(www_dir)

        now_ts = int(time.time())
        seed_ha_db(ha_db, now_ts)

        # Seed daily_glide_summary.csv to verify web bundling for self-tuner view
        with open(os.path.join(nas_dir, "daily_glide_summary.csv"), "w", encoding="utf-8") as sf:
            sf.write(
                "date,glide_start_time,lr_7pm_temp,lr_7pm_offset,mb_10pm_temp,mb_445am_temp,mb_445am_offset,"
                "lr_cool_hrs,off_cool_hrs,b2_cool_hrs,mb_cool_hrs,mb_heat_hrs,max_cool_delta_t,max_heat_delta_t\n"
            )
            sf.write("2026-12-22,15:30,76.4,0.4,75.2,68.5,0.5,1.8,1.5,0.4,0.9,0.5,2.1,1.8\n")

        # Seed legacy 7-column hvac_archive.db from an earlier month (2026-10)
        nas_db = os.path.join(nas_dir, "hvac_archive.db")
        lcon = sqlite3.connect(nas_db)
        lcon.execute(
            """
            CREATE TABLE telemetry (
              timestamp TEXT, zone TEXT, hvac_mode TEXT, hvac_action TEXT,
              current_temp REAL, target_temp REAL, signed_delta_t REAL,
              PRIMARY KEY (timestamp, zone)
            )
            """
        )
        lcon.execute(
            "INSERT INTO telemetry VALUES ('2026-10-15 16:00:00','climate.living_room','cool','cooling',78.0,76.0,2.0)"
        )
        lcon.commit()
        lcon.close()

        # Sentinel old monthly JSON should remain untouched by incremental export
        oct_json = os.path.join(nas_dir, "2026_10.json")
        with open(oct_json, "w", encoding="utf-8") as f:
            f.write('{"sentinel":true}')

        summary = exp.run_sync(
            mode="export",
            ha_db=ha_db,
            nas_dir=nas_dir,
            www_dir=www_dir,
            tmp_db=tmp_db,
            lookback_hours=72,
            retention_days=90,
            skip_mount_check=True,
        )
        assert not os.path.islink(www_dir) and os.path.isdir(www_dir), "Symlink was not replaced with real dir"
        assert summary["prior_rows"] == 1 and summary["total_rows"] == 5
        assert summary["ingested_ha_env_rows"] == 2
        assert summary["web_daily_summary_rows"] == 1
        assert "2026-10" not in summary["months_written"]
        with open(oct_json, encoding="utf-8") as f:
            assert json.load(f) == {"sentinel": True}

        latest_path = os.path.join(www_dir, "latest_archive.json")
        with open(latest_path, encoding="utf-8") as f:
            latest = json.load(f)
        assert len(latest["rows"]) == 5 and len(latest["rows"][0]) == 8
        assert len(latest["env_rows"]) == 2
        assert len(latest["daily_summary"]) == 1 and latest["daily_summary"][0]["glide_start_time"] == "15:30"

        # DST fall-back uniqueness test (same local timestamp string, distinct ts_utc)
        acon = sqlite3.connect(nas_db)
        acon.execute(
            "INSERT INTO telemetry VALUES ('2026-11-01 01:30:00','climate.living_room','cool','cooling',77.0,76.0,1.0,1793521800)"
        )
        acon.execute(
            "INSERT INTO telemetry VALUES ('2026-11-01 01:30:00','climate.living_room','cool','idle',76.0,76.0,0.0,1793525400)"
        )
        acon.commit()
        dst_cnt = acon.execute("SELECT COUNT(*) FROM telemetry WHERE timestamp='2026-11-01 01:30:00'").fetchone()[0]
        acon.close()
        assert dst_cnt == 2

        # Backfill mode preserves real www_dir and regenerates all months
        bf_summary = exp.run_sync(
            mode="backfill",
            ha_db=ha_db,
            nas_dir=nas_dir,
            www_dir=www_dir,
            tmp_db=tmp_db,
            lookback_hours=72,
            retention_days=90,
            skip_mount_check=True,
        )
        assert not os.path.islink(www_dir) and os.path.isdir(www_dir)
        assert "2026-10" in bf_summary["months_written"]
        assert bf_summary["total_rows"] == 7

        # Zero-byte DB abort guard
        bad_nas = os.path.join(td, "bad_nas")
        os.makedirs(bad_nas, exist_ok=True)
        open(os.path.join(bad_nas, "hvac_archive.db"), "wb").close()
        try:
            exp.run_sync(
                mode="export",
                ha_db=ha_db,
                nas_dir=bad_nas,
                www_dir=www_dir,
                tmp_db=tmp_db,
                lookback_hours=72,
                retention_days=90,
                skip_mount_check=True,
            )
            raise AssertionError("Should have aborted on 0-byte nas_db")
        except RuntimeError as e:
            assert "0 bytes" in str(e)

    print("[PASS] test_exporter.py: migration, incremental months, DST, env + summary CSV, backfill, and abort guards verified.")


if __name__ == "__main__":
    main()
