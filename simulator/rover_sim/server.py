"""ESP32-compatible dual-channel Virtual Rover server (:8081 MJPEG + :8080 WS)."""

import asyncio
import contextlib
import json
from dataclasses import dataclass, field
from typing import Any

import websockets
from aiohttp import web
from websockets.asyncio.server import ServerConnection

from rover_sim.arenas import get_arena
from rover_sim.firmware_logic import VirtualFirmware
from rover_sim.physics import RoverPhysics
from rover_sim.renderer import CameraRenderer
from rover_sim.sensors import VirtualUltrasonic
from rover_sim.world import ArenaWorld

MJPEG_BOUNDARY = "123456789000000000000987654321"


@dataclass
class VirtualRoverServer:
    """Runs 50 Hz physics/firmware, 20 Hz WS telemetry (:8080), and 24 FPS MJPEG (:8081)."""

    arena_name: str = "indoor_lab"
    host: str = "127.0.0.1"
    ws_port: int = 8080
    stream_port: int = 8081
    fps: int = 24
    width: int = 320
    height: int = 240
    video_source: str | None = None

    world: ArenaWorld = field(init=False)
    physics: RoverPhysics = field(init=False)
    ultrasonic: VirtualUltrasonic = field(init=False)
    firmware: VirtualFirmware = field(init=False)
    renderer: CameraRenderer = field(init=False)
    _clients: set[ServerConnection] = field(default_factory=set, init=False)
    _latest_jpeg: bytes = field(default=b"", init=False)
    _latest_telemetry: dict[str, Any] = field(default_factory=dict, init=False)
    _tasks: list[asyncio.Task[None]] = field(default_factory=list, init=False)
    _http_runner: web.AppRunner | None = field(default=None, init=False)
    _ws_server: Any = field(default=None, init=False)
    _running: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.world = get_arena(self.arena_name)
        self.physics = RoverPhysics(world=self.world)
        self.ultrasonic = VirtualUltrasonic()
        self.firmware = VirtualFirmware(physics=self.physics, ultrasonic=self.ultrasonic)
        self.renderer = CameraRenderer(
            width=self.width,
            height=self.height,
            mars_theme=(self.arena_name == "mars_yard"),
            video_source=self.video_source,
        )
        self._latest_jpeg = self.renderer.render_jpeg(self.physics, self.world)
        self._latest_telemetry = self._build_telemetry_packet(
            self.firmware.tick(dt=0.02)
        )

    def reset_arena(self, arena_name: str | None = None) -> None:
        """Reset simulation state, optionally switching arena."""
        if arena_name:
            self.arena_name = arena_name
            self.world = get_arena(arena_name)
            self.physics.world = self.world
            self.renderer.mars_theme = arena_name == "mars_yard"
        self.physics.reset()
        self.ultrasonic.reset()
        self.firmware.reset()
        self._latest_jpeg = self.renderer.render_jpeg(self.physics, self.world)

    def _build_telemetry_packet(
        self, raw: dict[str, float | int | bool]
    ) -> dict[str, Any]:
        return {
            "type": "telemetry",
            "ts_ms": int(raw["ts_ms"]),
            "distance_cm": float(raw["distance_cm"]),
            "left_ticks": int(raw["left_ticks"]),
            "right_ticks": int(raw["right_ticks"]),
            "left_tps": float(raw["left_tps"]),
            "right_tps": float(raw["right_tps"]),
            "emergency_stop": bool(raw["emergency_stop"]),
            "wifi_rssi": -54,
        }

    async def start(self) -> None:
        """Start physics loop, MJPEG HTTP server, and WebSocket server."""
        self._running = True

        app = web.Application()
        app.router.add_get("/stream", self._handle_mjpeg_stream)
        app.router.add_get("/health", self._handle_health)
        self._http_runner = web.AppRunner(app)
        await self._http_runner.setup()
        site = web.TCPSite(self._http_runner, self.host, self.stream_port)
        await site.start()

        self._ws_server = await websockets.serve(
            self._handle_ws_client, self.host, self.ws_port
        )

        self._tasks = [
            asyncio.create_task(self._physics_loop()),
            asyncio.create_task(self._telemetry_broadcast_loop()),
            asyncio.create_task(self._render_loop()),
        ]

    async def stop(self) -> None:
        """Gracefully shut down all loops and network servers."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()

        if self._ws_server is not None:
            self._ws_server.close()
            await self._ws_server.wait_closed()
            self._ws_server = None

        if self._http_runner is not None:
            await self._http_runner.cleanup()
            self._http_runner = None

        self.renderer.close()

    async def _physics_loop(self) -> None:
        while self._running:
            raw = self.firmware.tick(dt=0.02)
            self._latest_telemetry = self._build_telemetry_packet(raw)
            await asyncio.sleep(0.02)

    async def _render_loop(self) -> None:
        interval = 1.0 / max(1, self.fps)
        while self._running:
            self._latest_jpeg = self.renderer.render_jpeg(self.physics, self.world)
            await asyncio.sleep(interval)

    async def _telemetry_broadcast_loop(self) -> None:
        while self._running:
            if self._clients:
                payload = json.dumps(self._latest_telemetry)
                stale: list[ServerConnection] = []
                for ws in list(self._clients):
                    try:
                        await ws.send(payload)
                    except Exception:
                        stale.append(ws)
                for ws in stale:
                    self._clients.discard(ws)
            await asyncio.sleep(0.05)  # 20 Hz telemetry

    async def _handle_ws_client(self, ws: ServerConnection) -> None:
        self._clients.add(ws)
        try:
            async for raw_msg in ws:
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8", errors="ignore")
                try:
                    msg = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue

                msg_type = msg.get("type")
                if msg_type == "cmd":
                    self.firmware.apply_cmd(
                        direction=str(msg.get("direction", "stop")),
                        speed=int(msg.get("speed", 0)),
                    )
                elif msg_type == "diff_cmd":
                    self.firmware.apply_diff_cmd(
                        left_speed=int(msg.get("left_speed", 0)),
                        right_speed=int(msg.get("right_speed", 0)),
                    )
                elif msg_type == "ping":
                    self.firmware.handle_ping()
                elif msg_type == "config":
                    if "pid_kp" in msg:
                        self.firmware.kp = float(msg["pid_kp"])
                    if "pid_ki" in msg:
                        self.firmware.ki = float(msg["pid_ki"])
                elif msg_type == "sim_reset":
                    self.reset_arena(msg.get("arena"))
        finally:
            self._clients.discard(ws)

    async def _handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "arena": self.arena_name})

    async def _handle_mjpeg_stream(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}",
                "Cache-Control": "no-cache, private",
                "Pragma": "no-cache",
            },
        )
        await response.prepare(request)
        interval = 1.0 / max(1, self.fps)
        try:
            while self._running:
                jpg = self._latest_jpeg
                if jpg:
                    header = (
                        f"--{MJPEG_BOUNDARY}\r\n"
                        "Content-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpg)}\r\n\r\n"
                    ).encode("ascii")
                    await response.write(header + jpg + b"\r\n")
                await asyncio.sleep(interval)
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        return response
