import sys
import json
import math
import random
from pathlib import Path
from dataclasses import dataclass
from tempfile import NamedTemporaryFile
import pygame
from augments import RARITIES, RoundsAugmentUI, create_augment_pool
from entities import BASE_BULLET_DAMAGE, BASE_POISON_DAMAGE, MIN_BULLET_RADIUS, Bullet, LaserBeam, Tank
from map_data import (
    BREAKABLE_WALL, MAP_COLS, MAP_DATA, MAP_ROWS,
    PLAYER1_SPAWN, PLAYER2_SPAWN, WALL,
)

MAX_WINS = 5  # 9판 5선승제 목표 승점
CONTINUATION_WINS = 2
TILE_SIZE = 40
SCREEN_WIDTH = MAP_COLS * TILE_SIZE
ARENA_HEIGHT = MAP_ROWS * TILE_SIZE
HUD_HEIGHT = 48
SCREEN_HEIGHT = HUD_HEIGHT + ARENA_HEIGHT
FPS = 60
GAME_TITLE = "증강 탱크 배틀"
ROUND_RESULT_DURATION = 1.25
ROUND_RESULT_TIME_SCALE = 0.25
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
MENU_IMAGE = ASSETS_DIR / "menu_background.png"
SETTINGS_PATH = ASSETS_DIR.parent / "settings.json"
WALL_COLORS = {
    WALL: (110, 120, 135),
    BREAKABLE_WALL: (160, 95, 55),
}


@dataclass
class TankFragment:
    origin: pygame.Vector2
    velocity: pygame.Vector2
    color: tuple[int, int, int]
    size: int
    lifetime: float
    elapsed: float = 0.0

    def draw(self, screen: pygame.Surface):
        progress = self.elapsed / self.lifetime
        position = self.origin + self.velocity * (self.elapsed * (1 - progress * 0.38))
        angle = self.velocity.angle_to(pygame.Vector2(1, 0)) + progress * 220
        edge = pygame.Vector2(max(1, self.size * (1 - progress * 0.65)), 0).rotate(angle)
        side = edge.rotate(90) * 0.55
        pygame.draw.polygon(screen, self.color, (position + edge, position + side, position - edge, position - side))


@dataclass
class GuardZone:
    owner: Tank
    x: float
    y: float
    radius: int
    interval: float
    damage: int
    total_ticks: int
    color: tuple[int, int, int]
    slows: bool = False
    emits_waves: bool = False
    elapsed: float = 0.0
    ticks_done: int = 0


@dataclass
class GuardWave:
    owner: Tank
    center: tuple[float, float]
    max_radius: int
    damage: int
    color: tuple[int, int, int]
    radius: float = 0.0
    hit: bool = False


GUARD_RIPPLE_DURATION = 0.42
GUARD_WAVE_SPEED = 255.0


def _ray_wall_distance(center, direction, wall, limit):
    entry, exit_distance = 0.0, limit
    for origin, step, low, high in (
        (center[0], direction[0], wall.left, wall.right),
        (center[1], direction[1], wall.top, wall.bottom),
    ):
        if abs(step) < 1e-9:
            if not low <= origin <= high:
                return limit
            continue
        near, far = (low - origin) / step, (high - origin) / step
        if near > far:
            near, far = far, near
        entry = max(entry, near)
        exit_distance = min(exit_distance, far)
        if entry > exit_distance:
            return limit
    return entry


def draw_occluded_ring(screen, color, center, radius, width, walls):
    cx, cy = center
    margin = (width + 1) // 2
    bounds = pygame.Rect(cx - radius, cy - radius, 2 * radius + 1, 2 * radius + 1)
    blockers = []
    for wall in walls:
        padded = wall.inflate(margin * 2, margin * 2)
        if not bounds.colliderect(padded):
            continue
        blockers.append(wall if padded.collidepoint(center) else padded)
    if not blockers:
        pygame.draw.circle(screen, color, center, radius, width=width)
        return
    if any(wall.collidepoint(center) for wall in blockers):
        return

    count = max(24, min(180, math.ceil(math.tau * radius / 4)))
    angles = {math.tau * index / count for index in range(count)}
    for wall in blockers:
        for x, y in (wall.topleft, wall.topright, wall.bottomleft, wall.bottomright):
            corner_angle = math.atan2(y - cy, x - cx)
            # Sample both sides of a corner so the line follows the edge of its shadow.
            angles.update((corner_angle + offset) % math.tau for offset in (-0.0001, 0, 0.0001))

    contour = []
    for angle in sorted(angles):
        dx, dy = direction = math.cos(angle), math.sin(angle)
        reach = radius
        for wall in blockers:
            reach = _ray_wall_distance(center, direction, wall, reach)
        point = (round(cx + dx * reach), round(cy + dy * reach))
        if not contour or contour[-1] != point:
            contour.append(point)
    if len(contour) > 1:
        pygame.draw.lines(screen, color, True, contour, width)


@dataclass
class GuardRipple:
    center: tuple[int, int]
    color: tuple[int, int, int]
    inward: bool = False
    max_radius: int = 125
    elapsed: float = 0.0

    def draw(self, screen: pygame.Surface, walls: list[pygame.Rect]):
        progress = self.elapsed / GUARD_RIPPLE_DURATION
        for delay in (0.0, 0.18):
            phase = (progress - delay) / (1.0 - delay)
            if 0 <= phase < 1:
                radius = round(20 + (self.max_radius - 20) * (1 - phase if self.inward else phase))
                thickness = max(2, round(6 * (1 - phase)))
                draw_occluded_ring(screen, self.color, self.center, radius, thickness, walls)


@dataclass
class GuardMotion:
    tank: Tank
    other: Tank
    vx: float
    vy: float
    remaining: float
    is_dash: bool = False


