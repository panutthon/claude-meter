"""claude-meter command-line interface."""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from dataclasses import asdict

from claude_meter import __version__, config, loop, service
from claude_meter.auth import AuthError, get_access_token
from claude_meter.usage import fetch_usage


LOG_MAX_BYTES = 1_000_000


def _redirect_output(log_file: str) -> None:
    """Send stdout/stderr to a file (needed under pythonw, which has no console).

    Rotates once to <name>.1 when the file exceeds LOG_MAX_BYTES at startup.
    """
    path = pathlib.Path(log_file).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
        path.replace(path.with_name(path.name + ".1"))
    stream = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream


def _cmd_run(args) -> int:
    if args.log_file:
        _redirect_output(args.log_file)
    cfg = config.load()
    loop.run(cfg)
    return 0


def _cmd_configure(args) -> int:
    cfg = config.load()
    if args.device_host:
        cfg.device_host = args.device_host
    if args.mode:
        cfg.mode = args.mode
    if args.transport:
        cfg.transport = args.transport
    if args.push_interval is not None:
        cfg.push_interval_sec = args.push_interval
    if args.force_push is not None:
        cfg.force_push_sec = args.force_push
    if args.gif is not None:
        cfg.gif_path = str(pathlib.Path(args.gif).expanduser().resolve()) if args.gif else ""
    p = config.save(cfg)
    print(f"wrote {p}")
    print(json.dumps(asdict(cfg), indent=2))
    return 0


def _cmd_show(_args) -> int:
    cfg = config.load()
    print(f"# {config.config_path()}")
    print(json.dumps(asdict(cfg), indent=2))
    return 0


def _cmd_check(_args) -> int:
    """Verify auth + API + device reachability without looping."""
    try:
        _, org = get_access_token()
        print(f"auth:   ok (org={org})")
    except AuthError as e:
        print(f"auth:   FAIL — {e}", file=sys.stderr)
        return 2

    try:
        data = fetch_usage()
        five = (data.get("five_hour") or {}).get("utilization")
        week = (data.get("seven_day") or {}).get("utilization")
        print(f"usage:  ok (5h={five}%, 7d={week}%)")
    except Exception as e:
        print(f"usage:  FAIL — {e}", file=sys.stderr)
        return 2

    cfg = config.load()
    print(f"config: {config.config_path()}")
    print(f"        device={cfg.device_host} mode={cfg.mode} "
          f"interval={cfg.push_interval_sec}s")
    return 0


def _cmd_install_service(_args) -> int:
    path = service.install()
    print(f"installed {path}")
    return 0


def _cmd_uninstall_service(_args) -> int:
    path = service.uninstall()
    if path is None:
        print("no service installed")
    else:
        print(f"removed {path}")
    return 0


def _cmd_status(_args) -> int:
    print(service.status())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="claude-meter",
        description="Push Claude Code usage to a tiny screen.",
    )
    p.add_argument("--version", action="version", version=f"claude-meter {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("run", help="Run the push loop in the foreground")
    pr.add_argument("--log-file", dest="log_file",
                    help="append output to this file instead of the console")
    pr.set_defaults(func=_cmd_run)
    sub.add_parser("check", help="Verify auth + API + config").set_defaults(
        func=_cmd_check)
    sub.add_parser("show",  help="Print the current config").set_defaults(
        func=_cmd_show)

    pc = sub.add_parser("configure", help="Update config values")
    pc.add_argument("--device-host",   help="IP or hostname of the clock, e.g. 192.168.1.50")
    pc.add_argument("--mode",          choices=["gif80", "photo240"])
    pc.add_argument("--transport",     choices=["geekmagic", "geekmagic-ultra", "geekmagic-classic"],
                    help="geekmagic auto-detects Ultra vs classic (default)")
    pc.add_argument("--push-interval", type=int, dest="push_interval",
                    help="seconds between pushes (default 60)")
    pc.add_argument("--force-push",    type=int, dest="force_push",
                    help="seconds between re-pushes of unchanged values (default 600)")
    pc.add_argument("--gif", dest="gif",
                    help="photo240 only: GIF to loop in the corner (--gif= to remove)")
    pc.set_defaults(func=_cmd_configure)

    sub.add_parser("install-service",
                   help="Install as launchd/systemd user service").set_defaults(
        func=_cmd_install_service)
    sub.add_parser("uninstall-service",
                   help="Remove the installed service").set_defaults(
        func=_cmd_uninstall_service)
    sub.add_parser("service-status",
                   help="Show status of the installed service").set_defaults(
        func=_cmd_status)

    return p


def main() -> None:
    args = build_parser().parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
