#!/usr/bin/env python3
"""Stands in for adb in the tests: answers like one emulator and logs every call.

The tests point ANDROID_SCREEN_ADB at this script. FAKE_ADB_LOG names the file that gets one
JSON list of arguments per call; FAKE_ADB_DEVICES lists the serials `adb devices` reports
(comma-separated, default emulator-5554).
"""

import json
import os
import sys

# The smallest valid PNG: one transparent pixel. FAKE_ADB_PNG_SIZE gives it another size in its
# header (the server reads only the header), to act out a turned screen.
PNG = bytearray.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)
if os.environ.get("FAKE_ADB_PNG_SIZE"):
    w, h = (int(n) for n in os.environ["FAKE_ADB_PNG_SIZE"].split("x"))
    PNG[16:24] = w.to_bytes(4, "big") + h.to_bytes(4, "big")

UI = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">\
<node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.example" \
content-desc="" clickable="false" enabled="true" bounds="[0,0][1080,2400]">\
<node index="0" text="Send" resource-id="com.example:id/send" class="android.widget.Button" \
package="com.example" content-desc="" clickable="true" enabled="true" bounds="[100,200][300,400]" />\
<node index="1" text="" resource-id="com.example:id/name" class="android.widget.EditText" \
package="com.example" content-desc="" clickable="true" enabled="true" focused="true" bounds="[0,500][1080,600]" />\
<node index="2" text="Hello world" resource-id="" class="android.widget.TextView" \
package="com.example" content-desc="" clickable="false" enabled="true" bounds="[0,700][1080,760]" />\
<node index="3" text="" resource-id="" class="android.widget.ImageButton" package="com.example" \
content-desc="Send later" clickable="true" enabled="true" bounds="[400,200][500,300]" />\
</node></hierarchy>
UI hierchary dumped to: /dev/tty"""

args = sys.argv[1:]
with open(os.environ["FAKE_ADB_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")

out = sys.stdout.write
if args[:1] == ["devices"]:
    out("List of devices attached\n")
    for serial in os.environ.get("FAKE_ADB_DEVICES", "emulator-5554").split(","):
        out(f"{serial}\tdevice product:fake model:Fake_Phone transport_id:1\n")
    sys.exit(0)
if args[:1] == ["-s"]:
    args = args[2:]
if args == ["shell", "getprop", "ro.product.model"]:
    out("Fake Phone\n")
elif args == ["shell", "getprop", "sys.boot_completed"]:
    out("1\n")
elif args == ["shell", "wm", "size"]:
    out("Physical size: 1080x2400\n")
elif args[:3] == ["exec-out", "screencap", "-p"]:
    sys.stdout.buffer.write(bytes(PNG))
elif args[:2] == ["exec-out", "screenrecord"]:
    sys.exit(1)
elif args[:3] == ["exec-out", "uiautomator", "dump"]:
    out(UI)
elif args[:4] == ["shell", "dumpsys", "activity", "activities"]:
    out("  topResumedActivity=ActivityRecord{1a2b u0 com.example/.MainActivity t12}\n")
elif args[:3] == ["shell", "pidof", "-s"]:
    out("1234\n" if args[3] == "com.example" else "")
elif args[:1] == ["logcat"]:
    out("12-16 13:00:00.000 I/Example( 1234): started\n12-16 13:00:01.000 E/Example( 1234): boom\n")
elif args[:4] == ["shell", "cmd", "package", "resolve-activity"]:
    out("priority=0 preferredOrder=0 match=0x108000\ncom.example/.MainActivity\n" if args[-1] == "com.example"
        else "No activity found\n")
elif args[:3] == ["shell", "am", "start"]:
    out("Starting: Intent { cmp=" + args[-1] + " }\nStatus: ok\n")
elif args[:2] == ["install", "-r"]:
    out("Performing Streamed Install\nSuccess\n")
elif args[:4] == ["shell", "pm", "list", "packages"]:
    out("package:org.other\npackage:com.example\n")
elif args[:1] == ["emu"]:
    out("OK\n")
# `shell input ...` and anything else: logged, no answer.
