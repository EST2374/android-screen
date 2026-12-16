#!/usr/bin/env python3
"""Stands in for adb in the tests: answers like one emulator and logs every call.

FAKE_ADB_LOG names the file that gets one JSON list of arguments per call; FAKE_ADB_DEVICES
lists the serials that `adb devices` reports (comma-separated, default emulator-5554).
"""

import json
import os
import sys

# The smallest valid PNG: one transparent pixel. The server only checks the signature.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)

args = sys.argv[1:]
with open(os.environ["FAKE_ADB_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")

if args[:1] == ["devices"]:
    print("List of devices attached")
    for serial in os.environ.get("FAKE_ADB_DEVICES", "emulator-5554").split(","):
        print(f"{serial}\tdevice")
    sys.exit(0)
if args[:1] == ["-s"]:
    args = args[2:]
if args == ["shell", "getprop", "ro.product.model"]:
    print("Fake Phone")
elif args == ["shell", "getprop", "sys.boot_completed"]:
    print("1")
elif args == ["shell", "wm", "size"]:
    print("Physical size: 1080x2400")
elif args[:3] == ["exec-out", "screencap", "-p"]:
    sys.stdout.buffer.write(PNG)
elif args[:2] == ["exec-out", "screenrecord"]:
    sys.exit(1)
# `shell input ...` and anything else: logged, no answer.
