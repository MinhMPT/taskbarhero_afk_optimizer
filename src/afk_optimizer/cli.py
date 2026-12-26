"""
Unified CLI entrypoint for Taskbar Hero AFK Optimizer.

Examples:
    python -m afk_optimizer.cli on
    python -m afk_optimizer.cli off
    python -m afk_optimizer.cli off --shutdown --delay 30
    python -m afk_optimizer.cli status
"""

from __future__ import annotations

import argparse
import json
import sys

from .core import (
    AFKOptimizerEngine,
    OptimizerConfig,
    is_admin,
    read_telemetry,
    relaunch_as_admin,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="afk_optimizer",
        description="Bật/tắt chế độ tối ưu treo máy cho Taskbar Hero và khôi phục trạng thái gốc.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_on = sub.add_parser("on", help="Bật chế độ tối ưu treo máy")
    p_on.add_argument("--no-elevate", action="store_true", help="Không tự hỏi quyền Administrator")

    p_off = sub.add_parser("off", help="Khôi phục trạng thái ban đầu")
    p_off.add_argument("--no-elevate", action="store_true", help="Không tự hỏi quyền Administrator")
    p_off.add_argument(
        "--shutdown",
        action="store_true",
        help="Đóng nhẹ TaskBarHero và tắt máy an toàn sau khi khôi phục",
    )
    p_off.add_argument(
        "--delay",
        type=int,
        default=30,
        help="Số giây chờ trước khi Windows tắt máy (mặc định: 30)",
    )

    p_status = sub.add_parser("status", help="Xem trạng thái hiện tại và thông số phần cứng")
    p_status.add_argument("--full", action="store_true", help="Kèm đầy đủ thông số cấu hình phần cứng tĩnh")

    args = parser.parse_args(argv)
    cfg = OptimizerConfig.load()
    engine = AFKOptimizerEngine(cfg)

    if args.command == "status":
        payload = {
            "afk_active": engine.is_afk_active(),
            "is_admin": is_admin(),
            "telemetry": read_telemetry(cfg.target_process_name),
        }
        if getattr(args, "full", False):
            from .core import get_cpu_topology
            from .sysinfo import read_static_hardware_info

            payload["hardware"] = read_static_hardware_info(
                topo=get_cpu_topology(),
                display_profile=payload["telemetry"].get("display_profile"),
            )
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    if not is_admin() and not getattr(args, "no_elevate", False):
        print("Đang yêu cầu quyền Administrator để áp dụng đầy đủ tối ưu CPU/GPU...")
        forward = ["-m", "afk_optimizer.cli", args.command, "--no-elevate"]
        if args.command == "off" and args.shutdown:
            forward.extend(["--shutdown", "--delay", str(args.delay)])
        if relaunch_as_admin(module_args=forward):
            return 0
        print("Không thể nâng quyền Administrator, tiếp tục với quyền hiện tại...")

    if args.command == "on":
        ok, _ = engine.enable_afk(log_cb=print)
        return 0 if ok else 1

    if args.command == "off":
        if args.shutdown:
            ok, _ = engine.restore_and_safe_shutdown(log_cb=print, delay_seconds=args.delay)
        else:
            ok, _ = engine.disable_afk(log_cb=print)
        return 0 if ok else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
