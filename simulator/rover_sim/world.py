"""2D/3D virtual obstacle arena geometry, raycasting, and collision detection."""

import math
from dataclasses import dataclass, field


@dataclass(slots=True)
class SceneObject:
    """An obstacle or landmark in the virtual arena."""

    kind: str  # "wall" | "box" | "rock" | "person" | "chair" | "potted_plant" | "beacon"
    x: float
    y: float
    width: float
    depth: float
    height: float
    color_bgr: tuple[int, int, int] = (128, 128, 128)
    solid: bool = True

    @property
    def min_x(self) -> float:
        return self.x - self.width / 2.0

    @property
    def max_x(self) -> float:
        return self.x + self.width / 2.0

    @property
    def min_y(self) -> float:
        return self.y - self.depth / 2.0

    @property
    def max_y(self) -> float:
        return self.y + self.depth / 2.0


@dataclass
class ArenaWorld:
    """Bounded arena containing solid obstacles and visual landmarks."""

    width_m: float = 6.0
    height_m: float = 6.0
    objects: list[SceneObject] = field(default_factory=list)
    spawn_x: float = 1.0
    spawn_y: float = 3.0
    spawn_theta: float = 0.0

    def check_collision(self, x: float, y: float, radius_m: float = 0.13) -> bool:
        """Return True if a circle at (x, y) overlaps arena walls or any solid object."""
        if (
            x - radius_m < 0.0
            or x + radius_m > self.width_m
            or y - radius_m < 0.0
            or y + radius_m > self.height_m
        ):
            return True

        for obj in self.objects:
            if not obj.solid:
                continue
            closest_x = max(obj.min_x, min(x, obj.max_x))
            closest_y = max(obj.min_y, min(y, obj.max_y))
            dx = x - closest_x
            dy = y - closest_y
            if dx * dx + dy * dy < radius_m * radius_m:
                return True
        return False

    def raycast(
        self,
        origin_x: float,
        origin_y: float,
        angle_rad: float,
        max_range_m: float = 4.0,
    ) -> tuple[float, SceneObject | None]:
        """Cast a 2D ray and return (distance_m, hit_object_or_None)."""
        dx = math.cos(angle_rad)
        dy = math.sin(angle_rad)

        best_t = max_range_m
        best_obj: SceneObject | None = None

        # Intersect with outer arena boundary walls
        if abs(dx) > 1e-9:
            for wall_x in (0.0, self.width_m):
                t = (wall_x - origin_x) / dx
                if 0.0 < t < best_t:
                    hit_y = origin_y + t * dy
                    if 0.0 <= hit_y <= self.height_m:
                        best_t = t
                        best_obj = None

        if abs(dy) > 1e-9:
            for wall_y in (0.0, self.height_m):
                t = (wall_y - origin_y) / dy
                if 0.0 < t < best_t:
                    hit_x = origin_x + t * dx
                    if 0.0 <= hit_x <= self.width_m:
                        best_t = t
                        best_obj = None

        # Intersect with each solid AABB object using slab method
        for obj in self.objects:
            if not obj.solid:
                continue
            t_hit = _ray_aabb(origin_x, origin_y, dx, dy, obj)
            if t_hit is not None and 0.0 < t_hit < best_t:
                best_t = t_hit
                best_obj = obj

        return best_t, best_obj


def _ray_aabb(
    ox: float, oy: float, dx: float, dy: float, obj: SceneObject
) -> float | None:
    """Slab ray-AABB intersection returning entry distance t > 0, or None."""
    if abs(dx) < 1e-9:
        if ox < obj.min_x or ox > obj.max_x:
            return None
        tx_min, tx_max = -math.inf, math.inf
    else:
        t1 = (obj.min_x - ox) / dx
        t2 = (obj.max_x - ox) / dx
        tx_min, tx_max = min(t1, t2), max(t1, t2)

    if abs(dy) < 1e-9:
        if oy < obj.min_y or oy > obj.max_y:
            return None
        ty_min, ty_max = -math.inf, math.inf
    else:
        t1 = (obj.min_y - oy) / dy
        t2 = (obj.max_y - oy) / dy
        ty_min, ty_max = min(t1, t2), max(t1, t2)

    t_enter = max(tx_min, ty_min)
    t_exit = min(tx_max, ty_max)

    if t_exit < 0.0 or t_enter > t_exit:
        return None
    return t_enter if t_enter > 0.0 else t_exit
