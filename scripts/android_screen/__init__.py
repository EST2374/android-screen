"""android-screen: an Android device's screen live in a web page, and tools to drive it.

Modules: `adb` finds adb and the emulator and picks the device; `view` serves the live page;
`device_tools` reads the screen's elements, takes screenshots, installs and starts apps, reads
logcat and drives the emulator; `mcp` offers all of that to an agent as an MCP server.
"""

VERSION = "0.2.0"
