"""Read the numbers Karnage shows, from the local HWInfoSever websocket."""

import base64
import json
import os
import re
import socket
import struct
import time
from dataclasses import dataclass, field


HOST = "127.0.0.1"
PORT = 15500
CACHE_WARMING = "缓存未初始化"
REPLY_TIMEOUT_S = 4.0


@dataclass
class Sample:
    group: str
    name: str
    value: object
    units: str


@dataclass
class Reading:
    ok: bool = False
    error: str = ""
    cpu_name: str = "CPU"
    gpu_name: str = "GPU"
    cpu_temp: float | None = None
    cpu_usage: float | None = None
    cpu_clock: float | None = None
    cpu_power: float | None = None
    cpu_voltage: float | None = None
    gpu_temp: float | None = None
    gpu_hotspot: float | None = None
    gpu_usage: float | None = None
    gpu_clock: float | None = None
    gpu_mem_clock: float | None = None
    gpu_power: float | None = None
    gpu_voltage: float | None = None
    gpu_vram_mb: float | None = None
    gpu_vram_total_gb: float | None = None
    ram_load: float | None = None
    ram_used_mb: float | None = None
    ram_total_mb: float | None = None
    pump_rpm: float | None = None
    cpu_fan_rpm: float | None = None
    net_down: float | None = None
    net_up: float | None = None
    disks: list = field(default_factory=list)


def _num(sample: Sample | None) -> float | None:
    if sample is None or sample.value is None:
        return None
    try:
        return float(sample.value)
    except (TypeError, ValueError):
        return None


def _flatten(node, group: str | None, name: str, out: list[Sample]) -> None:
    if isinstance(node, dict):
        if "value" in node and "units" in node and not isinstance(node["value"], (dict, list)):
            if group is not None:
                out.append(Sample(group, name, node["value"], str(node.get("units") or "")))
            return
        for key, value in node.items():
            if key in ("value", "units"):
                continue
            if group is None:
                _flatten(value, str(key), str(key), out)
            else:
                _flatten(value, group, str(key), out)
    elif isinstance(node, list):
        for item in node:
            _flatten(item, group, name, out)


def _first(rows: list[Sample], name: str, group_has: str | None = None, group_prefix: str | None = None) -> Sample | None:
    for row in rows:
        if row.name != name:
            continue
        if group_has is not None and group_has not in row.group:
            continue
        if group_prefix is not None and not row.group.startswith(group_prefix):
            continue
        return row
    return None


def _gpu_group(rows: list[Sample]) -> str | None:
    groups = []
    for row in rows:
        if row.group.startswith("GPU [") and row.group not in groups:
            groups.append(row.group)
    for group in groups:
        if "9070" in group or "Radeon" in group:
            return group
    return groups[0] if groups else None


def _sum_named(rows: list[Sample], name: str) -> float | None:
    total = 0.0
    found = False
    for row in rows:
        if row.name == name:
            value = _num(row)
            if value is not None:
                total += value
                found = True
    return total if found else None


def parse_reading(result: dict) -> Reading:
    rows: list[Sample] = []
    _flatten(result, None, "", rows)
    reading = Reading(ok=True)

    for row in rows:
        if row.group.startswith("CPU [#0]:"):
            reading.cpu_name = row.group.split(":", 1)[1].strip()
            reading.cpu_name = re.sub(r"^Intel Core\s+", "", reading.cpu_name)
            break

    gpu_group = _gpu_group(rows)
    if gpu_group:
        match = re.search(r"(RX\s+\d+\s*XT|RTX\s+\d+\s*\w*)", gpu_group)
        reading.gpu_name = match.group(1) if match else "GPU"
        total = re.search(r"(\d+)\s*G\b", gpu_group)
        if total:
            reading.gpu_vram_total_gb = float(total.group(1))

    def gpu(name: str) -> float | None:
        if not gpu_group:
            return None
        return _num(_first(rows, name, group_has=gpu_group))

    reading.cpu_temp = (
        _num(_first(rows, "CPU Package [Temperature]", group_has=": DTS"))
        or _num(_first(rows, "CPU Package [Temperature]", group_has=": Enhanced"))
        or _num(_first(rows, "CPU Package [Temperature]"))
    )
    reading.cpu_usage = _num(_first(rows, "Total CPU Usage [Usage]", group_prefix="CPU ["))
    reading.cpu_clock = _num(_first(rows, "Average Effective Clock [Clock]", group_prefix="CPU ["))
    reading.cpu_power = _num(_first(rows, "CPU Package Power [Power]"))
    reading.cpu_voltage = _num(_first(rows, "CPU DLVRin Vcore [Voltage]")) or _num(
        next((row for row in rows if "Vcore" in row.name and row.name.endswith("[Voltage]")), None)
    )

    reading.gpu_temp = gpu("GPU Temperature [Temperature]")
    reading.gpu_hotspot = gpu("GPU Hot Spot Temperature [Temperature]")
    reading.gpu_usage = gpu("GPU Utilization [Usage]")
    if reading.gpu_usage is None:
        reading.gpu_usage = gpu("GPU D3D Usage [Usage]")
    reading.gpu_clock = gpu("GPU Clock [Clock]")
    reading.gpu_mem_clock = gpu("GPU Memory Clock [Clock]")
    reading.gpu_power = gpu("Total Board Power (TBP) [Power]") or gpu("Total Graphics Power (TGP) [Power]")
    reading.gpu_voltage = gpu("GPU Core Voltage (VDDCR_GFX) [Voltage]")
    reading.gpu_vram_mb = gpu("GPU D3D Memory Dedicated [Other]")

    reading.ram_load = _num(_first(rows, "Physical Memory Load [Other]"))
    reading.ram_used_mb = _num(_first(rows, "Physical Memory Used [Other]"))
    available = _num(_first(rows, "Physical Memory Available [Other]"))
    if reading.ram_used_mb is not None and available is not None:
        reading.ram_total_mb = reading.ram_used_mb + available

    reading.pump_rpm = _num(_first(rows, "AIO Pump [Fan]"))
    reading.cpu_fan_rpm = _num(_first(rows, "CPU [Fan]"))
    reading.net_down = _sum_named(rows, "Current DL rate [Other]")
    reading.net_up = _sum_named(rows, "Current UP rate [Other]")

    letters = []
    for row in rows:
        if row.name != "Drive Temperature [Temperature]":
            continue
        match = re.search(r"\[([A-Z]:)\]", row.group)
        if not match or "S.M.A.R.T." not in row.group:
            continue
        letter = match.group(1)
        activity = _num(
            _first(rows, "Total Activity [Usage]", group_has=f"[{letter}]", group_prefix="Drive:")
        )
        letters.append((letter, _num(row), activity))
    reading.disks = sorted(letters, key=lambda item: item[0])
    return reading


