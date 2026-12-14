import math
from collections.abc import Callable
from dataclasses import dataclass
import pygame
from augments import AugmentEffect, PLASMA_DAMAGE_MULT

BASE_TANK_HP = 100
BASE_BULLET_DAMAGE = 40
MIN_BULLET_RADIUS = 3
GROWING_DAMAGE_MULT = 0.75
BASE_POISON_DAMAGE = 7
DEFAULT_PROJECTILE_COLOR = (255, 225, 150)
GUARD_COOLDOWN = 5.0
REGEN_INTERVAL = 0.25
BURST_INTERVAL = 0.09
DEFAULT_LASER_RANGE = 1400.0


def _projectile_damage(base: int, decrease: float, fixed_bonus: int, increase: float) -> int:
    return max(0, round((base * decrease + fixed_bonus) * increase))


def _tint_color(color: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    """RGB 색상을 밝게/어둡게 조절 (factor > 1 밝게, < 1 어둡게)"""
    r = max(0, min(255, int(color[0] * factor)))
    g = max(0, min(255, int(color[1] * factor)))
    b = max(0, min(255, int(color[2] * factor)))
    return (r, g, b)


class LaserBeam:
    """발사 즉시 직선으로 뻗어 나가는 레이저 빔"""
    def __init__(
        self,
        start_x: float,
        start_y: float,
        angle_deg: float,
        owner_id: int,
        damage: int,
        walls: list[pygame.Rect],
        lifesteal_ratio: float = 0.0,
        color: tuple[int, int, int] = (215, 95, 255),
        max_length: float = DEFAULT_LASER_RANGE,
        bounce_count: int = 0,
        width_scale: float = 1.0,
        poisons_on_hit: bool = False,
        slows_on_hit: bool = False,
    ):
        self.start_x = start_x
        self.start_y = start_y
        self.angle_deg = angle_deg
        rad = math.radians(angle_deg)
        self.dx = math.cos(rad)
        self.dy = math.sin(rad)
        self.owner_id = owner_id
        self.damage = damage
        self.lifesteal_ratio = lifesteal_ratio
        self.poisons_on_hit = poisons_on_hit
        self.slows_on_hit = slows_on_hit
        self.color = color
        self.width_scale = width_scale
        self.lifetime = 0.16
        self.max_lifetime = 0.16
        self.active = True

        self.wall_impacts: list[tuple[int, pygame.Rect]] = []
        self.points = self._trace_beam(walls, max_length, bounce_count)

    def _trace_beam(self, walls, remaining, bounce_count):
        x, y = self.start_x, self.start_y
        dx, dy = self.dx, self.dy
        points = [(x, y)]
        epsilon = 1e-7

        for _ in range(bounce_count + 1):
            distance = remaining
            flip_x = flip_y = False
            contacts = []

            for wall in walls:
                if wall.left < x < wall.right and wall.top < y < wall.bottom:
                    self.wall_impacts.append((len(points), wall))
                    return points + [(x, y)]

                faces = []
                if abs(dx) > epsilon:
                    edge = wall.left if dx > 0 else wall.right
                    t = (edge - x) / dx
                    if wall.top - epsilon <= y + t * dy <= wall.bottom + epsilon:
                        faces.append((t, True))
                if abs(dy) > epsilon:
                    edge = wall.top if dy > 0 else wall.bottom
                    t = (edge - y) / dy
                    if wall.left - epsilon <= x + t * dx <= wall.right + epsilon:
                        faces.append((t, False))

                for t, vertical in faces:
                    if t <= epsilon or t > distance + epsilon:
                        continue
                    if t < distance - epsilon:
                        distance = t
                        contacts.clear()
                        flip_x = flip_y = False
                    if wall not in contacts:
                        contacts.append(wall)
                    flip_x |= vertical
                    flip_y |= not vertical

            x, y = x + dx * distance, y + dy * distance
            points.append((x, y))
            self.wall_impacts.extend((len(points) - 1, wall) for wall in contacts)
            remaining -= distance
            if not contacts or remaining <= epsilon:
                break
            if flip_x:
                dx = -dx
            if flip_y:
                dy = -dy

        return points

    def hit_distance(self, tank) -> float | None:
        if not tank.alive:
            return None
        traveled = 0.0
        radius = tank.hit_radius if tank.player_id == self.owner_id else tank.guard_radius
        for index, ((x, y), (end_x, end_y)) in enumerate(zip(self.points, self.points[1:])):
            dx, dy = end_x - x, end_y - y
            length = math.hypot(dx, dy)
            if length == 0:
                continue
            if index > 0 or tank.player_id != self.owner_id:
                projection = ((tank.x - x) * dx + (tank.y - y) * dy) / length**2
                t = max(0.0, min(1.0, projection))
                dist_sq = (tank.x - x - t * dx)**2 + (tank.y - y - t * dy)**2
                if dist_sq <= (radius + 5 * self.width_scale)**2:
                    return traveled + t * length
            traveled += length
        return None

    def try_block(self, tank, distance: float) -> bool:
        for index, ((x, y), (end_x, end_y)) in enumerate(zip(self.points, self.points[1:]), 1):
            dx, dy = end_x - x, end_y - y
            length = math.hypot(dx, dy)
            if length and distance <= length + 1e-7:
                if not tank.try_guard():
                    return False
                fraction = max(0.0, min(1.0, distance / length))
                self.points[index:] = [(x + dx * fraction, y + dy * fraction)]
                self.wall_impacts = [(i, wall) for i, wall in self.wall_impacts if i < index]
                return True
            distance -= length
        return False

    def update(self, dt: float):
        if not self.active:
            return
        self.lifetime -= dt
        if self.lifetime <= 0:
            self.active = False

    def draw(self, screen: pygame.Surface):
        if not self.active:
            return
        alpha_ratio = max(0.0, min(1.0, self.lifetime / self.max_lifetime))
        outer_w = max(1, round(max(4, int(12 * alpha_ratio)) * self.width_scale))
        core_w = max(1, round(max(2, int(5 * alpha_ratio)) * self.width_scale))

        points = [(round(x), round(y)) for x, y in self.points]
        pygame.draw.lines(screen, self.color, False, points, outer_w)
        pygame.draw.lines(screen, (250, 235, 255), False, points, core_w)


class Bullet:
    def __init__(
        self,
        x: float,
        y: float,
        angle_deg: float,
        owner_id: int,
        damage: int = BASE_BULLET_DAMAGE,
        speed: float = 520.0,
        bounce_left: int = 0,
        radius: int = 5,
        lifesteal_ratio: float = 0.0,
        accent_color: tuple[int, int, int] | None = None,
        growing: bool = False,
        damage_mult: float = 1.0,
        penetrates_walls: bool = False,
        max_range: float | None = None,
        explosive: bool = False,
        poisons_on_hit: bool = False,
        slows_on_hit: bool = False,
        wall_bounce_damage: int = 0,
        flat_damage_bonus: int = 0,
        damage_reduction_mult: float = 1.0,
        core_radius: int | None = None,
    ):
        self.x = x
        self.y = y
        rad = math.radians(angle_deg)
        self.vx = math.cos(rad) * speed
        self.vy = math.sin(rad) * speed
        self.owner_id = owner_id
        self.base_damage = damage
        self.dash_reflection_protected = False
        self.flat_damage_bonus = flat_damage_bonus
        self.damage_reduction_mult = damage_reduction_mult
        self.collision_damage = 0
        self.wall_bounce_damage = wall_bounce_damage
        self.ricochet_damage_bonus = 0
        self.damage_mult = damage_mult
        self.penetrations_remaining = 3 if penetrates_walls else 0
        self.penetrating_walls: dict[tuple[int, int], pygame.Rect] = {}
        self.penetration_axis = (0.0, 0.0)
        self.base_radius = radius
        self.core_radius = radius if core_radius is None else core_radius
        self.explosive = explosive
        self.wall_impact_origin: tuple[float, float] | None = None
        self.growing = growing
        self.distance_traveled = 0.0
        self.max_range = max_range
        self.growth_level = 0
        self.bounce_left = bounce_left
        self.lifesteal_ratio = lifesteal_ratio
        self.poisons_on_hit = poisons_on_hit
        self.slows_on_hit = slows_on_hit
        self.accent_color = accent_color
        self.active = True
        self.age = 0.0
        self.destroyed_by_wall = False

    @property
    def full_damage(self) -> int:
        fixed_bonus = self.flat_damage_bonus + self.ricochet_damage_bonus
        growth_multiplier = 1 + 0.03 * self.growth_level
        reduction = self.damage_reduction_mult * (GROWING_DAMAGE_MULT if self.growing else 1.0)
        return _projectile_damage(self.base_damage, reduction, fixed_bonus, self.damage_mult * growth_multiplier)

    @property
    def damage(self) -> int:
        return max(0, self.full_damage - self.collision_damage)

    def lose_collision_health(self, amount: int):
        self.collision_damage += amount
        if self.damage == 0:
            self.active = False

    @property
    def radius(self) -> int:
        return self._scaled_radius(self.base_radius)

    def _scaled_radius(self, radius: int) -> int:
        damage_ratio = max(1.0, self.full_damage / BASE_BULLET_DAMAGE)
        return max(MIN_BULLET_RADIUS, round(radius * damage_ratio ** 0.75))

    def _try_penetrate(self, wall: pygame.Rect, can_penetrate, axis: tuple[float, float]) -> bool:
        key = wall.topleft
        if key in self.penetrating_walls:
            return True
        if self.penetrations_remaining <= 0 or can_penetrate is None:
            return False
        # A diagonal shot can cross a tile seam while it is inside the same wall.
        if self.penetrating_walls and any(wall.inflate(2, 2).colliderect(other)
                                          for other in self.penetrating_walls.values()):
            axis = self.penetration_axis
        if not can_penetrate(wall, *axis):
            return False
        self.penetration_axis = axis
        self.penetrations_remaining -= 1
        self.penetrating_walls[key] = wall
        return True

    def update(
        self,
        dt: float,
        walls: list[pygame.Rect],
        break_wall: Callable[[pygame.Rect], bool] | None = None,
        can_penetrate: Callable[[pygame.Rect, float, float], bool] | None = None,
    ):
        if not self.active:
            return

        inside_wall = any(wall in walls for wall in self.penetrating_walls.values())
        movement_dt = dt * 0.5 if inside_wall else dt
        if self.growing or self.max_range is not None:
            speed = math.hypot(self.vx, self.vy)
            if self.max_range is not None:
                remaining = self.max_range - self.distance_traveled
                if remaining <= 1e-9:
                    self.active = False
                    return
                if speed > 0:
                    movement_dt = min(movement_dt, remaining / speed)
            self.distance_traveled += speed * movement_dt
            if self.growing:
                self.growth_level = int(self.distance_traveled / 12)
        self.age += dt

        previous_x = self.x
        self.x += self.vx * movement_dt
        rect_x = pygame.Rect(self.x - self.radius, self.y - self.radius,
                             self.radius * 2, self.radius * 2)
        for wall in walls:
            if rect_x.colliderect(wall):
                if self._try_penetrate(wall, can_penetrate, (self.vx, 0.0) if self.vx else (0.0, self.vy)):
                    continue
                broken = break_wall is not None and break_wall(wall)
                if broken or self.bounce_left <= 0:
                    self.active = False
                    self.destroyed_by_wall = True
                    self.wall_impact_origin = (previous_x, self.y)
                    return
                self.ricochet_damage_bonus += self.wall_bounce_damage
                if self.vx > 0:
                    self.x = wall.left - self.radius
                elif self.vx < 0:
                    self.x = wall.right + self.radius
                self.vx *= -1
                self.bounce_left -= 1
                break

        previous_y = self.y
        self.y += self.vy * movement_dt
        rect_y = pygame.Rect(self.x - self.radius, self.y - self.radius,
                             self.radius * 2, self.radius * 2)
        for wall in walls:
            if rect_y.colliderect(wall):
                if self._try_penetrate(wall, can_penetrate, (0.0, self.vy) if self.vy else (self.vx, 0.0)):
                    continue
                broken = break_wall is not None and break_wall(wall)
                if broken or self.bounce_left <= 0:
                    self.active = False
                    self.destroyed_by_wall = True
                    self.wall_impact_origin = (self.x, previous_y)
                    return
                self.ricochet_damage_bonus += self.wall_bounce_damage
                if self.vy > 0:
                    self.y = wall.top - self.radius
                elif self.vy < 0:
                    self.y = wall.bottom + self.radius
                self.vy *= -1
                self.bounce_left -= 1
                break

        if self.penetrating_walls:
            current_rect = pygame.Rect(self.x - self.radius, self.y - self.radius,
                                       self.radius * 2, self.radius * 2)
            self.penetrating_walls = {
                key: wall for key, wall in self.penetrating_walls.items()
                if current_rect.colliderect(wall) and wall in walls
            }

    def draw(self, screen: pygame.Surface):
        if not self.active:
            return
        color = self.accent_color or DEFAULT_PROJECTILE_COLOR
        center = (int(self.x), int(self.y))
        pygame.draw.circle(screen, color, center, self._scaled_radius(self.core_radius))
        if self.core_radius < self.base_radius:
            pygame.draw.circle(screen, color, center, self.radius, width=1)


@dataclass
class PoisonStack:
    damage: int
    ticks_left: int = 5
    tick_timer: float = 1.0


class Tank:
    def __init__(self, player_id: int, start_pos: tuple[float, float],
                 start_angle: float, color: tuple[int, int, int]):
        self.player_id = player_id
        self.start_pos = start_pos
        self.start_angle = start_angle
        self.color = color

        self.score = 0
        self.applied_augments: list[AugmentEffect] = []

        self.base_speed = 210.0
        self.base_rot_speed = 180.0
        self.base_bullet_speed = 520.0
        self.base_cooldown = 0.5
        self.base_max_hp = BASE_TANK_HP
        self.base_bullet_damage = BASE_BULLET_DAMAGE
        self.base_bullet_radius = 5

        self.speed_mult = 1.0
        self.rot_speed_mult = 1.0
        self.bullet_speed_mult = 1.0
        self.reload_time_delta = 0.0
        self.reload_time_mult = 1.0
        self.bounce_count = 0
        self.wall_bounce_damage = 0
        self.has_afterimage = False
        self.opening_shot_mult = 1.0
        self.has_siege_mode = False
        self.guard_window_bonus = 0.0
        self.damage_bonus = 0
        self.max_hp_bonus = 0
        self.regen_per_tick = 0
        self.max_hp_mult = 1.0
        self.has_revive = False
        self.bullet_radius_bonus = 0
        self.multishot_count = 1
        self.multishot_intervals = 0
        self.extra_spread_shots = 0
        self.extra_burst_shots = 0
        self.projectile_range: float | None = None
        self.multishot_spread_deg = 12.0
        self.lifesteal_ratio = 0.0
        self.shield_recharge = 0.0
        self.damage_reduction_mult = 1.0
        self.damage_increase_mult = 1.0
        self.recoil_distance = 0.0
        self.penetrates_walls = False
        self.has_laser = False
        self.explosive_rounds = False
        self.growing_rounds = False
        self.slowing_hits = False
        self.poison_hits = False
        self.fire_lock_timer = 0.0
        self.require_fire_release = False
        self.projectile_color = DEFAULT_PROJECTILE_COLOR
        self.laser_color = DEFAULT_PROJECTILE_COLOR

        self.max_hp = self.base_max_hp
        self.hp = self.max_hp
        self.radius = 18
        self.track_phase = 0.0
        self.reset_round()

    def lock_fire_after_augment(self, lock_seconds: float = 0.25):
        """증강 선택 직후 공격 키 연타/홀드로 즉시 발사되는 것을 방지"""
        self.fire_lock_timer = max(self.fire_lock_timer, lock_seconds)
        self.require_fire_release = True

    def reset_round(self):
        """라운드 시작 시 위치/각도/체력/쿨타임 초기화 (승점 및 누적 증강 유지)"""
        self.x, self.y = self.start_pos
        self.angle = self.start_angle
        self.siege_position = (self.x, self.y)
        self.siege_stationary_time = 0.0
        self.turn_direction = 0
        self.turn_hold_time = 0.0
        self.turn_start_angle = self.angle
        self.cooldown_timer = 0.0
        self.burst_shots_left = 0
        self.burst_timer = 0.0
        self.fire_lock_timer = 0.0
        self.require_fire_release = False
        self.hp = self.max_hp
        self.revive_ready = self.has_revive
        self.revive_flash = 0.0
        self.revive_center = (self.x, self.y)
        self.shield_recharge_timer = 0.0
        self.slow_timer = 0.0
        self.guard_slow_timer = 0.0
        self.regen_elapsed = 0.0
        self.heal_flash = 0.0
        self.poison_stacks: list[PoisonStack] = []
        self.guard_time = 0.0
        self.guard_radius_bonus = 0.0
        self.guard_cooldown = 0.0
        self.guard_cooldown_duration = GUARD_COOLDOWN
        self.zone_slowed = False
        self.afterimage_time = 0.0
        self.time_since_shot = 0.0
        self.afterimage_trail: list[tuple[float, float, float, float]] = []
        self.track_phase = 0.0
        self.alive = True

    @property
    def guard_reuse_time(self) -> float:
        multiplier = math.prod(1 + augment.guard_cooldown_pct for augment in self.applied_augments)
        extra_time = sum(augment.guard_cooldown_delta for augment in self.applied_augments)
        return max(0.05, (GUARD_COOLDOWN + extra_time) * multiplier)

    def activate_guard(self) -> bool:
        if not self.alive or self.guard_cooldown > 0:
            return False
        self.guard_time = 0.2 + self.guard_window_bonus
        self.guard_radius_bonus = 0.0
        self.guard_cooldown_duration = self.guard_reuse_time
        self.guard_cooldown = self.guard_cooldown_duration
        return True

    def try_guard(self) -> bool:
        if self.guard_time <= 0:
            return False
        self.guard_time = 0.0
        if self.has_afterimage:
            self.afterimage_time = 1.0
        return True

    def update_guard(self, dt: float):
        self.guard_time = max(0.0, self.guard_time - dt)
        self.guard_cooldown = max(0.0, self.guard_cooldown - dt)

    def can_combine_augment(self, augment: AugmentEffect) -> bool:
        bullet_only = augment.growing_rounds or augment.explosive_rounds or augment.penetrates_walls or augment.wall_bounce_damage
        has_bullet_only = self.growing_rounds or self.explosive_rounds or self.penetrates_walls or self.wall_bounce_damage
        return not ((self.has_laser and bullet_only) or (has_bullet_only and augment.has_laser))

    def apply_augment(self, augment: AugmentEffect):
        if not self.can_combine_augment(augment):
            return
        self.explosive_rounds |= augment.explosive_rounds
        self.growing_rounds |= augment.growing_rounds
        self.slowing_hits |= augment.slowing_hits
        self.poison_hits |= augment.poison_hits
        """증강 선택 시 호출되는 훅(Hook)"""
        self.applied_augments.append(augment)
        self.speed_mult *= augment.speed_mult
        self.rot_speed_mult *= augment.rot_speed_mult
        self.bullet_speed_mult *= augment.bullet_speed_mult
        self.reload_time_delta += augment.reload_time_delta
        self.reload_time_mult *= 1 + augment.reload_time_pct
        self.extra_burst_shots += augment.extra_burst_shots
        self.extra_spread_shots += augment.extra_spread_shots
        self.recoil_distance = max(self.recoil_distance, augment.recoil_distance)
        self.penetrates_walls |= augment.penetrates_walls
        self.bounce_count += augment.bounce_bonus
        self.wall_bounce_damage = max(self.wall_bounce_damage, augment.wall_bounce_damage)
        self.has_afterimage |= augment.afterimage
        self.opening_shot_mult *= 1 + augment.opening_shot_bonus
        self.has_siege_mode |= augment.siege_mode
        self.guard_window_bonus += augment.guard_window_bonus
        for multiplier in (augment.bullet_damage_mult, augment.attack_damage_mult):
            if multiplier < 1.0:
                self.damage_reduction_mult *= multiplier
            else:
                self.damage_increase_mult *= multiplier
        self.damage_bonus += augment.damage_bonus
        previous_max_hp = self.max_hp
        self.max_hp_bonus += augment.max_hp_bonus
        self.regen_per_tick += augment.regen_per_tick
        self.max_hp_mult *= augment.max_hp_mult
        self.has_revive |= augment.revives
        self.bullet_radius_bonus += augment.bullet_radius_bonus
        self.shield_recharge = max(self.shield_recharge, augment.shield_recharge)
        if augment.has_laser:
            self.has_laser = True
        if augment.colors_projectiles:
            primary = max(reversed(self.applied_augments), key=lambda item: item.projectile_color_priority)
            self.projectile_color = primary.accent_color
        if augment.colors_laser:
            beam_augments = (item for item in reversed(self.applied_augments) if item.colors_laser)
            primary = max(beam_augments, key=lambda item: item.projectile_color_priority)
            self.laser_color = primary.accent_color

        if augment.projectile_range is not None:
            self.projectile_range = (
                augment.projectile_range if self.projectile_range is None
                else min(self.projectile_range, augment.projectile_range)
            )

        if augment.multishot_count > 1:
            extra_shots = augment.multishot_count - 1
            self.multishot_count += extra_shots
            self.multishot_intervals = max(self.multishot_intervals, extra_shots)
        if augment.multishot_count > 1 or augment.extra_spread_shots:
            self.multishot_spread_deg = min(self.multishot_spread_deg, augment.multishot_spread_deg)

        if augment.lifesteal_ratio > 0:
            self.lifesteal_ratio = min(0.85, self.lifesteal_ratio + augment.lifesteal_ratio)

        scaled_hp = (self.base_max_hp + self.max_hp_bonus) * self.max_hp_mult
        self.max_hp = max(1, int(round(scaled_hp, 9)))
        hp_gain = max(0, self.max_hp - previous_max_hp)
        self.hp = min(self.max_hp, self.hp + hp_gain)

    def _update_regen(self, dt: float):
        if self.regen_per_tick == 0:
            return
        self.regen_elapsed += dt
        ticks = int((self.regen_elapsed + 1e-9) / REGEN_INTERVAL)
        if ticks:
            self.regen_elapsed = max(0.0, self.regen_elapsed - ticks * REGEN_INTERVAL)
            self.heal(ticks * self.regen_per_tick)

    def heal(self, amount: float):
        if not self.alive or amount <= 0:
            return
        previous_hp = self.hp
        self.hp = min(self.max_hp, self.hp + int(round(amount)))
        if self.hp > previous_hp:
            self.heal_flash = 0.28

    @property
    def shield_ready(self) -> bool:
        return self.shield_recharge > 0 and self.shield_recharge_timer <= 0

    def apply_poison(self, damage: int = BASE_POISON_DAMAGE):
        self.poison_stacks.append(PoisonStack(damage))

    def update_poison(self, dt: float) -> int:
        if not self.alive or not self.poison_stacks:
            return 0
        damage_ticks = 0
        for stack in self.poison_stacks:
            stack.tick_timer -= dt
            while stack.ticks_left and stack.tick_timer <= 1e-9:
                was_ready = self.revive_ready
                if self.take_damage(stack.damage, blockable=False) > 0:
                    damage_ticks += 1
                if not self.alive or (was_ready and not self.revive_ready):
                    return damage_ticks
                stack.ticks_left -= 1
                stack.tick_timer += 1.0
        self.poison_stacks = [stack for stack in self.poison_stacks if stack.ticks_left]
        return damage_ticks

    def take_damage(self, amount: int, *, blockable: bool = True) -> int:
        if not self.alive or amount <= 0:
            return 0
        if blockable and self.shield_ready:
            self.shield_recharge_timer = self.shield_recharge
            return 0
        health_lost = min(self.hp, amount)
        self.hp -= health_lost
        if self.hp <= 0:
            if self.revive_ready:
                self.revive_ready = False
                self.hp = self.max_hp
                self.poison_stacks.clear()
                self.slow_timer = 0.0
                self.guard_slow_timer = 0.0
                self.zone_slowed = False
                self.revive_center = (self.x, self.y)
                self.revive_flash = 0.5
            else:
                self.alive = False
        return health_lost

    def _move_with_collision(self, dx: float, dy: float, walls: list[pygame.Rect]):
        steps = max(1, math.ceil(math.hypot(dx, dy) / 8))
        for _ in range(steps):
            self._move_collision_step(dx / steps, dy / steps, walls)

    def _move_collision_step(self, dx: float, dy: float, walls: list[pygame.Rect]):
        self.x += dx
        rect_x = pygame.Rect(self.x - self.radius, self.y - self.radius,
                             self.radius * 2, self.radius * 2)
        for wall in walls:
            if rect_x.colliderect(wall):
                if dx > 0:
                    self.x = wall.left - self.radius
                elif dx < 0:
                    self.x = wall.right + self.radius

        self.y += dy
        rect_y = pygame.Rect(self.x - self.radius, self.y - self.radius,
                             self.radius * 2, self.radius * 2)
        for wall in walls:
            if rect_y.colliderect(wall):
                if dy > 0:
                    self.y = wall.top - self.radius
                elif dy < 0:
                    self.y = wall.bottom + self.radius

    def displace(self, dx: float, dy: float, walls: list[pygame.Rect], other: "Tank"):
        steps = max(1, math.ceil(math.hypot(dx, dy) / 8))
        for _ in range(steps):
            previous_x, previous_y = self.x, self.y
            self._move_collision_step(dx / steps, dy / steps, walls)
            separation = math.hypot(self.x - other.x, self.y - other.y)
            # An exact edge contact may round slightly below the sum of both radii.
            if other.alive and separation + 1e-7 < self.radius + other.radius:
                self.x, self.y = previous_x, previous_y
                break

    def clamp_to_walls(self, walls: list[pygame.Rect]):
        rect = pygame.Rect(self.x - self.radius, self.y - self.radius,
                           self.radius * 2, self.radius * 2)
        for wall in walls:
            if rect.colliderect(wall):
                overlap_left = rect.right - wall.left
                overlap_right = wall.right - rect.left
                overlap_top = rect.bottom - wall.top
                overlap_bottom = wall.bottom - rect.top
                min_overlap = min(overlap_left, overlap_right, overlap_top, overlap_bottom)

                if min_overlap == overlap_left:
                    self.x -= overlap_left
                elif min_overlap == overlap_right:
                    self.x += overlap_right
                elif min_overlap == overlap_top:
                    self.y -= overlap_top
                else:
                    self.y += overlap_bottom
                rect = pygame.Rect(self.x - self.radius, self.y - self.radius,
                                   self.radius * 2, self.radius * 2)

    def _compute_shot_angles(self, spread_scale: float = 1.0) -> list[float]:
        count = self.multishot_count + self.extra_spread_shots
        if count == 1:
            return [self.angle]
        intervals = self.multishot_intervals or count - 1
        spread = self.multishot_spread_deg * intervals * spread_scale
        step = spread / (count - 1)
        return [self.angle - spread / 2 + i * step for i in range(count)]

    @property
    def projectile_damage(self) -> int:
        reduction = self.damage_reduction_mult * (GROWING_DAMAGE_MULT if self.growing_rounds else 1.0)
        return _projectile_damage(self.base_bullet_damage, reduction, self.damage_bonus, self.damage_increase_mult)

    @property
    def opening_shot_ready(self) -> bool:
        return self.opening_shot_mult > 1.0 and self.time_since_shot >= 2.0 - 1e-9

    @property
    def siege_active(self) -> bool:
        return (
            self.has_siege_mode
            and self.siege_stationary_time >= 3.0 - 1e-9
            and self.siege_position == (self.x, self.y)
        )

    @property
    def fire_interval(self) -> float:
        interval = (self.base_cooldown + self.reload_time_delta) * self.reload_time_mult
        if self.siege_active:
            interval *= 0.90
        return max(0.05, interval)

    def _spawn_projectiles(
        self,
        walls: list[pygame.Rect],
        bullets: list[Bullet],
        lasers: list[LaserBeam],
    ):
        rad = math.radians(self.angle)
        muzzle_dist = self.radius + 14
        bx = self.x + math.cos(rad) * muzzle_dist
        by = self.y + math.sin(rad) * muzzle_dist

        damage_multiplier = self.damage_increase_mult
        speed_multiplier = self.bullet_speed_mult
        if self.siege_active:
            damage_multiplier *= 1.25
            speed_multiplier *= 1.50
        if self.opening_shot_ready:
            damage_multiplier *= self.opening_shot_mult
        self.time_since_shot = 0.0
        range_scale = 1.0
        max_range = self.projectile_range
        if max_range is not None and not self.has_laser:
            range_scale = max(1.0, speed_multiplier)
            max_range *= range_scale
        angles = self._compute_shot_angles(1.0 / range_scale)
        bullet_radius = max(3, self.base_bullet_radius + self.bullet_radius_bonus)

        if self.has_laser:
            damage = _projectile_damage(
                self.base_bullet_damage, self.damage_reduction_mult, self.damage_bonus, damage_multiplier,
            )
            baseline_damage = round(self.base_bullet_damage * PLASMA_DAMAGE_MULT)
            size_ratio = bullet_radius / self.base_bullet_radius
            damage_ratio = max(1, damage) / max(1, baseline_damage)
            width_scale = math.sqrt(size_ratio * damage_ratio)
            for ang in angles:
                lasers.append(
                    LaserBeam(
                        bx,
                        by,
                        ang,
                        self.player_id,
                        damage=damage,
                        bounce_count=self.bounce_count + 1,
                        width_scale=width_scale,
                        max_length=self.projectile_range or DEFAULT_LASER_RANGE,
                        walls=walls,
                        lifesteal_ratio=self.lifesteal_ratio,
                        color=self.laser_color,
                        poisons_on_hit=self.poison_hits,
                        slows_on_hit=self.slowing_hits,
                    )
                )
            return

        bullet_speed = self.base_bullet_speed * speed_multiplier

        for ang in angles:
            bullets.append(
                Bullet(
                    bx,
                    by,
                    ang,
                    self.player_id,
                    damage=self.base_bullet_damage,
                    flat_damage_bonus=self.damage_bonus,
                    damage_reduction_mult=self.damage_reduction_mult,
                    speed=bullet_speed,
                    bounce_left=self.bounce_count,
                    wall_bounce_damage=self.wall_bounce_damage,
                    radius=bullet_radius,
                    core_radius=self.base_bullet_radius,
                    growing=self.growing_rounds,
                    max_range=max_range,
                    explosive=self.explosive_rounds,
                    penetrates_walls=self.penetrates_walls,
                    damage_mult=damage_multiplier,
                    lifesteal_ratio=self.lifesteal_ratio,
                    accent_color=self.projectile_color,
                    poisons_on_hit=self.poison_hits,
                    slows_on_hit=self.slowing_hits,
                )
            )

    def update(
        self,
        dt: float,
        keys,
        controls: dict,
        walls: list[pygame.Rect],
        bullets: list[Bullet],
        lasers: list[LaserBeam],
    ) -> tuple[bool, bool]:
        if not self.alive:
            return False, False

        if self.cooldown_timer > 0:
            self.cooldown_timer -= dt
        self.shield_recharge_timer = max(0.0, self.shield_recharge_timer - dt)
        if self.fire_lock_timer > 0:
            self.fire_lock_timer = max(0.0, self.fire_lock_timer - dt)

        fire_pressed = bool(keys[controls["fire"]])
        if self.require_fire_release:
            if not fire_pressed:
                self.require_fire_release = False

        turn_direction = int(keys[controls["right"]]) - int(keys[controls["left"]])
        if turn_direction != self.turn_direction:
            if not turn_direction and 0 < self.turn_hold_time <= 0.12:
                horizontal = round(self.angle / 180) * 180
                offset = abs(self.angle - horizontal)
                if offset <= 0.65 and offset < abs(self.turn_start_angle - horizontal):
                    self.angle = horizontal
            self.turn_hold_time = 0.0
            self.turn_direction = turn_direction
            self.turn_start_angle = self.angle
        if turn_direction:
            ramp_duration = 0.35
            progress = self.turn_hold_time / ramp_duration
            speed_factor = 0.07 + (1.35 - 0.07) * progress ** 2
            rot_speed = self.base_rot_speed * self.rot_speed_mult * speed_factor
            self.angle += turn_direction * rot_speed * dt
            self.track_phase += dt * 8.0
            self.turn_hold_time = min(ramp_duration, self.turn_hold_time + dt)

        move_dir = 0
        if keys[controls["up"]]:
            move_dir += 1
        if keys[controls["down"]]:
            move_dir -= 1

        if self.afterimage_trail:
            self.afterimage_trail = [
                (x, y, angle, age + dt) for x, y, angle, age in self.afterimage_trail if age + dt < 0.28
            ]
        if move_dir != 0:
            rad = math.radians(self.angle)
            current_speed = self.base_speed * self.speed_mult * (1 + self.afterimage_time)
            start_x, start_y = self.x, self.y
            if self.slow_timer > 0:
                slow_factor = 0.4
            elif self.zone_slowed:
                slow_factor = 0.7
            else:
                slow_factor = 1.0
            guard_slow_time = min(dt, self.guard_slow_timer)
            movement_time = 0.3 * guard_slow_time + slow_factor * (dt - guard_slow_time)
            dx = math.cos(rad) * current_speed * move_dir * movement_time
            dy = math.sin(rad) * current_speed * move_dir * movement_time
            self._move_with_collision(dx, dy, walls)
            self.track_phase += move_dir * dt * 14.0
            if self.afterimage_time > 0 and (self.x, self.y) != (start_x, start_y):
                trail = self.afterimage_trail
                if not trail or math.hypot(start_x - trail[-1][0], start_y - trail[-1][1]) >= 13:
                    trail.append((start_x, start_y, self.angle, 0.0))
        self.afterimage_time = max(0.0, self.afterimage_time - dt)

        self.slow_timer = max(0.0, self.slow_timer - dt)
        self.guard_slow_timer = max(0.0, self.guard_slow_timer - dt)
        self.heal_flash = max(0.0, self.heal_flash - dt)
        self._update_regen(dt)
        self.revive_flash = max(0.0, self.revive_flash - dt)

        was_siege_active = self.siege_stationary_time >= 3.0 - 1e-9
        if self.has_siege_mode:
            position = (self.x, self.y)
            if position == self.siege_position:
                self.siege_stationary_time = min(3.0, self.siege_stationary_time + dt)
            else:
                self.siege_position = position
                self.siege_stationary_time = 0.0

        siege_activated = self.siege_active and not was_siege_active
        was_opening_ready = self.opening_shot_ready
        self.time_since_shot = min(2.0, self.time_since_shot + dt)
        opening_shot_charged = self.opening_shot_ready and not was_opening_ready
        if self.burst_shots_left:
            self.burst_timer -= dt
            while self.burst_shots_left and self.burst_timer <= 1e-9:
                self.burst_shots_left -= 1
                if not self.burst_shots_left:
                    self.cooldown_timer = self.fire_interval
                self._fire(walls, bullets, lasers)
                self.burst_timer += BURST_INTERVAL

        can_fire = (
            fire_pressed
            and not self.require_fire_release
            and self.fire_lock_timer <= 0
            and self.cooldown_timer <= 0
            and not self.burst_shots_left
        )
        if can_fire:
            self.burst_shots_left = self.extra_burst_shots
            if self.burst_shots_left:
                self.burst_timer = BURST_INTERVAL
            else:
                self.cooldown_timer = self.fire_interval
            self._fire(walls, bullets, lasers)

        return siege_activated, opening_shot_charged

    def _fire(self, walls, bullets, lasers):
        self._spawn_projectiles(walls, bullets, lasers)
        if self.recoil_distance > 0:
            angle = math.radians(self.angle)
            self._move_with_collision(
                -math.cos(angle) * self.recoil_distance,
                -math.sin(angle) * self.recoil_distance,
                walls,
            )

    @property
    def body_scale(self) -> float:
        return max(0.65, min(1.5, math.sqrt(self.max_hp / self.base_max_hp)))

    @property
    def hit_radius(self) -> float:
        return self.radius * self.body_scale

    @property
    def guard_radius(self) -> float:
        return self.hit_radius + (self.guard_radius_bonus if self.guard_time > 0 else 0.0)

    def draw_body(self, screen: pygame.Surface, opacity: int = 255, *, pose=None):
        """아케이드 스타일 궤도·차체·포탑·포신 렌더링"""
        sprite_size = 76
        surf = pygame.Surface((sprite_size, sprite_size), pygame.SRCALPHA)
        cx, cy = sprite_size // 2, sprite_size // 2

        primary = self.color
        dark = _tint_color(primary, 0.52)
        light = _tint_color(primary, 1.28)
        outline = (114, 174, 188) if self.guard_cooldown == 0 else (22, 26, 36)
        track_base = (48, 54, 68)
        track_seg = (88, 96, 114)

        track_w = 34
        track_h = 7
        for side_y in (-14, 14):
            t_rect = pygame.Rect(cx - track_w // 2, cy + side_y - track_h // 2, track_w, track_h)
            pygame.draw.rect(surf, track_base, t_rect, border_radius=3)
            pygame.draw.rect(surf, outline, t_rect, width=2, border_radius=3)

            step = 7
            offset = int(self.track_phase * 4) % step
            for sx in range(t_rect.left + 3 - step + offset, t_rect.right - 2, step):
                if t_rect.left + 2 <= sx <= t_rect.right - 3:
                    pygame.draw.line(surf, track_seg, (sx, t_rect.top + 2), (sx, t_rect.bottom - 2), 2)

        barrel_len = 22
        barrel_w = 7
        barrel_rect = pygame.Rect(cx + 4, cy - barrel_w // 2, barrel_len, barrel_w)
        pygame.draw.rect(surf, light, barrel_rect, border_radius=2)
        pygame.draw.rect(surf, outline, barrel_rect, width=2, border_radius=2)

        muzzle_rect = pygame.Rect(cx + 4 + barrel_len - 5, cy - 5, 6, 10)
        if self.alive and pose is None and self.opening_shot_ready:
            glow = barrel_rect.union(muzzle_rect)
            pygame.draw.rect(surf, (255, 160, 41, 64), glow.inflate(12, 12), border_radius=8)
            pygame.draw.rect(surf, (255, 192, 63, 128), glow.inflate(6, 6), border_radius=5)
            pygame.draw.rect(surf, (255, 199, 76), barrel_rect, border_radius=2)
            pygame.draw.rect(surf, (255, 241, 161), muzzle_rect, border_radius=2)
        else:
            pygame.draw.rect(surf, dark, muzzle_rect, border_radius=2)
            pygame.draw.rect(surf, outline, muzzle_rect, width=2, border_radius=2)

        hull_rect = pygame.Rect(cx - 15, cy - 12, 30, 24)
        pygame.draw.rect(surf, dark, hull_rect, border_radius=6)
        inner_hull = pygame.Rect(cx - 13, cy - 10, 26, 20)
        pygame.draw.rect(surf, primary, inner_hull, border_radius=5)
        pygame.draw.rect(surf, outline, hull_rect, width=2, border_radius=6)

        pygame.draw.circle(surf, dark, (cx, cy), 10)
        pygame.draw.circle(surf, light, (cx - 1, cy - 1), 8)
        pygame.draw.circle(surf, primary, (cx, cy), 7)
        pygame.draw.circle(surf, outline, (cx, cy), 10, width=2)

        core_color = (255, 235, 130) if self.player_id == 1 else (160, 235, 255)
        pygame.draw.circle(surf, core_color, (cx, cy), 3)

        scaled_size = round(sprite_size * self.body_scale)
        if scaled_size != sprite_size:
            surf = pygame.transform.smoothscale(surf, (scaled_size, scaled_size))
        x, y, angle = pose if pose is not None else (self.x, self.y, self.angle)
        rotated = pygame.transform.rotate(surf, -angle)
        if opacity < 255:
            rotated.set_alpha(opacity)
        rect = rotated.get_rect(center=(int(x), int(y)))
        screen.blit(rotated, rect.topleft)

    @property
    def revive_wave_radius(self) -> int:
        body_radius = round(self.hit_radius)
        return round(body_radius + 4 + 28 * (1 - self.revive_flash / 0.5))

    def draw(self, screen: pygame.Surface):
        if not self.alive:
            return

        for x, y, angle, age in self.afterimage_trail:
            self.draw_body(screen, round(112 * (1 - age / 0.28)), pose=(x, y, angle))
        self.draw_body(screen)
        body_radius = round(self.hit_radius)

        if self.siege_active:
            center = (round(self.x), round(self.y))
            pygame.draw.circle(screen, (221, 196, 102), center, body_radius + 6, width=2)

        if self.revive_flash > 0:
            center = tuple(map(round, self.revive_center))
            pygame.draw.circle(screen, (255, 218, 123), center, self.revive_wave_radius, width=3)

        if self.guard_time > 0:
            pygame.draw.circle(screen, (255, 215, 115), (round(self.x), round(self.y)), max(body_radius + 12, round(self.guard_radius)), width=4)

        if self.guard_cooldown > 0:
            ring = pygame.Rect(0, 0, 20, 20)
            offset = body_radius + 19
            side = -1 if self.x + offset + ring.width // 2 >= screen.get_width() else 1
            ring.center = (round(self.x + side * offset), round(self.y))
            pygame.draw.circle(screen, (30, 39, 52), ring.center, ring.width // 2)
            pygame.draw.circle(screen, (100, 112, 126), ring.center, ring.width // 2, width=2)
            sweep = math.tau * self.guard_cooldown / self.guard_cooldown_duration
            pygame.draw.arc(screen, (255, 215, 115), ring, math.pi / 2 - sweep, math.pi / 2, 3)

        status_colors = []
        if self.poison_stacks:
            status_colors.append((125, 225, 90))
        if self.slow_timer > 0 or self.guard_slow_timer > 0 or self.zone_slowed:
            status_colors.append((75, 160, 255))
        marker_count = len(status_colors) + int(self.heal_flash > 0)
        marker_x = round(self.x - (marker_count - 1) * 7)
        marker_y = round(self.y) + body_radius + 10
        for index, color in enumerate(status_colors):
            marker = (marker_x + index * 14, marker_y)
            pygame.draw.circle(screen, (21, 32, 48), marker, 6)
            pygame.draw.circle(screen, color, marker, 4)
        if self.heal_flash > 0:
            x = marker_x + len(status_colors) * 14
            red = (255, 80, 85)
            pygame.draw.circle(screen, (21, 32, 48), (x, marker_y), 7)
            pygame.draw.line(screen, red, (x - 4, marker_y), (x + 4, marker_y), 3)
            pygame.draw.line(screen, red, (x, marker_y - 4), (x, marker_y + 4), 3)

        if self.shield_ready:
            pygame.draw.circle(screen, (130, 220, 255), (int(self.x), int(self.y)), body_radius + 7, 2)

        bar_w = 42
        bar_h = 5
        bar_x = int(self.x - bar_w / 2)
        bar_y = int(self.y - body_radius - 15)
        pygame.draw.rect(screen, (50, 55, 65), (bar_x, bar_y, bar_w, bar_h), border_radius=2)
        hp_ratio = max(0.0, min(1.0, self.hp / self.max_hp)) if self.max_hp > 0 else 0.0
        hp_color = (175, 215, 65) if self.poison_stacks else (90, 230, 120)
        pygame.draw.rect(screen, hp_color, (bar_x, bar_y, int(bar_w * hp_ratio), bar_h), border_radius=2)