class TankGameManager:
    def __init__(self):
        pygame.init()
        self.sounds = self._load_sounds()
        self.last_sound_ms: dict[str, int] = {}
        self.pending_poison_sounds = 0
        self.poison_sound_delay = 0.0
        self.sound_volume = 100
        self.ui_volume = 100
        self.music_volume = 24
        self.screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
        self.arena = self.screen.subsurface((0, HUD_HEIGHT, SCREEN_WIDTH, ARENA_HEIGHT))
        self.match_result_panel = pygame.Rect(0, 0, 500, 235)
        self.match_result_keys: set[int] = set()
        self.match_result_panel.center = self.arena.get_rect(topleft=(0, HUD_HEIGHT)).center
        self.match_restart_button = pygame.Rect(0, 0, 252, 52)
        self.match_restart_button.midtop = (self.match_result_panel.centerx, self.match_result_panel.top + 123)
        pygame.display.set_caption(GAME_TITLE)
        self.clock = pygame.time.Clock()

        bundled_font = ASSETS_DIR / "NotoSansKR.otf"
        korean_font = str(bundled_font) if bundled_font.is_file() else pygame.font.match_font(
            ("Malgun Gothic", "Noto Sans CJK KR", "Nanum Gothic")
        )
        self.title_font = pygame.font.Font(korean_font, 30)
        catalog_close_font = pygame.font.Font(korean_font, 54)
        catalog_close_font.set_bold(True)
        self.catalog_close_labels = {}
        for text in ("닫기", "뒤로"):
            label = catalog_close_font.render(text, True, (247, 250, 255))
            self.catalog_close_labels[text] = pygame.transform.smoothscale_by(label, 0.5)
        self.card_font = pygame.font.Font(korean_font, 20)
        self.hud_font = pygame.font.Font(korean_font, 17)
        self.large_font = pygame.font.Font(korean_font, 38)
        self.start_button = pygame.Rect(0, 0, 240, 68)
        self.start_button.center = self.screen.get_rect().center
        self.settings_button = pygame.Rect(SCREEN_WIDTH - 52, SCREEN_HEIGHT - 52, 46, 46)
        self.settings_gear = [
            (round(23 + math.cos(angle) * radius), round(23 + math.sin(angle) * radius))
            for tooth in range(8)
            for offset, radius in ((-22.5, 11), (-12, 11), (-10, 16), (10, 16), (12, 11))
            for angle in (math.radians(tooth * 45 + offset),)
        ]
        self.catalog_button = pygame.Rect(16, SCREEN_HEIGHT - 58, 140, 42)
        self.catalog_open = False
        self.catalog_detail_index: int | None = None
        self.catalog_detail_panel = pygame.Rect(0, 0, 560, 410)
        self.catalog_detail_panel.center = self.screen.get_rect().center
        self.catalog_stats_open = False
        self.catalog_base_tank = Tank(1, (0, 0), 0, (255, 255, 255))
        self.catalog_detail_previous = pygame.Rect(65, SCREEN_HEIGHT // 2 - 30, 64, 60)
        self.catalog_detail_next = pygame.Rect(SCREEN_WIDTH - 129, SCREEN_HEIGHT // 2 - 30, 64, 60)
        self.catalog_page = 0
        self.catalog_rarity = next(iter(RARITIES))
        self.catalog_panel = pygame.Rect(40, 24, SCREEN_WIDTH - 80, SCREEN_HEIGHT - 48)
        self.catalog_close = pygame.Rect(self.catalog_panel.right - 116, self.catalog_panel.top + 12, 96, 40)
        self.catalog_stats_button = pygame.Rect(
            self.catalog_panel.left + 188, self.catalog_panel.top + 14, 150, 36
        )
        center_x = self.catalog_panel.centerx
        self.catalog_tabs = {
            rarity: pygame.Rect(center_x - 178 + index * 122, self.catalog_panel.top + 14, 112, 36)
            for index, rarity in enumerate(RARITIES)
        }
        footer_y = self.catalog_panel.bottom - 49
        self.catalog_previous = pygame.Rect(center_x - 172, footer_y, 105, 36)
        self.catalog_next = pygame.Rect(center_x + 67, footer_y, 105, 36)
        self.settings_open = False
        self.confirm_main_menu = False
        self.settings_page = "home"
        self.volume_dragging = False
        self.rebinding: tuple[int, str] | None = None
        self.settings_message = ""
        self.settings_panel = pygame.Rect(0, 0, 480, 310)
        self.settings_panel.center = self.screen.get_rect().center
        panel = self.settings_panel
        self.settings_options = (
            ("resume", "계속하기"),
            ("sound", "소리 설정"),
            ("controls", "컨트롤 키 설정"),
            ("menu", "메인 메뉴로 나가기"),
        )
        self.settings_buttons = {
            action: pygame.Rect(panel.left + 80, panel.top + 56 + index * 54, 320, 42)
            for index, (action, _) in enumerate(self.settings_options)
        }
        self.volume_options = (
            ("sound_volume", "전투 효과음"),
            ("ui_volume", "메뉴 효과음"),
            ("music_volume", "배경음악"),
        )
        self.volume_sliders = {
            name: pygame.Rect(panel.left + 56, panel.top + 84 + index * 48, 368, 20)
            for index, (name, _) in enumerate(self.volume_options)
        }
        self.selected_volume = "sound_volume"
        self.sound_preview = pygame.Rect(panel.left + 32, panel.bottom - 54, 140, 38)
        self.binding_buttons = {
            (player, action): pygame.Rect(
                panel.left + 36 + column * 210, panel.top + 82 + (player - 1) * 56, 198, 44
            )
            for player in (1, 2)
            for column, action in enumerate(("fire", "guard"))
        }
        self.settings_back = pygame.Rect(panel.centerx - 56, panel.bottom - 54, 112, 38)
        self.settings_menu = pygame.Rect(panel.centerx - 160, panel.bottom - 54, 154, 38)
        self.settings_resume = pygame.Rect(panel.centerx + 6, panel.bottom - 54, 154, 38)
        self.menu_background = self._load_menu_background()
        menu_title_font = pygame.font.Font(korean_font, 78)
        menu_title_font.set_bold(True)
        self.menu_title = self._build_menu_title(menu_title_font)
        self.menu_title_rect = self.menu_title.get_rect(midtop=(SCREEN_WIDTH // 2, 40))
        self.screen_shade = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        self.screen_shade.fill((8, 12, 20, 150))
        self.round_shade = self.screen_shade.copy()
        self.round_shade.set_alpha(160)
        self.show_menu = True
        self.round_winner: Tank | None = None
        self.round_result_time = 0.0
        self.ready_players: set[int] = set()

        self.augment_pool = create_augment_pool()
        self.augment_ui = RoundsAugmentUI(
            self.augment_pool,
            SCREEN_WIDTH,
            SCREEN_HEIGHT,
            pygame.font.Font(korean_font, 28),
            pygame.font.Font(korean_font, 20),
            self.hud_font,
            catalog_name_font=pygame.font.Font(korean_font, 23),
            catalog_desc_font=pygame.font.Font(korean_font, 17),
            arena_top=HUD_HEIGHT,
            tile_size=TILE_SIZE,
        )

        self.p1_controls = {
            "up": pygame.K_w, "down": pygame.K_s,
            "left": pygame.K_a, "right": pygame.K_d,
            "fire": pygame.K_1, "guard": pygame.K_2,
        }
        self.p2_controls = {
            "up": pygame.K_UP, "down": pygame.K_DOWN,
            "left": pygame.K_LEFT, "right": pygame.K_RIGHT,
            "fire": pygame.K_COMMA, "guard": pygame.K_PERIOD,
        }

        self._load_settings()
        self._start_menu_music()
        self._saved_preferences = self._settings_preferences()

        self.bullets: list[Bullet] = []
        self.lasers: list[LaserBeam] = []
        self.explosions: list[tuple[tuple[int, int], int, float]] = []
        self.guard_zones: list[GuardZone] = []
        self.guard_waves: list[GuardWave] = []
        self.guard_ripples: list[GuardRipple] = []
        self.guard_motions: list[GuardMotion] = []
        self.tank_fragments: list[TankFragment] = []
        self.map_id: str | None = None

    def _settings_preferences(self) -> dict:
        return {
            "volume": self.sound_volume,
            "ui_volume": self.ui_volume,
            "music_volume": self.music_volume,
            "keys": {
                str(player): {action: self._controls_for_player(player)[action] for action in ("fire", "guard")}
                for player in (1, 2)
            },
        }

    def _load_settings(self):
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict):
            return
        volume = saved.get("volume")
        if type(volume) is int and 0 <= volume <= 100:
            self.sound_volume = volume
            self.ui_volume = volume
        for name in ("ui_volume", "music_volume"):
            value = saved.get(name)
            if type(value) is int and 0 <= value <= 100:
                setattr(self, name, value)
        keys = saved.get("keys")
        if not isinstance(keys, dict):
            return
        controls = {player: self._controls_for_player(player).copy() for player in (1, 2)}
        for player, player_controls in controls.items():
            bindings = keys.get(str(player))
            if not isinstance(bindings, dict):
                continue
            for action in ("fire", "guard"):
                key = bindings.get(action)
                if type(key) is int and 0 < key < 2**31 and key != pygame.K_ESCAPE and pygame.key.name(key):
                    player_controls[action] = key
        used = [key for player_controls in controls.values() for key in player_controls.values()]
        if len(used) == len(set(used)):
            self.p1_controls, self.p2_controls = controls[1], controls[2]

    def _save_settings(self):
        preferences = self._settings_preferences()
        if preferences == self._saved_preferences:
            return
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=SETTINGS_PATH.parent,
                                    prefix="tank-settings-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(preferences, handle, indent=2)
                handle.write("\n")
            temporary.replace(SETTINGS_PATH)
            self._saved_preferences = preferences
        except OSError as error:
            print(f"Could not save game settings: {error}", file=sys.stderr)
        finally:
            if temporary is not None and temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass

    def _load_sounds(self) -> dict[str, pygame.mixer.Sound]:
        sounds = {}
        if pygame.mixer.get_init() is None:
            return sounds
        for name, volume in (
            ("tank_shot", 0.46), ("wall_bounce", 0.34), ("plasma_laser", 0.40), ("tank_destroyed", 0.49),
            ("explosive_round", 0.37),
            ("wall_impact_light", 0.46), ("wall_impact_medium", 0.50), ("wall_impact_heavy", 0.55),
            ("guard_activate", 0.32), ("guard_success", 0.48), ("bullet_cancel", 0.36),
            ("tank_hit", 0.35), ("shield_block", 0.47), ("tank_revive", 0.53),
            ("settings_click", 0.29), ("game_start", 0.43), ("catalog_turn", 0.30),
            ("siege_lock", 0.40), ("opening_shot_ready", 0.38),
            ("augment_move", 0.30), ("augment_confirm", 0.42), ("tank_heal", 0.31),
            ("poison_tick", 0.24), ("mire_tick", 0.21),
            ("guard_push", 0.42), ("guard_pull", 0.42), ("guard_mire", 0.39),
            ("guard_pulse", 0.39), ("guard_dash", 0.40), ("afterimage", 0.33),
            ("ice_hit", 0.34), ("poison_hit", 0.35), ("wall_pierce", 0.34),
            ("trick_ricochet", 0.36),
        ):
            path = ASSETS_DIR / f"{name}.wav"
            if path.is_file():
                sound = pygame.mixer.Sound(str(path))
                sound.set_volume(volume)
                sounds[name] = sound
        return sounds

    def _play_sound(self, name: str, gain: float = 1.0):
        sound = self.sounds.get(name)
        ui_sound = name in {
            "settings_click", "game_start", "catalog_turn", "augment_move", "augment_confirm",
        }
        volume = self.ui_volume if ui_sound else self.sound_volume
        if sound is not None and volume > 0:
            now = pygame.time.get_ticks()
            if name in {"tank_hit", "tank_heal", "ice_hit", "poison_hit", "wall_pierce", "trick_ricochet"}:
                if now - self.last_sound_ms.get(name, -100) < 75:
                    return
                self.last_sound_ms[name] = now
            channel = sound.play()
            if channel is not None:
                channel.set_volume(gain * volume / 100)

    def _update_poison_sounds(self, dt: float):
        self.poison_sound_delay = max(0.0, self.poison_sound_delay - dt)
        if self.pending_poison_sounds and self.poison_sound_delay == 0:
            self.pending_poison_sounds -= 1
            self.poison_sound_delay = 0.065
            self._play_sound("poison_tick")

    def _play_wall_impact(self, damage: int):
        if damage >= 75:
            sound = "wall_impact_heavy"
        elif damage >= 35:
            sound = "wall_impact_medium"
        else:
            sound = "wall_impact_light"
        gain = min(1.0, 0.28 + 0.008 * damage)
        self._play_sound(sound, gain)

    def _start_menu_music(self):
        path = ASSETS_DIR / "menu_music.wav"
        if pygame.mixer.get_init() is None or not path.is_file():
            return
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.set_volume(self.music_volume / 100)
        pygame.mixer.music.play(loops=-1)

    def _load_menu_background(self) -> pygame.Surface:
        background = pygame.Surface(self.screen.get_size())
        background.fill((24, 32, 44))
        if MENU_IMAGE.is_file():
            photo = pygame.image.load(str(MENU_IMAGE)).convert()
            scale = max(SCREEN_WIDTH / photo.get_width(), SCREEN_HEIGHT / photo.get_height())
            size = (round(photo.get_width() * scale), round(photo.get_height() * scale))
            photo = pygame.transform.smoothscale(photo, size)
            background.blit(photo, photo.get_rect(center=background.get_rect().center))
        return background

    def _draw_button(self, rect: pygame.Rect, text: str, font: pygame.font.Font):
        hovering = rect.collidepoint(pygame.mouse.get_pos())
        fill = (44, 73, 100) if hovering else (21, 32, 48)
        pygame.draw.rect(self.screen, fill, rect, border_radius=10)
        pygame.draw.rect(self.screen, (185, 209, 231), rect, width=2, border_radius=10)
        label = self.catalog_close_labels.get(text) if rect is self.catalog_close else None
        if label is None:
            label = font.render(text, True, (247, 250, 255))
        self.screen.blit(label, label.get_rect(center=rect.center))

    @staticmethod
    def _build_menu_title(font: pygame.font.Font) -> pygame.Surface:
        letters = font.render(GAME_TITLE, True, (255, 255, 255))
        width, height = letters.get_size()
        fill = pygame.Surface(letters.get_size(), pygame.SRCALPHA)
        for y in range(height):
            shade = round(28 * (1 - y / height))
            pygame.draw.line(fill, (145 + shade, 151 + shade, 91 + shade), (0, y), (width, y))

        # Clip the camouflage to the letter shapes.
        for x in range(-60, width, 145):
            pygame.draw.polygon(fill, (112, 126, 78), [
                (x, 0), (x + 59, 0), (x + 111, height // 2),
                (x + 78, height // 2), (x + 113, height), (x + 59, height),
            ])
            pygame.draw.polygon(fill, (181, 170, 108), [
                (x + 75, 0), (x + 101, 0), (x + 140, height // 2), (x + 115, height // 2),
            ])
        fill.blit(letters, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

        title = pygame.Surface((width + 20, height + 20), pygame.SRCALPHA)
        shadow = font.render(GAME_TITLE, True, (20, 24, 20))
        rim = font.render(GAME_TITLE, True, (209, 202, 150))
        for dx, dy in ((-4, 0), (4, 0), (0, -4), (0, 4), (-3, -3), (3, 3), (-3, 3), (3, -3)):
            title.blit(shadow, (10 + dx, 12 + dy))
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            title.blit(rim, (10 + dx, 8 + dy))
        title.blit(fill, (10, 8))
        return title

    def _draw_menu(self):
        self.screen.blit(self.menu_background, (0, 0))
        self.screen.blit(self.menu_title, self.menu_title_rect)
        self._draw_button(self.start_button, "게임 시작", self.large_font)
        self._draw_button(self.catalog_button, "증강 도감", self.augment_ui.title_font)

    def _draw_catalog(self):
        self.screen.blit(self.screen_shade, (0, 0))
        self.augment_ui.draw_catalog(self.screen, self.catalog_panel, self.catalog_rarity, self.catalog_page)
        for rarity, rect in self.catalog_tabs.items():
            label, _, color = RARITIES[rarity]
            self._draw_button(rect, label, self.augment_ui.catalog_name_font)
            selected = rarity == self.catalog_rarity
            pygame.draw.rect(self.screen, color, rect, width=3 if selected else 1, border_radius=10)

        pages = self.augment_ui.catalog_page_count(self.catalog_rarity)
        if pages > 1:
            page_label = self.card_font.render(f"{self.catalog_page + 1} / {pages}", True, (240, 245, 255))
            self.screen.blit(page_label, page_label.get_rect(
                center=(self.catalog_panel.centerx, self.catalog_previous.centery)
            ))
        if self.catalog_page > 0:
            self._draw_button(self.catalog_previous, "이전", self.card_font)
        if self.catalog_page + 1 < pages:
            self._draw_button(self.catalog_next, "다음", self.card_font)

        if self.catalog_detail_index is not None:
            self.screen.blit(self.screen_shade, (0, 0))
            entries = self.augment_ui.catalog_entries(self.catalog_rarity)
            augment = entries[self.catalog_detail_index]
            self.augment_ui.draw_featured_card(self.screen, augment, self.catalog_detail_panel)
            font = self.augment_ui.catalog_name_font
            self._draw_button(self.catalog_close, "뒤로", font)
            if self.catalog_detail_index > 0:
                self._draw_button(self.catalog_detail_previous, "←", font)
            if self.catalog_detail_index + 1 < len(entries):
                self._draw_button(self.catalog_detail_next, "→", font)
            return
        font = self.augment_ui.catalog_name_font
        self._draw_button(self.catalog_stats_button, "기본 능력치", font)
        self._draw_button(self.catalog_close, "닫기", font)
        if self.catalog_stats_open:
            self.screen.blit(self.screen_shade, (0, 0))
            self.augment_ui.draw_tank_stats_panel(self.screen, self.catalog_base_tank, basic=True)
            self._draw_button(self.catalog_stats_button, "기본 능력치", font)
            self._draw_button(self.catalog_close, "닫기", font)

    @staticmethod
    def _key_label(key: int) -> str:
        key_names = {
            pygame.K_RETURN: "입력",
            pygame.K_KP_ENTER: "숫자판 입력",
            pygame.K_SPACE: "공백",
            pygame.K_LEFT: "←",
            pygame.K_RIGHT: "→",
            pygame.K_UP: "↑",
            pygame.K_DOWN: "↓",
            pygame.K_BACKSPACE: "지우기",
            pygame.K_DELETE: "삭제",
            pygame.K_INSERT: "삽입",
            pygame.K_HOME: "처음",
            pygame.K_END: "끝",
            pygame.K_PAGEUP: "이전 페이지",
            pygame.K_PAGEDOWN: "다음 페이지",
            pygame.K_TAB: "탭",
            pygame.K_LSHIFT: "왼쪽 전환",
            pygame.K_RSHIFT: "오른쪽 전환",
            pygame.K_LCTRL: "왼쪽 제어",
            pygame.K_RCTRL: "오른쪽 제어",
            pygame.K_LALT: "왼쪽 대체",
            pygame.K_RALT: "오른쪽 대체",
        }
        if key in key_names:
            return key_names[key]
        name = pygame.key.name(key)
        if name.startswith("keypad "):
            return f"숫자판 {name.removeprefix('keypad ')}"
        return name.upper() if len(name) <= 3 else name.title()

    def _draw_settings(self):
        button = self.settings_button
        hovered = button.collidepoint(pygame.mouse.get_pos())
        fill = (64, 89, 121) if hovered else (28, 44, 65)
        pygame.draw.rect(self.screen, fill, button, border_radius=10)
        pygame.draw.rect(self.screen, (185, 209, 231), button, width=2, border_radius=10)
        gear = [(button.x + x, button.y + y) for x, y in self.settings_gear]
        pygame.draw.polygon(self.screen, (235, 244, 255), gear)
        pygame.draw.circle(self.screen, fill, button.center, 5)
        if not (self.settings_open or self.confirm_main_menu):
            return
        self.screen.blit(self.screen_shade, (0, 0))
        panel = self.settings_panel
        pygame.draw.rect(self.screen, (21, 32, 48), panel, border_radius=12)
        if self.confirm_main_menu:
            font = self.augment_ui.catalog_name_font
            title = font.render("메인 화면으로 나가겠습니까?", True, (247, 250, 255))
            self.screen.blit(title, title.get_rect(center=(panel.centerx, panel.top + 88)))
            if self.settings_open:
                message = self.augment_ui.card_font.render("현재 경기가 종료됩니다.", True, (255, 208, 150))
                self.screen.blit(message, message.get_rect(center=(panel.centerx, panel.top + 132)))
            self._draw_button(self.settings_menu, "나가기", font)
            self._draw_button(self.settings_resume, "취소", font)
            return
        settings_font = self.augment_ui.catalog_name_font
        if self.settings_page == "home":
            title = settings_font.render("설정", True, (247, 250, 255))
            self.screen.blit(title, title.get_rect(midtop=(panel.centerx, panel.top + 14)))
            for action, label in self.settings_options:
                if action != "menu" or not self.show_menu:
                    self._draw_button(self.settings_buttons[action], label, settings_font)
            return

        title_text = "소리 설정" if self.settings_page == "sound" else "컨트롤 키 설정"
        title = settings_font.render(title_text, True, (247, 250, 255))
        self.screen.blit(title, title.get_rect(midtop=(panel.centerx, panel.top + 23)))
        if self.settings_page == "sound":
            self._draw_sound_settings()
        else:
            for (player, action), button in self.binding_buttons.items():
                key = self._controls_for_player(player)[action]
                value = "키를 누르세요" if self.rebinding == (player, action) else self._key_label(key)
                label = "공격" if action == "fire" else "반사"
                self._draw_button(button, f"{player}번 {label} · {value}", self.card_font)
            message = self.hud_font.render(self.settings_message, True, (255, 208, 150))
            self.screen.blit(message, message.get_rect(center=(panel.centerx, panel.top + 210)))
        self._draw_button(self.settings_back, "뒤로", settings_font)

    def _draw_sound_settings(self):
        font = self.augment_ui.catalog_name_font
        for name, title in self.volume_options:
            slider = self.volume_sliders[name]
            volume = getattr(self, name)
            label_color = (150, 216, 255) if name == self.selected_volume else (247, 250, 255)
            label = font.render(f"{title}  {volume}%", True, label_color)
            self.screen.blit(label, label.get_rect(bottomleft=(slider.left, slider.top)))
            pygame.draw.line(self.screen, (90, 107, 130), slider.midleft, slider.midright, width=6)
            knob_center = (slider.left + round(slider.width * volume / 100), slider.centery)
            if volume > 0:
                pygame.draw.line(self.screen, (115, 200, 255), slider.midleft, knob_center, width=6)
            pygame.draw.circle(self.screen, (225, 243, 255), knob_center, 8)
        if self.selected_volume != "music_volume":
            self._draw_button(self.sound_preview, "미리 듣기", font)

    def _set_selected_volume(self, volume: int):
        volume = max(0, min(100, volume))
        setattr(self, self.selected_volume, volume)
        if self.selected_volume == "music_volume" and pygame.mixer.get_init() is not None:
            pygame.mixer.music.set_volume(volume / 100)

    def _set_volume_from_mouse(self, x: int):
        slider = self.volume_sliders[self.selected_volume]
        self._set_selected_volume(round(100 * (x - slider.left) / slider.width))

    def _show_settings_home(self):
        self.settings_page = "home"
        self.rebinding = None
        self.volume_dragging = False
        self.settings_message = ""

    def _close_settings(self):
        self._save_settings()
        self.settings_open = False
        self.confirm_main_menu = False
        self.rebinding = None
        self.volume_dragging = False
        if not self.show_menu:
            self.p1.lock_fire_after_augment(0)
            self.p2.lock_fire_after_augment(0)

    def _return_to_main_menu(self):
        self.pending_poison_sounds = 0
        if not self.show_menu:
            self.show_menu = True
            self._start_menu_music()
        self._close_settings()
        self.ready_players.clear()
        self.bullets.clear()
        self.lasers.clear()
        self.explosions.clear()
        self.guard_zones.clear()
        self.guard_waves.clear()
        self.guard_ripples.clear()
        self.guard_motions.clear()
        self.tank_fragments.clear()
        self.augment_ui.active = False
        self.augment_ui.target_tank = None

    def _handle_settings_event(self, event):
        clicked = event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
        if self.confirm_main_menu:
            if clicked and self.settings_menu.collidepoint(event.pos):
                self._play_sound("settings_click")
                self._return_to_main_menu()
            elif (clicked and self.settings_resume.collidepoint(event.pos)) or (
                event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
            ):
                if clicked:
                    self._play_sound("settings_click")
                self.confirm_main_menu = False
            return
        if self.settings_page == "home":
            if clicked:
                for action, button in self.settings_buttons.items():
                    if not button.collidepoint(event.pos):
                        continue
                    if action == "menu" and self.show_menu:
                        return
                    self._play_sound("settings_click")
                    if action == "resume":
                        self._close_settings()
                    elif action == "menu":
                        if self.match_winner is None:
                            self.confirm_main_menu = True
                        else:
                            self._return_to_main_menu()
                    else:
                        self.settings_page = action
                    break
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self._close_settings()
            return

        if self.settings_page == "sound":
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                self.volume_dragging = False
            elif event.type == pygame.MOUSEMOTION and self.volume_dragging:
                self.volume_dragging = bool(event.buttons[0])
                if self.volume_dragging:
                    self._set_volume_from_mouse(event.pos[0])
                return
            elif event.type == pygame.KEYDOWN and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                step = 5 if event.key == pygame.K_RIGHT else -5
                self._set_selected_volume(getattr(self, self.selected_volume) + step)
                return
            elif event.type == pygame.KEYDOWN and event.key in (pygame.K_UP, pygame.K_DOWN):
                names = list(self.volume_sliders)
                direction = 1 if event.key == pygame.K_DOWN else -1
                self.selected_volume = names[(names.index(self.selected_volume) + direction) % len(names)]
                return
        if clicked:
            if self.settings_back.collidepoint(event.pos):
                self._play_sound("settings_click")
                self._show_settings_home()
            elif self.settings_page == "sound":
                for name, slider in self.volume_sliders.items():
                    if slider.inflate(22, 12).collidepoint(event.pos):
                        self.selected_volume = name
                        self.volume_dragging = True
                        self._set_volume_from_mouse(event.pos[0])
                        return
                if self.sound_preview.collidepoint(event.pos) and self.selected_volume != "music_volume":
                    preview = "settings_click" if self.selected_volume == "ui_volume" else "tank_shot"
                    self._play_sound(preview)
            else:
                for binding, button in self.binding_buttons.items():
                    if button.collidepoint(event.pos):
                        self._play_sound("settings_click")
                        self.rebinding = binding
                        self.settings_message = ""
                        break
            return
        if event.type != pygame.KEYDOWN:
            return
        if event.key == pygame.K_ESCAPE:
            if self.rebinding is None:
                self._show_settings_home()
            else:
                self.rebinding = None
                self.settings_message = ""
            return
        if self.rebinding is None:
            return
        player, action = self.rebinding
        other = self._controls_for_player(3 - player)
        controls = self._controls_for_player(player)
        occupied = {key for name, key in controls.items() if name != action}
        if event.key in occupied or event.key in other.values() or event.key == pygame.K_UNKNOWN:
            self.settings_message = "사용 중이거나 지정할 수 없는 키입니다."
            return
        if action == "fire" and event.key != controls[action] and len(self.ready_players) < 2:
            self.ready_players.discard(player)
        controls[action] = event.key
        self.rebinding = None
        self.settings_message = ""

    def _draw_ready_overlay(self):
        self.screen.blit(self.screen_shade, (0, 0))
        panel = pygame.Rect(0, 0, 520, 180)
        panel.center = self.screen.get_rect().center
        pygame.draw.rect(self.screen, (21, 32, 48), panel, border_radius=12)
        title = self.large_font.render("경기 준비", True, (247, 250, 255))
        self.screen.blit(title, title.get_rect(center=(panel.centerx, panel.top + 42)))
        for index, player in enumerate((self.p1, self.p2)):
            fire_key =       self._controls_for_player(player.player_id)["fire"]
            status = "준비 완료" if player.player_id in self.ready_players else f"{self._key_label(fire_key)} 키 누르기"
            label = self.title_font.render(f"{player.player_id}번  {status}", True, (247, 250, 255))
            center = (panel.centerx, panel.top + 92 + index * 42)
            self.screen.blit(label, label.get_rect(center=center))

    def _handle_event(self, event):
        if event.type == pygame.QUIT:
            self._save_settings()
            pygame.quit()
            sys.exit()

        if self.catalog_open:
            if self.catalog_stats_open:
                clicked = event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                if (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE) or (
                    clicked and not self.augment_ui.stats_panel.collidepoint(event.pos)
                ):
                    self.catalog_stats_open = False
                    self._play_sound("settings_click")
                    if clicked and self.catalog_close.collidepoint(event.pos):
                        self.catalog_open = False
                return
            if self.catalog_detail_index is not None:
                previous_index = self.catalog_detail_index
                last_index = len(self.augment_ui.catalog_entries(self.catalog_rarity)) - 1
                clicked = event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                key = event.key if event.type == pygame.KEYDOWN else None
                if previous_index > 0 and (
                    key == pygame.K_LEFT or (clicked and self.catalog_detail_previous.collidepoint(event.pos))
                ):
                    self.catalog_detail_index -= 1
                    self._play_sound("catalog_turn")
                elif previous_index < last_index and (
                    key == pygame.K_RIGHT or (clicked and self.catalog_detail_next.collidepoint(event.pos))
                ):
                    self.catalog_detail_index += 1
                    self._play_sound("catalog_turn")
                elif key == pygame.K_ESCAPE or (clicked and not self.catalog_detail_panel.collidepoint(event.pos)):
                    self.catalog_detail_index = None
                    self._play_sound("settings_click")
                return
            if (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE) or (
                event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                and self.catalog_close.collidepoint(event.pos)
            ):
                self.catalog_open = False
                self._play_sound("settings_click")
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if self.catalog_stats_button.collidepoint(event.pos):
                    self.catalog_stats_open = True
                    self._play_sound("settings_click")
                    return
                for rarity, rect in self.catalog_tabs.items():
                    if rect.collidepoint(event.pos):
                        if self.catalog_rarity != rarity:
                            self.catalog_rarity = rarity
                            self.catalog_page = 0
                            self._play_sound("catalog_turn")
                        return
                if self.catalog_previous.collidepoint(event.pos) and self.catalog_page > 0:
                    self.catalog_page -= 1
                    self._play_sound("catalog_turn")
                elif (self.catalog_next.collidepoint(event.pos)
                      and self.catalog_page + 1 < self.augment_ui.catalog_page_count(self.catalog_rarity)):
                    self.catalog_page += 1
                    self._play_sound("catalog_turn")
                else:
                    for augment, card in self.augment_ui.catalog_cards(
                        self.catalog_panel, self.catalog_rarity, self.catalog_page
                    ):
                        if card.collidepoint(event.pos):
                            entries = self.augment_ui.catalog_entries(self.catalog_rarity)
                            self.catalog_detail_index = entries.index(augment)
                            self._play_sound("settings_click", gain=0.65)
                            break
            return

        if self.settings_open or self.confirm_main_menu:
            self._handle_settings_event(event)
            return
        if (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE) or (
            event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
            and self.settings_button.collidepoint(event.pos)
        ):
            if event.type == pygame.MOUSEBUTTONDOWN:
                self._play_sound("settings_click")
            self.settings_open = True
            self._show_settings_home()
            return

        if self.show_menu:
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if self.catalog_button.collidepoint(event.pos):
                    self.catalog_rarity = next(iter(RARITIES))
                    self.catalog_page = 0
                    self.catalog_detail_index = None
                    self.catalog_open = True
                    self._play_sound("settings_click")
                elif self.start_button.collidepoint(event.pos):
                    self.restart_match()
                    self.show_menu = False
                    if pygame.mixer.get_init() is not None:
                        pygame.mixer.music.stop()
                    self._play_sound("game_start")
            return

        if self.round_result_time > 0:
            return
        if self.match_winner is not None:
            self._handle_match_result_event(event)
            return
        if self.augment_ui.handle_picker_event(event):
            return
        if event.type != pygame.KEYDOWN:
            return
        if len(self.ready_players) < 2:
            for player in (self.p1, self.p2):
                if event.key == self._controls_for_player(player.player_id)["fire"]:
                    self.ready_players.add(player.player_id)
            if len(self.ready_players) == 2:
                self.p1.lock_fire_after_augment(0)
                self.p2.lock_fire_after_augment(0)
        elif not self.augment_ui.active:
            for player in (self.p1, self.p2):
                if event.key == self._controls_for_player(player.player_id)["guard"]:
                    self._activate_guard(player)

    def _handle_match_result_event(self, event):
        loser_controls = self._controls_for_player(3 - self.match_winner)
        fire, guard = loser_controls["fire"], loser_controls["guard"]
        winner_guard = self._controls_for_player(self.match_winner)["guard"]
        if event.type == pygame.WINDOWFOCUSLOST:
            self.match_result_keys.clear()
            return
        if event.type == pygame.KEYDOWN:
            if event.key in (fire, guard):
                self.match_result_keys.add(event.key)
                if fire in self.match_result_keys and guard in self.match_result_keys:
                    self._continue_match()
            elif event.key == winner_guard:
                self.match_result_keys.clear()
                self.confirm_main_menu = True
            return

        # Wait for release before a single key can take precedence over the chord.
        if event.type == pygame.KEYUP and event.key in self.match_result_keys:
            self.match_result_keys.discard(event.key)
            if event.key == guard:
                self.confirm_main_menu = True
                return
            restart = event.key == fire
        else:
            restart = (
                event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                and self.match_restart_button.collidepoint(event.pos)
            )
        if restart:
            self.restart_match()
            self.ready_players.update((1, 2))
            self.p1.lock_fire_after_augment(0.25)
            self.p2.lock_fire_after_augment(0.25)

    def _continue_match(self):
        loser = self.p2 if self.match_winner == 1 else self.p1
        self.match_result_keys.clear()
        self.match_winner = None
        self.match_win_target += CONTINUATION_WINS
        self.augment_ui.open_for_loser(loser)
        loser.require_fire_release = True

    def _load_round_map(self, *, replay: bool = False):
        if not replay or self.map_id is None:
            candidates = [map_id for map_id in MAP_DATA if map_id != self.map_id]
            self.map_id = random.choice(candidates or list(MAP_DATA))
        self.walls: list[pygame.Rect] = []
        self.wall_types: dict[tuple[int, int], int] = {}
        spawns = {}

        for row, tiles in enumerate(MAP_DATA[self.map_id]):
            for col, tile in enumerate(tiles):
                bounds = pygame.Rect(col * TILE_SIZE, row * TILE_SIZE, TILE_SIZE, TILE_SIZE)
                if tile in WALL_COLORS:
                    self.walls.append(bounds)
                    self.wall_types[bounds.topleft] = tile
                elif tile in (PLAYER1_SPAWN, PLAYER2_SPAWN):
                    spawns[tile] = bounds.center

        return spawns[PLAYER1_SPAWN], spawns[PLAYER2_SPAWN]

    def _break_wall(self, wall: pygame.Rect) -> bool:
        if self.wall_types.get(wall.topleft) != BREAKABLE_WALL:
            return False
        self.walls.remove(wall)
        del self.wall_types[wall.topleft]
        return True

    def _can_penetrate_wall(self, wall: pygame.Rect, vx: float, vy: float) -> bool:
        x, y = wall.topleft
        if x in (0, SCREEN_WIDTH - TILE_SIZE) or y in (0, ARENA_HEIGHT - TILE_SIZE):
            return False
        if self.wall_types.get(wall.topleft) == BREAKABLE_WALL:
            return True
        dx, dy = (TILE_SIZE, 0) if abs(vx) >= abs(vy) else (0, TILE_SIZE)
        adjacent = [
            (step, x + step * dx, y + step * dy)
            for step in (-1, 1)
            if (x + step * dx, y + step * dy) in self.wall_types
        ]
        if len(adjacent) == 2:
            return False
        if adjacent:
            step, neighbor_x, neighbor_y = adjacent[0]
            if neighbor_x in (0, SCREEN_WIDTH - TILE_SIZE) or neighbor_y in (0, ARENA_HEIGHT - TILE_SIZE):
                return False
            return (neighbor_x + step * dx, neighbor_y + step * dy) not in self.wall_types
        return True

    def _controls_for_player(self, player_id: int) -> dict:
        return self.p1_controls if player_id == 1 else self.p2_controls

    def resolve_tank_collision(self):
        if not (self.p1.alive and self.p2.alive):
            return

        dx = self.p2.x - self.p1.x
        dy = self.p2.y - self.p1.y
        min_dist = self.p1.radius + self.p2.radius
        dist_sq = dx * dx + dy * dy

        if dist_sq < min_dist * min_dist:
            dist = math.sqrt(dist_sq)
            if dist == 0:
                nx, ny = 1.0, 0.0
                overlap = min_dist
            else:
                nx, ny = dx / dist, dy / dist
                overlap = min_dist - dist

            push = overlap * 0.5
            self.p1.x -= nx * push
            self.p1.y -= ny * push
            self.p2.x += nx * push
            self.p2.y += ny * push

            self.p1.clamp_to_walls(self.walls)
            self.p2.clamp_to_walls(self.walls)

    def _finish_combat_frame(self):
        if self.p1.alive and self.p2.alive:
            return
        self._play_sound("tank_destroyed")
        if self.p1.alive or self.p2.alive:
            winner, loser = (self.p1, self.p2) if self.p1.alive else (self.p2, self.p1)
            self.on_round_end(winner, loser)
            return

        self.round_winner = None
        self.round_result_time = ROUND_RESULT_DURATION

    def on_round_end(self, winner: Tank, loser: Tank):
        winner.score += 1
        loser.alive = False
        self.round_winner = winner
        self.round_result_time = ROUND_RESULT_DURATION

        if winner.score >= self.match_win_target:
            self.match_winner = winner.player_id
        else:
            self.augment_ui.open_for_loser(loser)
            loser.require_fire_release = True

    def start_next_round(self, *, replay: bool = False):
        self.pending_poison_sounds = 0
        if not replay:
            self.round_number += 1
        self.p1.start_pos, self.p2.start_pos = self._load_round_map(replay=replay)
        self.bullets.clear()
        self.lasers.clear()
        self.explosions.clear()
        self.guard_zones.clear()
        self.guard_waves.clear()
        self.guard_ripples.clear()
        self.guard_motions.clear()
        self.tank_fragments.clear()
        self.p1.reset_round()
        self.p2.reset_round()

    def _activate_guard(self, player: Tank):
        if not player.activate_guard():
            return
        self._play_sound("guard_activate")

        enemy = self.p2 if player is self.p1 else self.p1
        # Project each move so later effects use the earlier move's destination.
        player_start = player.x, player.y
        enemy_start = enemy.x, enemy.y
        try:
            self._apply_guard_augments(player, enemy)
        finally:
            player.x, player.y = player_start
            enemy.x, enemy.y = enemy_start

    def _apply_guard_augments(self, player: Tank, enemy: Tank):
        dash_time = 0.0
        for augment in player.applied_augments:
            effect = augment.guard_effect
            if effect == "heal":
                previous_hp = player.hp
                player.heal(15)
                if player.hp > previous_hp:
                    self._play_sound("tank_heal")
                self.guard_ripples.append(GuardRipple(
                    (round(player.x), round(player.y)), augment.accent_color, max_radius=55
                ))
            elif effect in ("push", "pull"):
                self._play_sound(f"guard_{effect}")
                self.guard_ripples.append(GuardRipple(
                    (round(player.x), round(player.y)), augment.accent_color, effect == "pull"
                ))
                dx, dy = enemy.x - player.x, enemy.y - player.y
                distance = math.hypot(dx, dy)
                if (not enemy.alive or not 0 < distance <= 125
                        or not self._has_clear_path((player.x, player.y), (enemy.x, enemy.y))):
                    continue
                enemy.guard_slow_timer = 1.0
                travel = 90 if effect == "push" else -min(
                    90, max(0, distance - player.radius - enemy.radius)
                )
                if travel:
                    self._queue_guard_motion(enemy, player, dx * travel / distance, dy * travel / distance, 0.24)
            elif effect == "mire":
                self._play_sound("guard_mire")
                self.guard_zones.append(GuardZone(
                    player, player.x, player.y, 95, 0.5, 5, 10, augment.accent_color, slows=True
                ))
            elif effect == "pulse":
                zone = GuardZone(
                    player, player.x, player.y, 95, 0.5, 15, 4, augment.accent_color, emits_waves=True
                )
                self._emit_guard_wave(zone)
                self.guard_zones.append(zone)
            elif effect == "dash":
                self._play_sound("guard_dash")
                angle = math.radians(player.angle)
                start = (round(player.x), round(player.y))
                self._queue_guard_motion(
                    player, enemy, 110 * math.cos(angle), 110 * math.sin(angle), 0.24, is_dash=True,
                )
                dash_time += 0.24
                player.guard_time = max(player.guard_time, dash_time + 0.22 + player.guard_window_bonus)
                player.guard_radius_bonus = 16.0
                for center in (start, (round(player.x), round(player.y))):
                    self.guard_ripples.append(GuardRipple(center, augment.accent_color, max_radius=48))

    def _queue_guard_motion(self, tank: Tank, other: Tank, dx: float, dy: float, duration: float, *, is_dash=False):
        x, y = tank.x, tank.y
        tank.displace(dx, dy, self.walls, other)
        self.guard_motions.append(GuardMotion(
            tank, other, (tank.x - x) / duration, (tank.y - y) / duration, duration, is_dash,
        ))

    def _update_guard_motions(self, dt: float):
        budgets = {self.p1: dt, self.p2: dt}
        for motion in self.guard_motions:
            if not motion.tank.alive:
                motion.remaining = 0.0
                continue
            step = min(budgets[motion.tank], motion.remaining)
            if step > 0:
                motion.tank.displace(motion.vx * step, motion.vy * step, self.walls, motion.other)
                motion.remaining -= step
                budgets[motion.tank] -= step
        self.guard_motions = [motion for motion in self.guard_motions if motion.remaining > 1e-9]

    def _has_clear_path(self, start: tuple[float, float], end: tuple[float, float]) -> bool:
        return not any(wall.clipline(start, end) for wall in self.walls)

    def _emit_guard_wave(self, zone: GuardZone):
        self._play_sound("guard_pulse")
        self.guard_waves.append(GuardWave(
            zone.owner, (zone.owner.x, zone.owner.y), zone.radius, zone.damage, zone.color
        ))

    def _update_guard_zones(self, dt: float):
        for ripple in self.guard_ripples:
            ripple.elapsed += dt
        self.guard_ripples = [ripple for ripple in self.guard_ripples if ripple.elapsed < GUARD_RIPPLE_DURATION]
        self.p1.zone_slowed = self.p2.zone_slowed = False
        for wave in self.guard_waves:
            target = self.p2 if wave.owner is self.p1 else self.p1
            distance = math.hypot(target.x - wave.center[0], target.y - wave.center[1])
            previous_radius = wave.radius
            wave.radius = min(wave.max_radius, wave.radius + GUARD_WAVE_SPEED * dt)
            if (not wave.hit and previous_radius <= distance + target.radius
                    and wave.radius >= distance - target.radius
                    and self._has_clear_path(wave.center, (target.x, target.y))):
                wave.hit = True
                target.take_damage(wave.damage, blockable=False)
        self.guard_waves = [wave for wave in self.guard_waves if wave.radius < wave.max_radius]

        mire_damaged = False
        for zone in self.guard_zones:
            target = self.p2 if zone.owner is self.p1 else self.p1
            inside = (
                math.hypot(target.x - zone.x, target.y - zone.y) <= zone.radius
                and self._has_clear_path((zone.x, zone.y), (target.x, target.y))
            )
            zone.elapsed += dt
            while zone.ticks_done < zone.total_ticks and zone.elapsed + 1e-9 >= (zone.ticks_done + 1) * zone.interval:
                zone.ticks_done += 1
                if zone.emits_waves:
                    self._emit_guard_wave(zone)
                elif inside:
                    damage = target.take_damage(zone.damage, blockable=False)
                    mire_damaged |= damage > 0
            if inside and zone.slows and zone.ticks_done < zone.total_ticks:
                target.zone_slowed = True
        self.guard_zones = [zone for zone in self.guard_zones if zone.ticks_done < zone.total_ticks]
        if mire_damaged:
            self._play_sound("mire_tick")

    def _is_dashing(self, tank: Tank) -> bool:
        return any(motion.is_dash and motion.tank is tank for motion in self.guard_motions)

    def _can_hit_tank(self, bullet: Bullet, tank: Tank) -> bool:
        if not tank.alive:
            return False
        dist_sq = (bullet.x - tank.x) ** 2 + (bullet.y - tank.y) ** 2
        if bullet.owner_id == tank.player_id:
            if bullet.dash_reflection_protected:
                if self._is_dashing(tank) or dist_sq <= (bullet.radius + tank.hit_radius) ** 2:
                    return False
                bullet.dash_reflection_protected = False
            if bullet.age < 0.12:
                return False
        return dist_sq <= (bullet.radius + tank.guard_radius) ** 2

    def _spawn_tank_fragments(self, target: Tank, direction: pygame.Vector2):
        forward = direction.normalize() if direction.length_squared() else pygame.Vector2(1, 0)
        center = pygame.Vector2(target.x, target.y)
        jitter = random.Random()
        for index in range(20):
            heading = forward.rotate(jitter.uniform(-55, 55))
            color = target.color if index % 3 else (255, 205, 111)
            self.tank_fragments.append(TankFragment(
                center + heading * jitter.uniform(0, target.hit_radius * 0.6),
                heading * jitter.uniform(85, 260), color,
                jitter.randint(3, 8), jitter.uniform(0.38, 0.82),
            ))

    def _apply_projectile_damage(self, projectile: Bullet | LaserBeam, target: Tank, damage: int) -> bool:
        attacker = self.p1 if projectile.owner_id == 1 else self.p2
        was_alive = target.alive
        revive_ready = target.revive_ready
        shield_ready = target.shield_ready
        health_lost = target.take_damage(damage)
        if shield_ready and not target.shield_ready:
            self._play_sound("shield_block")
        revived = revive_ready and not target.revive_ready
        if was_alive and not target.alive:
            if isinstance(projectile, Bullet):
                direction = pygame.Vector2(projectile.vx, projectile.vy)
            else:
                direction = pygame.Vector2(1, 0).rotate(projectile.angle_deg)
            self._spawn_tank_fragments(target, direction)
        if attacker is not target and health_lost > 0:
            attacker_hp = attacker.hp
            attacker.heal(health_lost * projectile.lifesteal_ratio)
            if attacker.hp > attacker_hp:
                self._play_sound("tank_heal")
                self.guard_ripples.append(GuardRipple(
                    (round(attacker.x), round(attacker.y)), (255, 85, 165), max_radius=44
                ))
        if health_lost > 0 and target.alive and not revived:
            self._play_sound("tank_hit")
            if attacker is not target and projectile.slows_on_hit:
                if target.slow_timer <= 0:
                    self._play_sound("ice_hit")
                target.slow_timer = 1.0
            if projectile.poisons_on_hit:
                poison_damage = max(1, round(BASE_POISON_DAMAGE * projectile.damage / BASE_BULLET_DAMAGE))
                if not target.poison_stacks:
                    self._play_sound("poison_hit")
                target.apply_poison(poison_damage)
        return not target.alive

    def _apply_laser_hits(self, laser: LaserBeam):
        hits = []
        for target in (self.p1, self.p2):
            distance = laser.hit_distance(target)
            if distance is not None:
                hits.append((distance, target))
        for distance, target in sorted(hits, key=lambda hit: hit[0]):
            if laser.owner_id != target.player_id and laser.try_block(target, distance):
                self._play_sound("guard_success")
                if target.has_afterimage:
                    self._play_sound("afterimage")
                return
            self._apply_projectile_damage(laser, target, laser.damage)

    def _resolve_bullet_collisions(self):
        discarded = set()
        active = [bullet for bullet in self.bullets if bullet.active]
        if len(active) < 2:
            return discarded

        # The largest bullet diameter fits in one cell, so only adjacent cells can overlap.
        cell_size = max(32, 2 * max(bullet.radius for bullet in active))

        def cell(bullet):
            return math.floor(bullet.x / cell_size), math.floor(bullet.y / cell_size)

        cells = [cell(bullet) for bullet in active]
        buckets: dict[tuple[int, int], set[int]] = {}
        for i, key in enumerate(cells):
            buckets.setdefault(key, set()).add(i)

        def neighbors(key, after):
            x, y = key
            return sorted(
                i for row in range(y - 1, y + 2) for col in range(x - 1, x + 2)
                for i in buckets.get((col, row), ()) if i > after
            )

        for index, first in enumerate(active):
            if not first.active:
                continue
            for j in neighbors(cells[index], index):
                second = active[j]
                if not second.active or first.owner_id == second.owner_id:
                    continue
                dx, dy = second.x - first.x, second.y - first.y
                contact_distance = first.radius + second.radius
                if dx * dx + dy * dy > contact_distance * contact_distance:
                    continue

                exchanged_damage = min(first.damage, second.damage)
                first.lose_collision_health(exchanged_damage)
                second.lose_collision_health(exchanged_damage)
                if not second.active:
                    discarded.add(second)
                    buckets[cells[j]].discard(j)
                if not first.active:
                    discarded.add(first)
                    buckets[cells[index]].discard(index)
                    break
        return discarded

    def _revive_wave_hits(self, bullet: Bullet) -> bool:
        for player in (self.p1, self.p2):
            if player.revive_flash <= 0:
                continue
            x, y = player.revive_center
            reach = player.revive_wave_radius + bullet.radius
            if (bullet.x - x) ** 2 + (bullet.y - y) ** 2 <= reach ** 2:
                return True
        return False

    def _update_bullets(self, dt: float):
        if not self.bullets:
            return
        # Limit travel per step so fast bullets cannot pass through each other.
        travel_ratio = max(math.hypot(b.vx, b.vy) * dt / MIN_BULLET_RADIUS for b in self.bullets)
        steps = max(1, math.ceil(travel_ratio))
        played_bounce = False
        bullets_cancelled = False
        explosions_before = len(self.explosions)
        strongest_impact = None
        for _ in range(steps):
            for bullet in self.bullets:
                previous_bounces = bullet.bounce_left
                previous_penetrations = bullet.penetrations_remaining
                bullet.update(dt / steps, self.walls, self._break_wall, self._can_penetrate_wall)
                if bullet.penetrations_remaining < previous_penetrations:
                    self._play_sound("wall_pierce")
                if bullet.destroyed_by_wall:
                    strongest_impact = max(strongest_impact or 0, bullet.damage)
                if bullet.bounce_left < previous_bounces and not played_bounce:
                    bounce_sound = "trick_ricochet" if bullet.wall_bounce_damage else "wall_bounce"
                    self._play_sound(bounce_sound)
                    played_bounce = True
            wave_hits = {bullet for bullet in self.bullets if bullet.active and self._revive_wave_hits(bullet)}
            for bullet in wave_hits:
                bullet.active = False
            discarded = self._resolve_bullet_collisions() | wave_hits
            bullets_cancelled |= bool(discarded)
            for bullet in self.bullets:
                if bullet in discarded:
                    continue
                if bullet.active and self._revive_wave_hits(bullet):
                    bullet.active = False
                    bullets_cancelled = True
                else:
                    self._resolve_bullet_impact(bullet)
            self.bullets = [bullet for bullet in self.bullets if bullet.active]
            if not self.bullets:
                break
        if bullets_cancelled:
            self._play_sound("bullet_cancel")                                                                                           
        if strongest_impact is not None:
            self._play_wall_impact(strongest_impact)
        if len(self.explosions) > explosions_before:
            self._play_sound("explosive_round")

    def _resolve_bullet_impact(self, bullet: Bullet) -> bool:
        direct_hit = None
        if bullet.active:
            direct_hit = next((tank for tank in (self.p1, self.p2) if self._can_hit_tank(bullet, tank)), None)
            if direct_hit is None:
                return False
            if direct_hit.try_guard():
                self._play_sound("guard_success")
                if direct_hit.has_afterimage:
                    self._play_sound("afterimage")
                bullet.vx, bullet.vy = -bullet.vx, -bullet.vy
                bullet.owner_id = direct_hit.player_id
                bullet.age = 0.0
                bullet.dash_reflection_protected = self._is_dashing(direct_hit)
                return False
            bullet.active = False

        attacker, enemy = (self.p1, self.p2) if bullet.owner_id == 1 else (self.p2, self.p1)
        blast_damage = 0
        if bullet.explosive:
            blast_radius = bullet.radius * 6
            origin = bullet.wall_impact_origin or (bullet.x, bullet.y)
            self.explosions.append(((round(origin[0]), round(origin[1])), blast_radius, 0.25))
            distance = math.hypot(enemy.x - origin[0], enemy.y - origin[1])
            if (enemy.alive and distance <= blast_radius + enemy.hit_radius
                    and (direct_hit is enemy or self._has_clear_path(origin, (enemy.x, enemy.y)))):
                blast_damage = round(bullet.damage * 0.4)
            for wall in tuple(self.walls):
                if self.wall_types.get(wall.topleft) != BREAKABLE_WALL:
                    continue
                nearest_x = min(wall.right, max(wall.left, origin[0]))
                nearest_y = min(wall.bottom, max(wall.top, origin[1]))
                if math.hypot(nearest_x - origin[0], nearest_y - origin[1]) <= blast_radius:
                    self._break_wall(wall)

        if direct_hit is enemy:
            return self._apply_projectile_damage(bullet, enemy, bullet.damage + blast_damage)
        attacker_defeated = direct_hit is attacker and self._apply_projectile_damage(
            bullet, attacker, bullet.damage
        )
        enemy_defeated = bool(blast_damage and self._apply_projectile_damage(bullet, enemy, blast_damage))
        return attacker_defeated or enemy_defeated

    def _draw_scoreboard(self):
        center_x = self.screen.get_rect().centerx
        panel = pygame.Rect(0, 0, 380, HUD_HEIGHT - 4)
        panel.midtop = (center_x, 4)
        pygame.draw.rect(self.screen, (21, 32, 48), panel, border_radius=10)
        pygame.draw.rect(self.screen, (105, 120, 140), panel, width=1, border_radius=10)

        title = self.title_font.render(f"{self.round_number}라운드", True, (247, 250, 255))
        self.screen.blit(title, title.get_rect(center=panel.center))

        for player, side in ((self.p1, -1), (self.p2, 1)):
            if self.match_win_target > MAX_WINS:
                score = self.hud_font.render(
                    f"{player.player_id}번  {player.score}/{self.match_win_target}", True, player.color,
                )
                self.screen.blit(score, score.get_rect(center=(center_x + side * 126, panel.centery)))
                continue
            label = self.hud_font.render(f"{player.player_id}번", True, player.color)
            self.screen.blit(label, label.get_rect(center=(center_x + side * 166, panel.centery)))
            for index in range(self.match_win_target):
                pip = (center_x + side * (74 + index * 17), panel.centery)
                if index < player.score:
                    pygame.draw.circle(self.screen, player.color, pip, 6)
                else:
                    pygame.draw.circle(self.screen, (105, 120, 140), pip, 6, width=2)

    def _draw_match_result(self):
        winner_id = self.match_winner
        winner = self.p1 if winner_id == 1 else self.p2
        loser_id = 3 - winner_id
        self.screen.blit(self.round_shade, (0, 0))
        panel = self.match_result_panel
        pygame.draw.rect(self.screen, (21, 32, 48), panel, border_radius=16)
        pygame.draw.rect(self.screen, winner.color, panel, width=3, border_radius=16)
        title = self.large_font.render(f"{winner_id}번 플레이어 승리", True, (247, 250, 255))
        self.screen.blit(title, title.get_rect(center=(panel.centerx, panel.top + 52)))
        score = self.title_font.render(f"{self.p1.score}  -  {self.p2.score}", True, (225, 233, 245))
        self.screen.blit(score, score.get_rect(center=(panel.centerx, panel.top + 97)))
        button = self.match_restart_button
        fill = (255, 224, 137) if button.collidepoint(pygame.mouse.get_pos()) else (242, 196, 91)
        pygame.draw.rect(self.screen, fill, button, border_radius=10)
        pygame.draw.rect(self.screen, (255, 240, 189), button, width=2, border_radius=10)
        font = self.augment_ui.catalog_name_font
        label = font.render("재시작", True, (24, 30, 41))
        self.screen.blit(label, label.get_rect(center=button.center))

        loser_controls = self._controls_for_player(loser_id)
        fire = self._key_label(loser_controls["fire"])
        font = self.augment_ui.card_font
        prompt = font.render(f"{fire} 키로 재시작  ·  반사 키로 메인 메뉴", True, (225, 233, 245))
        self.screen.blit(prompt, prompt.get_rect(center=(panel.centerx, panel.top + 200)))

    def _update_projectile_effects(self, dt: float):
        for laser in self.lasers:
            laser.update(dt)
        self.lasers = [laser for laser in self.lasers if laser.active]
        self.explosions = [
            (center, radius, time_left - dt)
            for center, radius, time_left in self.explosions if time_left > dt
        ]

    def _update_round_slow_motion(self, dt: float):
        # Advance the remaining visuals without resolving hits or changing the score.
        slow_dt = min(dt, self.round_result_time) * ROUND_RESULT_TIME_SCALE
        for bullet in self.bullets:
            bullet.update(slow_dt, self.walls, can_penetrate=self._can_penetrate_wall)
        self.bullets = [bullet for bullet in self.bullets if bullet.active]
        self._update_projectile_effects(slow_dt)
        for ripple in self.guard_ripples:
            ripple.elapsed += slow_dt
        self.guard_ripples = [ripple for ripple in self.guard_ripples if ripple.elapsed < GUARD_RIPPLE_DURATION]
        for wave in self.guard_waves:
            wave.radius += GUARD_WAVE_SPEED * slow_dt
        self.guard_waves = [wave for wave in self.guard_waves if wave.radius < wave.max_radius]

        for fragment in self.tank_fragments:
            fragment.elapsed += dt
        self.tank_fragments = [fragment for fragment in self.tank_fragments if fragment.elapsed < fragment.lifetime]

        self.round_result_time = max(0.0, self.round_result_time - dt)
        if self.round_result_time == 0.0:
            if self.round_winner is None and self.match_winner is None:
                self.start_next_round(replay=True)
                self.p1.lock_fire_after_augment(0.25)
                self.p2.lock_fire_after_augment(0.25)
            self.round_winner = None

    def _draw_round_result(self, winner: Tank | None):
        self.screen.blit(self.round_shade, (0, 0))
        center_x, center_y = self.screen.get_rect().center
        panel = pygame.Rect(0, 0, 410, 228)
        panel.center = (center_x, center_y)
        pygame.draw.rect(self.screen, (21, 32, 48), panel, border_radius=16)
        result_color = winner.color if winner is not None else (235, 217, 154)
        pygame.draw.rect(self.screen, result_color, panel, width=3, border_radius=16)

        message = f"{winner.player_id}번 라운드 승리" if winner is not None else "동시 격파"
        title = self.large_font.render(message, True, (247, 250, 255))
        self.screen.blit(title, title.get_rect(midtop=(center_x, panel.top + 25)))
        point = self.large_font.render("+1" if winner is not None else "라운드 무효", True, result_color)
        elapsed = ROUND_RESULT_DURATION - self.round_result_time
        progress = min(1.0, elapsed / 0.45)
        point_y = panel.top + 110 - round(30 * (1 - (1 - progress) ** 2))
        self.screen.blit(point, point.get_rect(midtop=(center_x, point_y)))

        for player in (self.p1, self.p2):
            y = panel.top + 152 + (player.player_id - 1) * 40
            if self.match_win_target > MAX_WINS:
                scored = player is winner
                visible_score = player.score - int(scored and progress < 1.0)
                label = self.title_font.render(
                    f"{player.player_id}번  {visible_score}/{self.match_win_target}", True, player.color,
                )
                self.screen.blit(label, label.get_rect(center=(center_x, y)))
                continue
            label = self.title_font.render(f"{player.player_id}번  {player.score}", True, player.color)
            self.screen.blit(label, label.get_rect(midright=(center_x - 77, y)))
            for index in range(self.match_win_target):
                pip = (center_x - 48 + index * 34, y)
                is_new_point = player is winner and index == player.score - 1
                pygame.draw.circle(self.screen, (105, 120, 140), pip, 10, width=2)
                if index < player.score and (not is_new_point or progress == 1.0):
                    pygame.draw.circle(self.screen, player.color, pip, 10)
                if is_new_point and progress == 1.0:
                    pulse = max(0.0, 1 - (elapsed - 0.45) / 0.35)
                    if pulse > 0:
                        pygame.draw.circle(self.screen, (247, 250, 255), pip, 10 + round(10 * (1 - pulse)), width=2)

    def restart_match(self):
        self.pending_poison_sounds = 0
        self.ready_players.clear()
        self.match_result_keys.clear()
        self.match_win_target = MAX_WINS
        self.round_number = 1
        p1_spawn, p2_spawn = self._load_round_map()
        self.p1 = Tank(1, p1_spawn, 0.0, (220, 80, 80))
        self.p2 = Tank(2, p2_spawn, 180.0, (80, 140, 240))
        self.bullets.clear()
        self.lasers.clear()
        self.explosions.clear()
        self.guard_zones.clear()
        self.guard_waves.clear()
        self.guard_ripples.clear()
        self.guard_motions.clear()
        self.tank_fragments.clear()
        self.match_winner = None
        self.round_winner = None
        self.round_result_time = 0.0
        self.augment_ui.active = False

    def run(self):
        while True:
            dt = self.clock.tick(FPS) / 1000.0
            for event in pygame.event.get():
                self._handle_event(event)

            if self.show_menu:
                self._draw_menu()
                self._draw_settings()
                if self.catalog_open:
                    self._draw_catalog()
                pygame.display.flip()
                continue

            keys = pygame.key.get_pressed()
            ready = len(self.ready_players) == 2
            picker = self.augment_ui.target_tank
            if self.round_result_time > 0:
                if not self.settings_open:
                    self._update_round_slow_motion(dt)
            elif ready and not self.settings_open and self.augment_ui.active and picker is not None:
                p_ctrl = self._controls_for_player(picker.player_id)
                if picker.require_fire_release and not keys[p_ctrl["fire"]]:
                    picker.require_fire_release = False
                previous_index = self.augment_ui.selected_index
                was_confirming = self.augment_ui.confirm_time > 0
                chosen = self.augment_ui.update_and_select(
                    dt, keys, p_ctrl, allow_confirm=not picker.require_fire_release
                )
                if not was_confirming and self.augment_ui.confirm_time > 0:
                    self._play_sound("augment_confirm")
                elif self.augment_ui.selected_index != previous_index:
                    self._play_sound("augment_move")
                if chosen is not None:
                    picker.apply_augment(chosen)
                    if self.augment_ui.active:
                        picker.require_fire_release = True
                    else:
                        self.start_next_round()
                        self.p1.lock_fire_after_augment(0.25)
                        self.p2.lock_fire_after_augment(0.25)
            elif ready and not self.settings_open and self.match_winner is None:
                revive_ready = tuple(player.revive_ready for player in (self.p1, self.p2))
                self._update_guard_motions(dt)
                prev_bullet_count = len(self.bullets)
                prev_laser_count = len(self.lasers)
                for player, controls in ((self.p1, self.p1_controls), (self.p2, self.p2_controls)):
                    siege_activated, opening_shot_charged = player.update(
                        dt, keys, controls, self.walls, self.bullets, self.lasers
                    )
                    if siege_activated:
                        self._play_sound("siege_lock")
                    if opening_shot_charged:
                        self._play_sound("opening_shot_ready")
                self.resolve_tank_collision()
                if len(self.bullets) > prev_bullet_count:
                    self._play_sound("tank_shot")
                if len(self.lasers) > prev_laser_count:
                    self._play_sound("plasma_laser")

                for new_laser in self.lasers[prev_laser_count:]:
                    self._apply_laser_hits(new_laser)
                    for _, wall in new_laser.wall_impacts:
                        self._break_wall(wall)

                self._update_projectile_effects(dt)
                self._update_bullets(dt)
                self._update_guard_zones(dt)
                for player, had_revive in zip((self.p1, self.p2), revive_ready):
                    self.pending_poison_sounds += player.update_poison(dt)
                    player.update_guard(dt)
                    if had_revive and not player.revive_ready:
                        self._play_sound("tank_revive")
                self.bullets = [bullet for bullet in self.bullets if not self._revive_wave_hits(bullet)]
                self._finish_combat_frame()

            if not self.settings_open:
                self._update_poison_sounds(dt)
            self.screen.fill((14, 20, 30))
            pygame.draw.line(self.screen, (75, 85, 108), (0, HUD_HEIGHT - 1), (SCREEN_WIDTH, HUD_HEIGHT - 1))
            self.arena.fill((35, 38, 45))
            for wall in self.walls:
                pygame.draw.rect(self.arena, WALL_COLORS[self.wall_types[wall.topleft]], wall)

            for zone in self.guard_zones:
                if not zone.emits_waves:
                    center = (round(zone.x), round(zone.y))
                    draw_occluded_ring(self.arena, zone.color, center, zone.radius, 3, self.walls)
            for wave in self.guard_waves:
                center = (round(wave.center[0]), round(wave.center[1]))
                draw_occluded_ring(self.arena, wave.color, center, max(2, round(wave.radius)), 3, self.walls)
            for ripple in self.guard_ripples:
                ripple.draw(self.arena, self.walls)
            if self.round_result_time > 0:
                opacity = round(255 * self.round_result_time / ROUND_RESULT_DURATION)
                for player in (self.p1, self.p2):
                    if not player.alive:
                        player.draw_body(self.arena, opacity)
            self.p1.draw(self.arena)
            self.p2.draw(self.arena)
            for fragment in self.tank_fragments:
                fragment.draw(self.arena)
            for bullet in self.bullets:
                bullet.draw(self.arena)
            for laser in self.lasers:
                laser.draw(self.arena)
            for center, radius, time_left in self.explosions:
                draw_occluded_ring(self.arena, (255, 158, 75), center, radius, max(1, round(time_left * 16)), self.walls)

            picker = self.augment_ui.target_tank
            if self.round_result_time > 0:
                if not self.tank_fragments or ROUND_RESULT_DURATION - self.round_result_time >= 0.18:
                    self._draw_round_result(self.round_winner)
            elif self.match_winner is not None:
                self._draw_match_result()
            elif self.augment_ui.active and picker is not None:
                controls = self._controls_for_player(picker.player_id)
                detail_key = controls["down"]
                self.augment_ui.draw_picker_modal(
                    self.screen, self._key_label(controls["fire"]), self._key_label(detail_key),
                    show_detail=bool(keys[detail_key]),
                )
            if not ready:
                self._draw_ready_overlay()
            self._draw_scoreboard()
            self.augment_ui.draw_owned_augments(
                self.screen, self.p1, self.p2,
                pygame.Rect(16, 4, 378, HUD_HEIGHT - 4), pygame.Rect(SCREEN_WIDTH - 394, 4, 378, HUD_HEIGHT - 4),
            )
            self._draw_settings()
            pygame.display.flip()


if __name__ == "__main__":
    TankGameManager().run()