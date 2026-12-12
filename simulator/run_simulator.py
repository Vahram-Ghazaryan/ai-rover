"""CLI runner for the Virtual 4WD Rover Digital Twin (:8080 WS + :8081 MJPEG)."""

import argparse
import asyncio
import contextlib
import signal

from rover_sim.server import VirtualRoverServer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Virtual 4WD AI Vision Rover Simulator")
    parser.add_argument(
        "--arena",
        default="indoor_lab",
        choices=["indoor_lab", "mars_yard"],
        help="Obstacle arena preset",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host address")
    parser.add_argument("--ws-port", type=int, default=8080, help="WebSocket port")
    parser.add_argument("--stream-port", type=int, default=8081, help="MJPEG stream port")
    parser.add_argument("--width", type=int, default=320, help="Camera frame width")
    parser.add_argument("--height", type=int, default=240, help="Camera frame height")
    parser.add_argument("--fps", type=int, default=24, help="Camera stream FPS")
    parser.add_argument(
        "--video-source",
        default=None,
        help="Optional passthrough ('webcam' or path to MP4 file)",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    server = VirtualRoverServer(
        arena_name=args.arena,
        host=args.host,
        ws_port=args.ws_port,
        stream_port=args.stream_port,
        width=args.width,
        height=args.height,
        fps=args.fps,
        video_source=args.video_source,
    )
    await server.start()
    print(
        f"Virtual Rover started ({args.arena}): "
        f"WS ws://{args.host}:{args.ws_port}/ws | "
        f"MJPEG http://{args.host}:{args.stream_port}/stream"
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    try:
        await stop_event.wait()
    finally:
        await server.stop()


if __name__ == "__main__":
    asyncio.run(main())
