#!/usr/bin/env python3
"""Probe a tuner with the Live Antenna drivers and print what each one reads.

Read-only: no scan, no stream. Prints no stream URL and no secret, so the output
can go into an issue. See docs/LIVE_OTA_DRIVERS.md.

    scripts/ota-driver-check.py 192.168.1.40
    scripts/ota-driver-check.py 192.168.1.30:9981 --driver tvheadend --user viewer
    scripts/ota-driver-check.py http://192.168.1.50/playlist.m3u --driver m3u
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from projectionist.live_ota.addresses import base_url_for  # noqa: E402
from projectionist.live_ota.drivers import DriverError, default_drivers  # noqa: E402
from projectionist.live_ota.drivers.tvheadend import pack_secret  # noqa: E402


def check(kind: str, driver, address: str, secret: str) -> bool:
    print(f"\n== {kind}")
    try:
        if kind == "m3u":
            info = driver.probe(address, lineup_url=address)
        elif kind == "tvheadend":
            info = driver.probe(base_url_for(address), secret=secret)
        else:
            info = driver.probe(base_url_for(address))
    except DriverError as error:
        print(f"refused: {error}")
        return False
    except Exception as error:  # noqa: BLE001 - a report, not a crash
        print(f"no answer ({type(error).__name__})")
        return False
    if info is None:
        print("not this kind of device")
        return False
    print(f"name={info.name!r} model={info.model!r} firmware={info.firmware!r}")
    print(f"tuners={info.tuner_count} source={info.source_type} atsc3={info.atsc3} guide={'yes' if info.epg_url else 'no'}")
    try:
        channels = driver.lineup(info)
    except Exception as error:  # noqa: BLE001
        print(f"lineup failed ({type(error).__name__}: {error})")
        return True
    playable = [c for c in channels if not c.unavailable]
    print(f"channels={len(channels)} playable={len(playable)} hd={sum(1 for c in channels if c.is_hd)}")
    for channel in channels[:8]:
        flags = ",".join(f for f, on in (("hd", channel.is_hd), ("unavailable", channel.unavailable)) if on)
        codecs = "/".join(x for x in (channel.video_codec, channel.audio_codec) if x)
        print(f"  {channel.guide_number:>7}  {channel.guide_name[:28]:<28} {codecs} {flags}")
    try:
        status = driver.scan_status(info)
        print(f"scan supported={status.supported} running={status.in_progress}")
    except Exception as error:  # noqa: BLE001
        print(f"scan status failed ({type(error).__name__})")
    try:
        for slot in driver.tuner_status(info):
            print(f"  tuner {slot.resource}: in_use={slot.in_use} channel={slot.channel or '-'} signal={slot.signal_strength} quality={slot.signal_quality}")
    except Exception as error:  # noqa: BLE001
        print(f"tuner status failed ({type(error).__name__})")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("address", help="tuner address, host:port, or playlist URL")
    parser.add_argument("--driver", choices=sorted(default_drivers()), help="only this driver")
    parser.add_argument("--user", default="", help="Tvheadend user name (the password is prompted)")
    args = parser.parse_args()
    secret = pack_secret(args.user, getpass.getpass("Tvheadend password: ")) if args.user else ""
    drivers = default_drivers()
    kinds = [args.driver] if args.driver else ["hdhomerun", "hdhr_compatible", "tvheadend"]
    found = [check(kind, drivers[kind], args.address, secret) for kind in kinds]
    return 0 if any(found) else 1


if __name__ == "__main__":
    raise SystemExit(main())
