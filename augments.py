import os
import random
import pygame

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SEARCH_DIRS = [
    os.path.join(BASE_DIR, "asset"),
    os.path.join(BASE_DIR, "assets"),
    BASE_DIR,
]


def find_asset_path(filename: str) -> str | None:
    """여러 후보 폴더에서 파일 경로를 찾아 반환"""
    for folder in SEARCH_DIRS:
        candidate = os.path.join(folder, filename)
        if os.path.exists(candidate):
            return candidate
    return None


PLASMA_DAMAGE_MULT = 0.75


RARITIES = {
    "common_gray.png": ("일반", 50, (175, 181, 192)),
    "rare_blue.png": ("희귀", 35, (90, 168, 255)),
    "epic_purple.png": ("영웅", 15, (196, 119, 255)),
}


class AugmentEffect:
    """증강 데이터 규격 (01~13 아이콘 및 카드 프레임 기반)"""
    def __init__(
        self,
        aug_id: str,
        name: str,
        desc: str,
        icon_filename: str,
        frame_filename: str,
        accent_color: tuple[int, int, int],
        speed_mult: float = 1.0,
        rot_speed_mult: float = 1.0,
        bullet_speed_mult: float = 1.0,
        reload_time_delta: float = 0.0,
        bounce_bonus: int = 0,
        damage_bonus: int = 0,
        max_hp_bonus: int = 0,
        regen_per_tick: int = 0,
        bullet_radius_bonus: int = 0,
        multishot_count: int = 1,
        extra_spread_shots: int = 0,
        extra_burst_shots: int = 0,
        projectile_range: float | None = None,
        multishot_spread_deg: float = 12.0,
        lifesteal_ratio: float = 0.0,
        shield_recharge: float = 0.0,
        bullet_damage_mult: float = 1.0,
        attack_damage_mult: float = 1.0,
        recoil_distance: float = 0.0,
        penetrates_walls: bool = False,
        has_laser: bool = False,
        explosive_rounds: bool = False,
        growing_rounds: bool = False,
        slowing_hits: bool = False,
        poison_hits: bool = False,
        guard_effect: str | None = None,
        guard_cooldown_pct: float = 0.0,
        guard_cooldown_delta: float = 0.0,
        max_hp_mult: float = 1.0,
        revives: bool = False,
        summary: str = "",
        wall_bounce_damage: int = 0,
        afterimage: bool = False,
        opening_shot_bonus: float = 0.0,
        siege_mode: bool = False,
        guard_window_bonus: float = 0.0,
        reload_time_pct: float = 0.0,
    ):
        self.aug_id = aug_id
        self.name = name
        self.desc = desc
        self.summary = summary or desc
        self.wall_bounce_damage = wall_bounce_damage
        self.afterimage = afterimage
        self.opening_shot_bonus = opening_shot_bonus
        self.siege_mode = siege_mode
        self.guard_window_bonus = guard_window_bonus
        self.icon_filename = icon_filename
        self.frame_filename = frame_filename
        self.accent_color = accent_color

        self.speed_mult = speed_mult
        self.rot_speed_mult = rot_speed_mult
        self.bullet_speed_mult = bullet_speed_mult
        self.reload_time_delta = reload_time_delta
        self.reload_time_pct = reload_time_pct
        self.bounce_bonus = bounce_bonus
        self.damage_bonus = damage_bonus
        self.max_hp_bonus = max_hp_bonus
        self.regen_per_tick = regen_per_tick
        self.max_hp_mult = max_hp_mult
        self.revives = revives
        self.bullet_radius_bonus = bullet_radius_bonus
        self.multishot_count = multishot_count
        self.extra_spread_shots = extra_spread_shots
        self.extra_burst_shots = extra_burst_shots
        self.projectile_range = projectile_range
        self.multishot_spread_deg = multishot_spread_deg
        self.lifesteal_ratio = lifesteal_ratio
        self.shield_recharge = shield_recharge
        self.bullet_damage_mult = bullet_damage_mult
        self.attack_damage_mult = attack_damage_mult
        self.recoil_distance = recoil_distance
        self.penetrates_walls = penetrates_walls
        self.has_laser = has_laser
        self.explosive_rounds = explosive_rounds
        self.growing_rounds = growing_rounds
        self.slowing_hits = slowing_hits
        self.poison_hits = poison_hits
        self.guard_effect = guard_effect
        self.guard_cooldown_pct = guard_cooldown_pct
        self.guard_cooldown_delta = guard_cooldown_delta


    @property
    def colors_laser(self) -> bool:
        return self.has_laser or self.poison_hits or self.slowing_hits or self.lifesteal_ratio > 0

    @property
    def colors_projectiles(self) -> bool:
        return self.colors_laser or self.explosive_rounds or self.growing_rounds or self.penetrates_walls

    @property
    def projectile_color_priority(self) -> int:
        if self.slowing_hits or self.poison_hits or self.explosive_rounds:
            return 3
        if self.has_laser:
            return 2
        return int(self.colors_projectiles)


