#!/usr/bin/env python3
"""Send one COOLMAY test frame on 0x102 (default: Y001 ON = cmd 9). Run on RK3588 with can0 up."""

import argparse
import sys

from hardware.plc_output_map import command_byte_for
from hardware.coolmay_plc import PLC_CAN_ID, send_plc_digital_output


def main() -> int:
    p = argparse.ArgumentParser(description="Send a single PLC digital output CAN command")
    p.add_argument("--y", default="Y001", help="PLC output id (e.g. Y001)")
    p.add_argument("--on", dest="turn_on", action="store_true", help="ON command")
    p.add_argument("--off", dest="turn_on", action="store_false", help="OFF command")
    p.set_defaults(turn_on=True)
    p.add_argument("--byte", type=int, default=None, help="Override command byte (debug)")
    args = p.parse_args()

    if args.byte is not None:
        from hardware.can_sender import enqueue_can_frame, start_can_monitor

        start_can_monitor()
        payload = [args.byte & 0xFF] + [0] * 7
        ok = enqueue_can_frame(PLC_CAN_ID, payload)
        print(f"enqueue 0x{PLC_CAN_ID:03X} {payload} -> {ok}")
        return 0 if ok else 1

    cmd = command_byte_for(args.y, args.turn_on)
    print(f"Sending {args.y} {'ON' if args.turn_on else 'OFF'} (cmd byte {cmd})")
    ok = send_plc_digital_output(args.y, args.turn_on)
    print("accepted:", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())