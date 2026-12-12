"""First-person 3D/2.5D OV2640 camera renderer and optional video passthrough."""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from rover_sim.physics import RoverPhysics
from rover_sim.world import ArenaWorld, SceneObject


@dataclass
class CameraRenderer:
    """Renders 3D perspective JPEG frames from the virtual rover's upper-deck pose."""

    width: int = 320
    height: int = 240
    fov_deg: float = 66.0
    jpeg_quality: int = 85
    camera_height_m: float = 0.22
    mars_theme: bool = False
    video_source: str | None = None

    def __post_init__(self) -> None:
        self._cap: cv2.VideoCapture | None = None
        if self.video_source:
            src: int | str = 0 if self.video_source == "webcam" else self.video_source
            cap = cv2.VideoCapture(src)
            if cap.isOpened():
                self._cap = cap

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def render_bgr(self, physics: RoverPhysics, world: ArenaWorld) -> np.ndarray:
        """Render a BGR frame (width x height) from current rover pose."""
        if self._cap is not None:
            ok, frame = self._cap.read()
            if not ok:
                # Loop video file if it reached EOF
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self._cap.read()
            if ok and frame is not None:
                return cv2.resize(frame, (self.width, self.height))

        w, h = self.width, self.height
        half_h = h // 2
        frame = np.empty((h, w, 3), dtype=np.uint8)

        # Sky / ceiling and floor base colors
        if self.mars_theme:
            sky_color = (120, 145, 195)
            floor_color = (70, 95, 155)
            wall_base = np.array([95, 115, 160], dtype=np.float32)
        else:
            sky_color = (210, 195, 180)
            floor_color = (125, 125, 120)
            wall_base = np.array([175, 175, 180], dtype=np.float32)

        frame[:half_h, :] = sky_color
        frame[half_h:, :] = floor_color

        # Subtle perspective floor grid lines
        self._draw_floor_grid(frame, physics)

        # Raycast perimeter walls across horizontal columns (fast vectorized/strided)
        fov_rad = math.radians(self.fov_deg)
        focal_px = (w * 0.5) / math.tan(fov_rad * 0.5)
        z_buffer = np.full(w, 20.0, dtype=np.float32)

        stride = 2 if w <= 320 else 4
        for col in range(0, w, stride):
            cam_x = (col - w * 0.5) / focal_px
            ray_angle = physics.theta + math.atan(cam_x)
            dist_m, hit_obj = _raycast_walls_only(
                physics.x, physics.y, ray_angle, world, max_range_m=15.0
            )
            perp_dist = max(0.05, dist_m * math.cos(math.atan(cam_x)))
            z_buffer[col : col + stride] = perp_dist

            wall_h_px = int((1.2 / perp_dist) * focal_px)
            y1 = max(0, half_h - int(wall_h_px * (1.0 - self.camera_height_m / 1.2)))
            y2 = min(h, y1 + wall_h_px)
            shade = max(0.35, min(1.0, 1.0 - perp_dist / 12.0))
            col_color = tuple(int(c) for c in (wall_base * shade))
            frame[y1:y2, col : col + stride] = col_color

        # Depth-sort arena objects back-to-front and project sprites
        visible_objs: list[tuple[float, float, SceneObject]] = []
        for obj in world.objects:
            dx = obj.x - physics.x
            dy = obj.y - physics.y
            dist = math.hypot(dx, dy)
            if dist < 0.12 or dist > 12.0:
                continue
            rel_angle = _wrap_angle(math.atan2(dy, dx) - physics.theta)
            if abs(rel_angle) > fov_rad * 0.75:
                continue
            perp = dist * math.cos(rel_angle)
            if perp <= 0.1:
                continue
            visible_objs.append((perp, rel_angle, obj))

        visible_objs.sort(key=lambda item: item[0], reverse=True)
        for perp_dist, rel_angle, obj in visible_objs:
            self._draw_object(frame, obj, perp_dist, rel_angle, focal_px, z_buffer)

        return frame

    def render_jpeg(self, physics: RoverPhysics, world: ArenaWorld) -> bytes:
        """Render and JPEG-encode a frame."""
        frame = self.render_bgr(physics, world)
        ok, buf = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
        )
        return buf.tobytes() if ok else b""

    def _draw_floor_grid(self, frame: np.ndarray, physics: RoverPhysics) -> None:
        h, w, _ = frame.shape
        half_h = h // 2
        grid_color = (95, 115, 165) if self.mars_theme else (105, 105, 100)
        for row in range(half_h + 6, h, 14):
            cv2.line(frame, (0, row), (w, row), grid_color, 1)

    def _draw_object(
        self,
        frame: np.ndarray,
        obj: SceneObject,
        perp_dist: float,
        rel_angle: float,
        focal_px: float,
        z_buffer: np.ndarray,
    ) -> None:
        h, w, _ = frame.shape
        half_h = h // 2

        screen_x = int(w * 0.5 + math.tan(rel_angle) * focal_px)
        proj_h = max(4, int((obj.height / perp_dist) * focal_px))
        proj_w = max(4, int((obj.width / perp_dist) * focal_px))

        # Ground contact bottom edge
        y_bottom = min(h - 1, half_h + int((self.camera_height_m / perp_dist) * focal_px))
        y_top = max(0, y_bottom - proj_h)
        x1 = max(0, screen_x - proj_w // 2)
        x2 = min(w - 1, screen_x + proj_w // 2)
        if x2 <= x1 or y_bottom <= y_top:
            return

        # Simple center-column wall occlusion check
        mid_col = max(0, min(w - 1, screen_x))
        if perp_dist > z_buffer[mid_col] + 0.15:
            return

        shade = max(0.45, min(1.0, 1.15 - perp_dist / 10.0))

        if obj.kind == "person":
            self._draw_person(frame, x1, y_top, x2, y_bottom, shade)
        elif obj.kind == "chair":
            self._draw_chair(frame, x1, y_top, x2, y_bottom, shade)
        elif obj.kind == "potted_plant":
            self._draw_potted_plant(frame, x1, y_top, x2, y_bottom, shade)
        elif obj.kind == "beacon":
            self._draw_beacon(frame, x1, y_top, x2, y_bottom)
        else:
            color = tuple(int(c * shade) for c in obj.color_bgr)
            cv2.rectangle(frame, (x1, y_top), (x2, y_bottom), color, -1)
            cv2.rectangle(frame, (x1, y_top), (x2, y_bottom), (40, 40, 40), 1)

    def _draw_person(
        self, frame: np.ndarray, x1: int, y1: int, x2: int, y2: int, shade: float
    ) -> None:
        pw = max(4, x2 - x1)
        ph = max(8, y2 - y1)
        cx = (x1 + x2) // 2
        # Head
        head_r = max(2, pw // 4)
        head_y = y1 + head_r + 1
        skin = (int(165 * shade), int(195 * shade), int(235 * shade))
        cv2.circle(frame, (cx, head_y), head_r, skin, -1)
        # Torso (jacket)
        torso_top = y1 + int(ph * 0.18)
        torso_bot = y1 + int(ph * 0.56)
        jacket = (int(175 * shade), int(95 * shade), int(55 * shade))
        cv2.rectangle(
            frame,
            (x1 + pw // 6, torso_top),
            (x2 - pw // 6, torso_bot),
            jacket,
            -1,
        )
        # Legs
        pants = (int(85 * shade), int(65 * shade), int(50 * shade))
        leg_w = max(2, pw // 4)
        cv2.rectangle(frame, (x1 + pw // 5, torso_bot), (x1 + pw // 5 + leg_w, y2), pants, -1)
        cv2.rectangle(frame, (x2 - pw // 5 - leg_w, torso_bot), (x2 - pw // 5, y2), pants, -1)

    def _draw_chair(
        self, frame: np.ndarray, x1: int, y1: int, x2: int, y2: int, shade: float
    ) -> None:
        pw = max(4, x2 - x1)
        ph = max(6, y2 - y1)
        wood = (int(60 * shade), int(105 * shade), int(160 * shade))
        dark = (int(40 * shade), int(70 * shade), int(110 * shade))
        seat_y = y1 + int(ph * 0.55)
        # Backrest
        cv2.rectangle(frame, (x1 + pw // 8, y1), (x2 - pw // 8, seat_y), wood, -1)
        # Seat
        cv2.rectangle(frame, (x1, seat_y), (x2, seat_y + max(2, ph // 10)), dark, -1)
        # Legs
        leg_w = max(2, pw // 7)
        cv2.rectangle(frame, (x1, seat_y), (x1 + leg_w, y2), dark, -1)
        cv2.rectangle(frame, (x2 - leg_w, seat_y), (x2, y2), dark, -1)

    def _draw_potted_plant(
        self, frame: np.ndarray, x1: int, y1: int, x2: int, y2: int, shade: float
    ) -> None:
        pw = max(4, x2 - x1)
        ph = max(6, y2 - y1)
        cx = (x1 + x2) // 2
        pot_top = y1 + int(ph * 0.62)
        # Terracotta pot
        pot_color = (int(65 * shade), int(100 * shade), int(175 * shade))
        cv2.rectangle(frame, (x1 + pw // 5, pot_top), (x2 - pw // 5, y2), pot_color, -1)
        # Leafy foliage
        leaf_color = (int(45 * shade), int(165 * shade), int(55 * shade))
        cv2.circle(frame, (cx, y1 + int(ph * 0.35)), max(3, pw // 2), leaf_color, -1)
        cv2.circle(
            frame,
            (cx - pw // 4, y1 + int(ph * 0.42)),
            max(2, pw // 3),
            (int(35 * shade), int(140 * shade), int(45 * shade)),
            -1,
        )
        cv2.circle(
            frame,
            (cx + pw // 4, y1 + int(ph * 0.42)),
            max(2, pw // 3),
            (int(35 * shade), int(140 * shade), int(45 * shade)),
            -1,
        )

    def _draw_beacon(
        self, frame: np.ndarray, x1: int, y1: int, x2: int, y2: int
    ) -> None:
        cx = (x1 + x2) // 2
        pw = max(4, x2 - x1)
        half_pole = max(1, pw // 6)
        cv2.rectangle(
            frame, (cx - half_pole, y1), (cx + half_pole, y2), (200, 200, 200), -1
        )
        cv2.circle(frame, (cx, y1 + max(2, pw // 3)), max(3, pw // 2), (50, 240, 50), -1)


def _raycast_walls_only(
    ox: float, oy: float, angle_rad: float, world: ArenaWorld, max_range_m: float = 15.0
) -> tuple[float, None]:
    dx = math.cos(angle_rad)
    dy = math.sin(angle_rad)
    best_t = max_range_m
    if abs(dx) > 1e-9:
        for wx in (0.0, world.width_m):
            t = (wx - ox) / dx
            if 0.0 < t < best_t:
                hy = oy + t * dy
                if 0.0 <= hy <= world.height_m:
                    best_t = t
    if abs(dy) > 1e-9:
        for wy in (0.0, world.height_m):
            t = (wy - oy) / dy
            if 0.0 < t < best_t:
                hx = ox + t * dx
                if 0.0 <= hx <= world.width_m:
                    best_t = t
    return best_t, None


def _wrap_angle(angle: float) -> float:
    return (angle + math.pi) % (2.0 * math.pi) - math.pi