def create_augment_pool() -> list[AugmentEffect]:
    """asset 폴더의 아이콘과 카드 프레임(common/rare/epic)을 연결한 증강 풀"""
    return [
        AugmentEffect(
            "ricochet_bullet", "반사탄", "벽 반사 횟수 +4, 탄환 피해량 -10%.",
            "01_ricochet_bullet.png", "common_gray.png", (80, 175, 255),
            bounce_bonus=4, bullet_damage_mult=0.9,
            summary="벽에서 여러 번 튕깁니다. 탄환 피해량이 조금 줄어요.",
        ),
        AugmentEffect(
            "bullet_speed", "고속탄", "탄환 속도 +45%",
            "02_bullet_speed.png", "common_gray.png", (70, 215, 255), bullet_speed_mult=1.45,
            summary="탄환이 더 빠르게 날아갑니다.",
        ),
        AugmentEffect(
            "aiming_reticle", "저격", "탄환 속도 +100%, 피해량 +50%, 재장전 시간 +0.75초 발사 시 뒤로 밀립니다.",
            "03_aiming_reticle.png", "common_gray.png", (115, 155, 255),
            bullet_speed_mult=2.0, attack_damage_mult=1.5, reload_time_delta=0.75, recoil_distance=12.0,
            summary="강하고 빠른 탄환. 재장전 시간이 길고 반동이 생깁니다.",
        ),
        AugmentEffect(
            "damage_up", "중량 탄두", "탄환 피해량 +15.",
            "04_damage_up.png", "common_gray.png", (255, 130, 60), damage_bonus=15,
            summary="탄환 피해량이 일정량 증가합니다.",
        ),
        AugmentEffect(
            "bullet_size_up", "대형 포탄", "더 큰 탄환을 발사합니다. 재장전 시간 +0.125초",
            "05_bullet_size_up.png", "common_gray.png", (255, 195, 65),
            bullet_radius_bonus=4, reload_time_delta=0.125,
            summary="더 큰 탄환을 쏩니다. 재장전 시간이 길어집니다.",
        ),
        AugmentEffect(
            "shotgun_spread", "산탄", "5발 발사, 사거리 280픽셀. 탄환 속도이 높을수록 사거리 증가·퍼짐 감소. 중복 시 +4발, 피해량 -50%, 재장전 시간 +0.125초.",
            "06_shotgun_spread.png", "rare_blue.png", (255, 150, 50),
            multishot_count=5, multishot_spread_deg=8.0, projectile_range=280.0,
            attack_damage_mult=0.5, reload_time_delta=0.125,
            summary="가까운 적에게 여러 발을 흩뿌립니다. 한 발의 피해량이 줄어듭니다.",
        ),
        AugmentEffect(
            "laser", "플라스마 창", "레이저, 반사 +1회. 피해량 -25%, 재장전 시간 +0.125초",
            "07_laser.png", "epic_purple.png", (215, 95, 255),
            has_laser=True, attack_damage_mult=PLASMA_DAMAGE_MULT, reload_time_delta=0.125,
            summary="벽에 튕기는 레이저를 쏩니다. 피해량이 줄고 재장전 시간이 길어집니다.",
        ),
        AugmentEffect(
            "glass_cannon_tank", "유리대포", "피해량 +100%, 이동 속도 +25%, 최대 체력 -50%.",
            "08_glass_cannon_tank.png", "rare_blue.png", (90, 200, 255),
            attack_damage_mult=2.0, speed_mult=1.25, max_hp_mult=0.5,
            summary="피해량 대폭 증가 · 이동 속도 증가 · 최대 체력 대폭 감소",
        ),
        AugmentEffect(
            "attack_speed", "고속 재장전", "재장전 시간 -40%",
            "09_attack_speed.png", "epic_purple.png", (255, 175, 70), reload_time_pct=-0.40,
            summary="재장전 시간이 크게 줄어듭니다.",
        ),
        AugmentEffect(
            "lifesteal_bullet", "흡혈탄", "적에게 준 피해량의 30%만큼 체력 회복, 최대 체력 +25",
            "10_lifesteal_bullet.png", "rare_blue.png", (255, 85, 165), lifesteal_ratio=0.30, max_hp_bonus=25,
            summary="적에게 피해를 주면 체력을 회복합니다. 최대 체력도 늘어납니다.",
        ),
        AugmentEffect(
            "health_up", "생명력 핵", "최대 체력 +50, 0.25초마다 체력 2 회복",
            "11_health_up.png", "epic_purple.png", (90, 235, 130), max_hp_bonus=50, regen_per_tick=2,
            summary="최대 체력이 증가하고 체력이 서서히 회복됩니다.",
        ),
        AugmentEffect(
            "movement_speed_tank", "터보 추진기", "이동 속도 +35%",
            "12_movement_speed_tank.png", "common_gray.png", (80, 210, 255), speed_mult=1.35,
            summary="이동 속도가 빨라집니다.",
        ),
        AugmentEffect(
            "invulnerability_shield", "수호 방벽", "피격 1회 차단, 소모 후 5초 뒤 재충전",
            "13_invulnerability_shield.png", "rare_blue.png", (110, 190, 255), shield_recharge=5.0,
            summary="피격을 막는 보호막이 재충전됩니다.",
        ),
        AugmentEffect(
            "explosive_rounds", "폭발탄", "폭발 반경은 탄환 반지름의 6배. 폭발 피해량은 탄환 피해량의 40%.",
            "14_explosive_rounds.png", "rare_blue.png", (255, 145, 70), explosive_rounds=True,
            summary="탄환이 터져 주변 적에게 피해를 줍니다.",
        ),
        AugmentEffect(
            "growing_rounds", "성장탄", "초기 피해량 -25%, 12픽셀마다 피해량 +3%. 성장 상한 없음.",
            "15_growing_rounds.png", "rare_blue.png", (145, 225, 110), growing_rounds=True,
            summary="처음에는 약하지만, 멀리 날아갈수록 탄환이 커지고 강해집니다.",
        ),
        AugmentEffect(
            "slowing_hits", "얼음탄", "피해를 준 상대의 이동 속도 1초간 -60%",
            "16_ice_round.png", "common_gray.png", (105, 210, 255), slowing_hits=True,
            summary="맞은 적의 이동 속도가 크게 느려집니다.",
        ),
        AugmentEffect(
            "poison", "독", "5초 동안 초당 독 피해량 7(기본 탄환 기준). 독 피해량은 탄환 피해량에 비례. 명중 시 중첩.",
            "17_poison.png", "epic_purple.png", (125, 225, 90), poison_hits=True,
            summary="맞은 적이 지속 피해를 받습니다. 독은 중첩됩니다.",
        ),
        AugmentEffect(
            "guard_haste", "쾌속 반사", "반사 쿨타임 -50%",
            "18_guard_haste.png", "epic_purple.png", (100, 225, 255),
            guard_cooldown_pct=-0.50,
            summary="반사를 더 자주 사용할 수 있습니다.",
        ),
        AugmentEffect(
            "guard_heal", "회복 반사", "반사 사용 시 체력 15 회복 / 반사 쿨타임 +1.25초",
            "19_guard_heal.png", "common_gray.png", (100, 235, 145),
            guard_effect="heal", guard_cooldown_delta=1.25,
            summary="반사를 쓰면 체력을 회복합니다. 반사 쿨타임이 길어집니다.",
        ),
        AugmentEffect(
            "guard_push", "충격 반사", "반사를 쓰면 주변 적을 밀어내고 1초간 이동 속도 -70% / 반사 쿨타임 +1.25초",
            "20_guard_push.png", "common_gray.png", (255, 175, 85),
            guard_effect="push", guard_cooldown_delta=1.25,
            summary="반사를 쓰면 주변 적을 밀어내고 느리게 합니다.",
        ),
        AugmentEffect(
            "guard_pull", "중력 반사", "반사를 쓰면 주변 적을 끌어당기고 1초간 이동 속도 -70% / 반사 쿨타임 +1.25초",
            "21_guard_pull.png", "common_gray.png", (195, 130, 255),
            guard_effect="pull", guard_cooldown_delta=1.25,
            summary="반사를 쓰면 주변 적을 끌어당기고 느리게 합니다.",
        ),
        AugmentEffect(
            "guard_mire", "부식 장판", "5초간 주변 적의 이동 속도 -30%, 0.5초마다 피해량 5 / 반사 쿨타임 +1.25초",
            "22_guard_mire.png", "common_gray.png", (150, 225, 95),
            guard_effect="mire", guard_cooldown_delta=1.25,
            summary="적을 둔화시키고 지속 피해를 주는 장판을 펼칩니다.",
        ),
        AugmentEffect(
            "guard_pulse", "파동 고리", "즉시 파동을 내보내고 0.5초마다 반복 (총 5회), 파동당 피해량 15 / 반사 쿨타임 +1.25초",
            "23_guard_pulse.png", "epic_purple.png", (255, 100, 127),
            guard_effect="pulse", guard_cooldown_delta=1.25,
            summary="반사를 쓰면 피해를 주는 파동이 연달아 퍼집니다.",
        ),
        AugmentEffect(
            "guard_dash", "돌진 반사", "반사 범위가 16픽셀 넓어지고, 돌진이 끝난 뒤에도 0.22초간 반사를 유지합니다. 반사 쿨타임 +1.25초.",
            "24_guard_dash.png", "rare_blue.png", (133, 192, 255),
            guard_effect="dash", guard_cooldown_delta=1.25,
            summary="앞으로 돌진하며 더 넓은 범위에서 탄환을 반사합니다.",
        ),
        AugmentEffect(
            "round_fusion", "탄 합성", "피해량 +100%, 재장전 시간 +0.5초",
            "25_round_fusion.png", "rare_blue.png", (255, 160, 65),
            attack_damage_mult=2.0, reload_time_delta=0.5,
            summary="피해량 대폭 증가 · 재장전 시간 대폭 증가",
        ),
        AugmentEffect(
            "tanker", "탱커", "최대 체력 +100, 피해량 -25%, 재장전 시간 +0.125초",
            "26_tanker.png", "epic_purple.png", (106, 200, 139),
            max_hp_bonus=100, attack_damage_mult=0.75, reload_time_delta=0.125,
            summary="최대 체력 대폭 증가 · 피해량 감소 · 재장전 시간 증가",
        ),
        AugmentEffect(
            "penetrator", "관통탄", "연속된 벽은 2칸까지, 탄환 한 발로 최대 3칸까지 통과합니다. 벽 안에서는 탄환 속도이 절반이 됩니다. 재장전 시간 +0.125초.",
            "27_penetrator.png", "rare_blue.png", (126, 230, 255),
            penetrates_walls=True, reload_time_delta=0.125,
            summary="탄환이 얇은 벽을 통과합니다.",
        ),
        AugmentEffect(
            "revive", "부활", "라운드마다 한 번 최대 체력으로 부활합니다. 0.5초간 퍼지는 파동으로 탄환을 없앱니다. 최대 체력 -35%.",
            "28_revive.png", "rare_blue.png", (255, 218, 123),
            max_hp_mult=0.65, revives=True,
            summary="부활할 때 파동으로 탄환을 지웁니다. 최대 체력이 줄어듭니다.",
        ),
        AugmentEffect(
            "burst_fire", "연발 사격", "첫 탄 뒤 3발을 더 쏩니다. 피해량 -60%, 재장전 시간 +0.125초. 재장전 시간은 마지막 탄을 쏜 뒤부터 계산합니다.",
            "29_burst_fire.png", "epic_purple.png", (255, 105, 75),
            extra_burst_shots=3, attack_damage_mult=0.4, reload_time_delta=0.125,
            summary="여러 발을 연달아 쏩니다. 한 발의 피해량이 크게 줄어듭니다.",
        ),
        AugmentEffect(
            "focused_spread", "추가 사격", "두 발을 더 쏩니다. 피해량 -60%, 재장전 시간 +0.25초",
            "30_focused_spread.png", "epic_purple.png", (255, 194, 92),
            extra_spread_shots=2, multishot_spread_deg=6.0,
            attack_damage_mult=0.4, reload_time_delta=0.25,
            summary="여러 발을 좁게 발사합니다. 한 발의 피해량이 크게 줄어듭니다.",
        ),
        AugmentEffect(
            "trick_shot", "트릭샷",
            "탄환 피해량 -10, 재장전 시간 +0.125초. 벽 반사 횟수 +2. 벽에 반사될 때마다 피해량 +15.",
            "31_trick_shot.png", "rare_blue.png", (255, 194, 85),
            damage_bonus=-10, reload_time_delta=0.125, bounce_bonus=2, wall_bounce_damage=15,
            summary="처음엔 약한 탄환이 벽에 튕길 때마다 강해집니다.",
        ),
        AugmentEffect(
            "afterimage", "잔상",
            "반사에 성공하면 즉시 이동 속도 +100%. 보너스가 1초 동안 서서히 줄며, 이동 경로에 잔상이 남습니다.",
            "32_afterimage.png", "rare_blue.png", (92, 221, 255), afterimage=True,
            summary="반사에 성공하면 잠깐 빨라지고 달린 자리에 잔상을 남깁니다.",
        ),
        AugmentEffect(
            "opening_shot", "첫발 장전", "2초 동안 발사하지 않으면 다음 발사의 피해량 +30%.",
            "33_opening_shot.png", "common_gray.png", (255, 195, 92),
            opening_shot_bonus=0.30,
            summary="잠시 사격을 멈추면 다음 발사가 강해집니다.",
        ),
        AugmentEffect(
            "guard_window", "반사 여유", "반사 판정 지속 시간 +0.05초.",
            "34_guard_window.png", "common_gray.png", (108, 220, 250),
            guard_window_bonus=0.05,
            summary="반사할 수 있는 시간이 조금 길어집니다.",
        ),
        AugmentEffect(
            "siege_mode", "시즈모드",
            "3초 동안 이동하지 않으면 탄환 속도 +50%, 피해량 +25%, 재장전 시간 -10%. 제자리 회전 중에도 유지됩니다.",
            "35_siege_mode.png", "common_gray.png", (221, 196, 102), siege_mode=True,
            summary="제자리에 머무르면 탄환이 빠르고 강해지고, 재장전 시간도 줄어듭니다.",
        ),
    ]