class SensorLink:
    """One websocket to HWInfoSever. Asks only for getAllSensorsData."""

    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._buf = b""

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        self._buf = b""
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def poll(self) -> Reading:
        last = Reading(ok=False, error="sensor read failed")
        for _attempt in range(2):
            try:
                self._ensure()
                self._send_text(json.dumps({"method": "getAllSensorsData"}))
                deadline = time.monotonic() + REPLY_TIMEOUT_S
                while True:
                    data = json.loads(self._recv_text())
                    if not isinstance(data, dict) or data.get("status") != "ok" or "result" in data:
                        break
                    # The service interleaves status notices with sensor replies.
                    if time.monotonic() >= deadline:
                        raise TimeoutError("sensor reply timed out")
            except Exception as exc:
                self.close()
                last = Reading(ok=False, error=str(exc))
                continue
            # The service only populates its cache while a client stays connected.
            # An application-level error leaves the WebSocket usable for the next poll.
            return self._reading_from(data)
        return last

    def poll_ready(self, timeout: float = 10.0) -> Reading:
        """Give a cold cache time to warm up for one-shot callers."""
        deadline = time.monotonic() + timeout
        reading = self.poll()
        while reading.error == CACHE_WARMING:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(1.0, remaining))
            reading = self.poll()
        return reading

    def _reading_from(self, data: object) -> Reading:
        if not isinstance(data, dict):
            return Reading(ok=False, error="sensor reply was not a message")
        result = data.get("result")
        if data.get("code") != 200 or not isinstance(result, dict):
            return Reading(ok=False, error="sensor server rejected getAllSensorsData")
        if "error" in result and len(result) == 1:
            return Reading(ok=False, error=str(result.get("error")))
        return parse_reading(result)

    def _ensure(self) -> None:
        if self._sock is not None:
            return
        sock = socket.create_connection((HOST, PORT), timeout=REPLY_TIMEOUT_S)
        self._sock = sock
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET / HTTP/1.1\r\nHost: {HOST}:{PORT}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(request.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("sensor handshake closed")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("sensor server did not accept the websocket")
        self._buf = rest

    def _send_text(self, text: str) -> None:
        assert self._sock is not None
        data = text.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        header += mask
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self._sock.sendall(bytes(header) + masked)

    def _read_exact(self, count: int) -> bytes:
        assert self._sock is not None
        while len(self._buf) < count:
            chunk = self._sock.recv(1 << 20)
            if not chunk:
                raise ConnectionError("sensor connection closed")
            self._buf += chunk
        part = self._buf[:count]
        self._buf = self._buf[count:]
        return part

    def _recv_text(self) -> str:
        parts: list[bytes] = []
        while True:
            header = self._read_exact(2)
            first, second = header[0], header[1]
            opcode = first & 0x0F
            fin = bool(first & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            if second & 0x80:
                mask = self._read_exact(4)
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(self._read_exact(length)))
            else:
                payload = self._read_exact(length)
            if opcode == 0x8:
                raise ConnectionError("sensor server closed the websocket")
            if opcode == 0x9:
                self._pong(payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x0, 0x1):
                parts.append(payload)
                if fin:
                    return b"".join(parts).decode("utf-8", "replace")
                continue
            raise ConnectionError(f"unexpected websocket opcode {opcode}")

    def _pong(self, payload: bytes) -> None:
        assert self._sock is not None
        mask = os.urandom(4)
        frame = bytearray([0x8A, 0x80 | len(payload)])
        frame += mask
        frame += bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self._sock.sendall(bytes(frame))
