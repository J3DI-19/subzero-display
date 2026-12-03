"""Push a JPEG to the Subzero LCD over its HID interface."""

import os
import struct
import time

import hid

VID = 0x1900
PID = 0x3005
REPORT = 1024
# The panel takes a report about once a millisecond. Writing faster than that
# fills its parser and it keeps showing the last complete picture.
GAP_S = 0.002
# The controller may take over 200 ms to answer CONNECT after waking.
KEEPALIVE_REPLY_MS = 300
DRAW_REPLY_MS = 8


class Panel:
    def __init__(self) -> None:
        self._device = None

    @property
    def open_ok(self) -> bool:
        return self._device is not None

    def close(self) -> None:
        device = self._device
        self._device = None
        if device is not None:
            try:
                device.close()
            except Exception:
                pass

    def open(self) -> None:
        self.close()
        serial = os.environ.get("SUBZERO_LCD_SERIAL", "").strip()
        candidates = [info for info in hid.enumerate(VID, PID)
                      if info.get("interface_number") in (0, -1)
                      and (not serial or info.get("serial_number") == serial)]
        # Only the vendor HID collection carries LCD reports.
        vendor = [info for info in candidates if info.get("usage_page", 0) >= 0xFF00]
        candidates = vendor or candidates
        if not candidates:
            raise OSError("No matching Subzero LCD was found")
        if len(candidates) > 1:
            raise OSError("Multiple Subzero LCD interfaces found. Set SUBZERO_LCD_SERIAL to choose a device.")
        device = hid.device()
        device.open_path(candidates[0]["path"])
        try:
            device.set_nonblocking(0)
        except Exception:
            device.close()
            raise
        self._device = device

    def wake(self, brightness: int = 100) -> None:
        self._write(b"DIS")
        self._pace()
        level = max(0, min(100, int(brightness)))
        self._write(b"LIG", b"\x00\x00" + bytes([level]))
        self._pace()
        self._drain()

    def heartbeat(self, *, wait_for_reply: bool = True) -> bytes:
        self._write(b"CONNECT")
        self._pace()
        return self._drain(KEEPALIVE_REPLY_MS) if wait_for_reply else b""

    def show_jpeg(self, blob: bytes) -> None:
        # The live draw command carries a 32-byte header in the same stream as
        # the JPEG. Zero region fields request a full-screen update.
        header = struct.pack(">8sI20x", b"CRT\x00\x00DRA", len(blob) + 32)
        frame = header + blob
        for offset in range(0, len(frame), REPORT):
            self._write_raw(frame[offset : offset + REPORT])
            self._pace()
        self._write(b"STP")
        self._pace()
        self._drain(DRAW_REPLY_MS)

    def _write(self, tag: bytes, tail: bytes = b"") -> None:
        self._write_raw(b"CRT\x00\x00" + tag + tail)

    def _write_raw(self, payload: bytes) -> None:
        if self._device is None:
            raise OSError("display is not open")
        packet = bytearray(1 + REPORT)
        packet[1 : 1 + len(payload)] = payload[:REPORT]
        written = self._device.write(bytes(packet))
        if written < 0:
            err = self._device.error()
            self.close()
            raise OSError(err or "HID write failed")

    def _pace(self) -> None:
        time.sleep(GAP_S)

    def _drain(self, first_timeout_ms: int = 20) -> bytes:
        if self._device is None:
            return b""
        got = bytearray()
        for index in range(8):
            chunk = self._device.read(512, first_timeout_ms if index == 0 else DRAW_REPLY_MS)
            if not chunk:
                break
            got += bytes(chunk)
        return bytes(got)