class RoundsAugmentUI:
    """
    - 패배한 플레이어의 좌/우 키로 커서 이동, 공격 키로 카드 선택
    - 선택 중 획득한 증강 아이콘에 마우스를 올리면 설명 표시
    """
    def __init__(
        self,
        augment_pool: list[AugmentEffect],
        screen_width: int,
        screen_height: int,
        title_font: pygame.font.Font,
        card_font: pygame.font.Font,
        hud_font: pygame.font.Font,
        *,
        catalog_name_font: pygame.font.Font | None = None,
        catalog_desc_font: pygame.font.Font | None = None,
        arena_top: int = 0,
        tile_size: int,
    ):
        self.augment_pool = augment_pool
        self.screen_width = screen_width
        self.screen_height = screen_height
        self.title_font = title_font
        self.card_font = card_font
        self.hud_font = hud_font
        self.catalog_name_font = catalog_name_font or card_font
        self.catalog_desc_font = catalog_desc_font or card_font

        self.card_icons: dict[str, pygame.Surface] = {}
        self.mini_icons: dict[str, pygame.Surface] = {}
        self.card_frames: dict[str, pygame.Surface] = {}
        self._load_assets()

        self.active = False
        self.target_tank = None
        self.choices: list[AugmentEffect] = []
        self.card_rects: list[pygame.Rect] = []
        self.selected_index = 0
        self.previous_move_keys = (False, False)
        self.open_grace = 0.0
        self.confirm_time = 0.0
        self.confirm_armed = False
        self.stats_button = pygame.Rect(16, arena_top + 14, 180, 36)
        self.stats_panel = pygame.Rect(0, 0, 480, 288)
        self.stats_panel.center = (screen_width // 2, screen_height // 2)
        self.tile_size = tile_size
        self.stats_open = False

    def _load_assets(self):
        for frame_name in ("common_gray.png", "rare_blue.png", "epic_purple.png"):
            fpath = find_asset_path(frame_name)
            if fpath:
                raw_frame = pygame.image.load(fpath).convert_alpha()
                self.card_frames[frame_name] = pygame.transform.smoothscale(raw_frame, (255, 330))

        for aug in self.augment_pool:
            ipath = find_asset_path(aug.icon_filename)
            if ipath:
                raw = pygame.image.load(ipath).convert_alpha()
                self.card_icons[aug.aug_id] = pygame.transform.smoothscale(raw, (112, 112))
                self.mini_icons[aug.aug_id] = pygame.transform.smoothscale(raw, (28, 28))
            else:
                print(f"[경고] 아이콘 파일을 찾지 못했습니다: {aug.icon_filename}")
                card_surf = pygame.Surface((112, 112), pygame.SRCALPHA)
                pygame.draw.rect(card_surf, aug.accent_color, (10, 10, 92, 92), border_radius=14)
                self.card_icons[aug.aug_id] = card_surf

                mini_surf = pygame.Surface((28, 28), pygame.SRCALPHA)
                pygame.draw.rect(mini_surf, aug.accent_color, (2, 2, 24, 24), border_radius=6)
                self.mini_icons[aug.aug_id] = mini_surf

    def open_for_loser(self, loser):
        self.active = True
        self.target_tank = loser
        self.stats_open = False
        owned_ids = {augment.aug_id for augment in loser.applied_augments}
        eligible = [
            augment for augment in self.augment_pool
            if loser.can_combine_augment(augment)
            and not (loser.has_laser and augment.has_laser)
            and not (
                (augment.guard_effect is not None or augment.revives or augment.wall_bounce_damage
                 or augment.afterimage or augment.poison_hits or augment.slowing_hits or augment.explosive_rounds
                 or augment.opening_shot_bonus or augment.siege_mode or augment.growing_rounds)
                and augment.aug_id in owned_ids
            )
        ]
        count = min(5, len(eligible))
        by_rarity = {
            frame: [augment for augment in eligible if augment.frame_filename == frame]
            for frame in RARITIES
        }
        self.choices = []
        for _ in range(count):
            available = [frame for frame, cards in by_rarity.items() if cards]
            frame = random.choices(available, weights=[RARITIES[key][1] for key in available])[0]
            cards = by_rarity[frame]
            self.choices.append(cards.pop(random.randrange(len(cards))))
        self.selected_index = count // 2
        self.previous_move_keys = (False, False)
        self.open_grace = 0.85
        self.confirm_time = 0.0
        self.confirm_armed = False

        gap = 16
        card_w = min(255, (self.screen_width - 32 - (count - 1) * gap) // max(1, count))
        card_h = 330
        total_w = count * card_w + (count - 1) * gap
        start_x = (self.screen_width - total_w) // 2
        y = (self.screen_height - card_h) // 2 + 20

        self.card_rects = [
            pygame.Rect(start_x + i * (card_w + gap), y, card_w, card_h)
            for i in range(count)
        ]

    def update_and_select(
        self, dt: float, keys, player_controls: dict, *, allow_confirm: bool = True
    ) -> AugmentEffect | None:
        if not self.active or not self.choices or self.stats_open:
            return None

        if self.confirm_time > 0:
            self.confirm_time = max(0.0, self.confirm_time - dt)
            if self.confirm_time == 0:
                self.active = False
                return self.choices[self.selected_index]
            return None

        fire_pressed = bool(keys[player_controls["fire"]])
        if self.open_grace > 0:
            self.open_grace = max(0.0, self.open_grace - dt)
        elif not fire_pressed:
            self.confirm_armed = True
        left = bool(keys[player_controls["left"]])
        right = bool(keys[player_controls["right"]])
        previous_left, previous_right = self.previous_move_keys
        move_delta = int(right and not previous_right) - int(left and not previous_left)
        self.previous_move_keys = (left, right)
        self.selected_index = max(0, min(len(self.choices) - 1, self.selected_index + move_delta))

        if allow_confirm and self.confirm_armed and fire_pressed:
            self.confirm_time = 0.65
            self.stats_open = False

        return None

    def draw_owned_augments(
        self, screen: pygame.Surface, p1, p2, left_panel: pygame.Rect, right_panel: pygame.Rect
    ):
        mouse = pygame.mouse.get_pos()
        hovered = None
        for player, panel in ((p1, left_panel), (p2, right_panel)):
            pygame.draw.rect(screen, (21, 32, 48), panel, border_radius=8)
            pygame.draw.rect(screen, (75, 85, 108), panel, width=1, border_radius=8)
            y = panel.centery - 14
            label = self.hud_font.render(f"{player.player_id}번", True, player.color)
            screen.blit(label, label.get_rect(midleft=(panel.left + 12, y + 14)))
            if not player.applied_augments:
                empty = self.catalog_desc_font.render("획득한 증강 없음", True, (183, 195, 213))
                screen.blit(empty, empty.get_rect(midleft=(panel.left + 50, y + 14)))
            augments = player.applied_augments
            slots = (panel.width - 50 + 5) // 33
            visible = slots if len(augments) <= slots else slots - 1
            for index, augment in enumerate(augments[:visible]):
                icon = pygame.Rect(panel.left + 50 + 33 * index, y, 28, 28)
                screen.blit(self.mini_icons[augment.aug_id], icon)
                highlighted = icon.collidepoint(mouse)
                pygame.draw.rect(screen, augment.accent_color, icon, width=2 if highlighted else 1, border_radius=5)
                if highlighted:
                    hovered = augment
            if len(augments) > visible:
                count = self.hud_font.render(f"+{len(augments) - visible}", True, (225, 233, 245))
                center = (panel.left + 50 + 33 * visible + 14, y + 14)
                screen.blit(count, count.get_rect(center=center))

        if hovered is not None:
            tooltip = pygame.Rect(left_panel.right + 8, left_panel.top,
                                  right_panel.left - left_panel.right - 16, left_panel.height)
            pygame.draw.rect(screen, (16, 21, 32), tooltip)
            pygame.draw.rect(screen, hovered.accent_color, tooltip, width=1, border_radius=8)
            title = self.card_font.render(hovered.name, True, (255, 255, 255))
            detail = self.catalog_desc_font.render(hovered.summary, True, (230, 236, 248))
            max_width = tooltip.width - 20
            if detail.get_width() > max_width:
                height = round(detail.get_height() * max_width / detail.get_width())
                detail = pygame.transform.smoothscale(detail, (max_width, max(1, height)))
            screen.blit(title, title.get_rect(center=(tooltip.centerx, tooltip.top + 11)))
            screen.blit(detail, detail.get_rect(center=(tooltip.centerx, tooltip.bottom - 11)))

    def _draw_card_text(self, screen, text, font, color, box, *, align_left=False, fit=False):
        lines = []
        line = ""
        for word in text.split():
            candidate = f"{line} {word}" if line else word
            if line and font.size(candidate)[0] > box.width:
                lines.append(line)
                line = word
            else:
                line = candidate
        if line:
            lines.append(line)

        if not lines:
            return
        labels = [font.render(line, True, color) for line in lines]
        line_height = font.get_linesize()
        if fit:
            content_width = max(label.get_width() for label in labels)
            content_height = line_height * (len(labels) - 1) + max(label.get_height() for label in labels)
            scale = min(1.0, box.width / max(1, content_width), box.height / content_height)
            if scale < 1.0:
                labels = [
                    pygame.transform.smoothscale(label, (
                        max(1, int(label.get_width() * scale)), max(1, int(label.get_height() * scale))
                    ))
                    for label in labels
                ]
                line_height = max(1, int(line_height * scale))
        center_y = box.centery - (len(labels) - 1) * line_height // 2
        for label in labels:
            if align_left:
                position = label.get_rect(midleft=(box.left, center_y))
            else:
                position = label.get_rect(center=(box.centerx, center_y))
            screen.blit(label, position)
            center_y += line_height

    def catalog_entries(self, rarity: str) -> list[AugmentEffect]:
        return sorted(
            (augment for augment in self.augment_pool if augment.frame_filename == rarity),
            key=lambda augment: augment.name,
        )

    def catalog_page_count(self, rarity: str) -> int:
        return max(1, (len(self.catalog_entries(rarity)) + 15) // 16)

    def catalog_cards(self, panel: pygame.Rect, rarity: str, page: int):
        columns = 4
        rows = 4
        gap = 12
        card_width = (panel.width - 44 - gap * (columns - 1)) // columns
        card_height = (panel.height - 130 - gap * (rows - 1)) // rows

        start = page * columns * rows
        for index, augment in enumerate(self.catalog_entries(rarity)[start:start + columns * rows]):
            row, column = divmod(index, columns)
            card = pygame.Rect(
                panel.left + 22 + column * (card_width + gap),
                panel.top + 68 + row * (card_height + gap),
                card_width, card_height,
            )
            yield augment, card

    def draw_catalog(self, screen: pygame.Surface, panel: pygame.Rect, rarity: str, page: int):
        pygame.draw.rect(screen, (16, 21, 32), panel, border_radius=16)
        title = self.title_font.render("증강 도감", True, (250, 252, 255))
        screen.blit(title, (panel.left + 22, panel.top + 20))

        for augment, card in self.catalog_cards(panel, rarity, page):
            pygame.draw.rect(screen, (29, 38, 54), card, border_radius=9)
            if card.collidepoint(pygame.mouse.get_pos()):
                pygame.draw.rect(screen, augment.accent_color, card, width=2, border_radius=9)
            icon = self.mini_icons[augment.aug_id]
            icon_rect = icon.get_rect(topleft=(card.left + 12, card.top + 10))
            screen.blit(icon, icon_rect)
            pygame.draw.rect(screen, augment.accent_color, icon_rect, width=1, border_radius=4)

            text_left = icon_rect.right + 12
            text_width = card.right - text_left - 10
            name_box = pygame.Rect(text_left, card.top + 8, text_width, 30)
            desc_box = pygame.Rect(card.left + 12, card.top + 38, card.width - 24, card.height - 42)
            previous_clip = screen.get_clip()
            screen.set_clip(previous_clip.clip(name_box))
            self._draw_card_text(
                screen, augment.name, self.catalog_name_font, (255, 255, 255), name_box, align_left=True
            )
            screen.set_clip(previous_clip.clip(desc_box))
            self._draw_card_text(
                screen, augment.summary, self.catalog_desc_font, (230, 236, 248), desc_box, align_left=True, fit=True
            )
            screen.set_clip(previous_clip)

    def handle_picker_event(self, event: pygame.event.Event) -> bool:
        if not self.active or self.confirm_time > 0:
            return False
        if event.type != pygame.MOUSEBUTTONDOWN or event.button != 1:
            return False
        if self.stats_button.collidepoint(event.pos):
            self.stats_open = not self.stats_open
            self.confirm_armed = False
            return True
        if self.stats_open:
            if not self.stats_panel.collidepoint(event.pos):
                self.stats_open = False
            return True
        return False

    def _draw_stats_button(self, screen: pygame.Surface):
        button = self.stats_button
        fill = (44, 73, 100) if self.stats_open or button.collidepoint(pygame.mouse.get_pos()) else (21, 32, 48)
        pygame.draw.rect(screen, fill, button, border_radius=8)
        pygame.draw.rect(screen, (185, 209, 231), button, width=1, border_radius=8)
        label = self.card_font.render("탱크 능력치", True, (242, 245, 252))
        screen.blit(label, label.get_rect(center=button.center))

    def draw_tank_stats_panel(self, screen: pygame.Surface, tank, *, basic: bool = False):
        panel = self.stats_panel
        pygame.draw.rect(screen, (21, 32, 48), panel, border_radius=16)
        pygame.draw.rect(screen, (185, 209, 231), panel, width=2, border_radius=16)
        heading = "기본 탱크 능력치" if basic else f"{tank.player_id}번 탱크 능력치"
        title = self.title_font.render(heading, True, (247, 250, 255))
        screen.blit(title, title.get_rect(midtop=(panel.centerx, panel.top + 18)))
        bullet_speed = tank.base_bullet_speed * tank.bullet_speed_mult
        stats = [
            ("최대 체력", f"{tank.max_hp}"),
            ("탄환 피해량", f"{round(tank.projectile_damage)}"),
            ("재장전 시간", f"{tank.fire_interval:g}초"),
            ("이동 속도", f"{tank.base_speed * tank.speed_mult:g}픽셀/초"),
            ("탄환 속도", "레이저" if tank.has_laser else f"{bullet_speed:g}픽셀/초"),
            ("반사 쿨타임", f"{tank.guard_reuse_time:g}초"),
        ]
        for index, (name, value) in enumerate(stats):
            y = panel.top + 67 + index * 28
            label = self.card_font.render(name, True, (202, 216, 232))
            number = self.card_font.render(value, True, (247, 250, 255))
            screen.blit(label, label.get_rect(midleft=(panel.left + 28, y)))
            screen.blit(number, number.get_rect(midright=(panel.right - 28, y)))
        units = self.catalog_desc_font.render(f"{self.tile_size}픽셀 = 맵 1칸", True, (166, 208, 233))
        screen.blit(units, units.get_rect(midright=(panel.right - 28, panel.bottom - 26)))

    def draw_featured_card(self, screen, augment, panel, *, confirmed=False):
        color = augment.accent_color
        pygame.draw.rect(screen, (24, 33, 49), panel, border_radius=20)
        pygame.draw.rect(screen, color, panel, width=3, border_radius=20)
        heading = "증강 선택 완료" if confirmed else RARITIES[augment.frame_filename][0]
        label = self.catalog_name_font.render(heading, True, color)
        screen.blit(label, label.get_rect(midtop=(panel.centerx, panel.top + 20)))
        icon = self.card_icons[augment.aug_id]
        screen.blit(icon, icon.get_rect(center=(panel.centerx, panel.top + 116)))
        name_box = pygame.Rect(panel.left + 24, panel.top + 178, panel.width - 48, 42)
        desc_box = pygame.Rect(panel.left + 30, panel.top + 225, panel.width - 60, panel.height - 245)
        self._draw_card_text(screen, augment.name, self.title_font, (255, 255, 255), name_box, fit=True)
        description = augment.summary if confirmed else augment.desc
        self._draw_card_text(screen, description, self.catalog_name_font, (230, 236, 248), desc_box, fit=True)

    def draw_picker_modal(
        self, screen: pygame.Surface, confirm_key: str, detail_key: str, *, show_detail: bool = False
    ):
        if not self.active or self.target_tank is None:
            return

        overlay = pygame.Surface((self.screen_width, self.screen_height), pygame.SRCALPHA)
        overlay.fill((10, 12, 18, 205))
        screen.blit(overlay, (0, 0))

        if self.confirm_time > 0:
            augment = self.choices[self.selected_index]
            progress = 1 - self.confirm_time / 0.65
            panel = pygame.Rect(0, 0, 410, 320)
            panel.center = screen.get_rect().center
            pop = round(28 * max(0.0, 1 - progress * 4))
            panel.inflate_ip(pop, pop)
            if progress < 0.7:
                spread = round(14 + 84 * progress)
                pygame.draw.rect(screen, augment.accent_color, panel.inflate(spread, spread), width=2, border_radius=24)
            self.draw_featured_card(screen, augment, panel, confirmed=True)
            return

        if show_detail and self.choices and not self.stats_open:
            panel = pygame.Rect(0, 0, 560, 410)
            panel.center = screen.get_rect().center
            self.draw_featured_card(screen, self.choices[self.selected_index], panel)
            hint = self.card_font.render(f"{detail_key} 키를 떼면 카드 목록으로 돌아갑니다", True, (242, 245, 252))
            screen.blit(hint, hint.get_rect(midtop=(panel.centerx, panel.bottom + 14)))
            return

        pid = self.target_tank.player_id
        move_keys = "A / D" if pid == 1 else "← / →"
        title_surf = self.title_font.render(
            f"{pid}번 증강 선택",
            True, (255, 235, 140)
        )
        screen.blit(title_surf, title_surf.get_rect(midtop=(self.screen_width // 2, 66)))
        confirm_hint = f"{confirm_key}로 확정" if self.confirm_armed else f"잠시 뒤 {confirm_key}를 다시 눌러 확정"
        hint = self.card_font.render(
            f"{move_keys}로 이동  ·  {confirm_hint}  ·  {detail_key} 길게 눌러 상세 보기",
            True, (242, 245, 252)
        )
        screen.blit(hint, hint.get_rect(midtop=(self.screen_width // 2, 105)))

        for idx, (aug, rect) in enumerate(zip(self.choices, self.card_rects)):
            is_selected = (idx == self.selected_index)
            draw_rect = rect.inflate(10, 10) if is_selected else rect

            frame_surf = self.card_frames.get(aug.frame_filename)
            if frame_surf:
                scaled_frame = pygame.transform.smoothscale(frame_surf, (draw_rect.w, draw_rect.h))
                screen.blit(scaled_frame, draw_rect.topleft)
            else:
                bg_color = (42, 48, 66) if is_selected else (28, 32, 44)
                pygame.draw.rect(screen, bg_color, draw_rect, border_radius=16)

            _, _, rarity_color = RARITIES[aug.frame_filename]
            pygame.draw.rect(screen, rarity_color, draw_rect, width=4 if is_selected else 2, border_radius=16)

            icon = self.card_icons[aug.aug_id]
            icon_x = draw_rect.centerx - icon.get_width() // 2
            icon_y = draw_rect.y + 29
            screen.blit(icon, (icon_x, icon_y))

            text_panel = pygame.Rect(draw_rect.left + 12, icon_y + 120, draw_rect.width - 24, 174)
            pygame.draw.rect(screen, (16, 21, 32), text_panel, border_radius=10)
            text_width = text_panel.width - 20
            name_box = pygame.Rect(text_panel.left + 10, text_panel.top + 4, text_width, 52)
            desc_box = pygame.Rect(text_panel.left + 10, text_panel.top + 61, text_width, 105)
            self._draw_card_text(screen, aug.name, self.title_font, (255, 255, 255), name_box, fit=True)
            self._draw_card_text(screen, aug.summary, self.card_font, (230, 236, 248), desc_box, fit=True)

            if is_selected:
                self._draw_selected_card_marker(screen, draw_rect)

        if self.stats_open:
            screen.blit(overlay, (0, 0))
            self.draw_tank_stats_panel(screen, self.target_tank)
        self._draw_stats_button(screen)

    def _draw_selected_card_marker(self, screen: pygame.Surface, card: pygame.Rect):
        highlight = (255, 220, 122)
        pygame.draw.rect(screen, highlight, card.inflate(6, 6), width=3, border_radius=19)

        badge = pygame.Rect(0, 0, 118, 28)
        badge.midbottom = (card.centerx, card.top - 12)
        pygame.draw.rect(screen, highlight, badge, border_radius=8)
        pointer = [(card.centerx - 7, badge.bottom - 1), (card.centerx + 7, badge.bottom - 1),
                   (card.centerx, card.top - 4)]
        pygame.draw.polygon(screen, highlight, pointer)
        label = self.catalog_desc_font.render("선택 중", True, (26, 30, 39))
        screen.blit(label, label.get_rect(center=badge.center))