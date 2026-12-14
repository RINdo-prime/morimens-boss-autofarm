from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class NormPoint:
    x: float
    y: float

    def to_pixels(self, width: int, height: int) -> tuple[int, int]:
        px = max(0, min(width - 1, int(round(self.x * width))))
        py = max(0, min(height - 1, int(round(self.y * height))))
        return (px, py)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NormPoint:
        return cls(x=float(data["x"]), y=float(data["y"]))


@dataclass(frozen=True)
class NormRect:
    x1: float
    y1: float
    x2: float
    y2: float

    def to_pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        px1 = max(0, min(width, int(round(self.x1 * width))))
        py1 = max(0, min(height, int(round(self.y1 * height))))
        px2 = max(px1 + 1, min(width, int(round(self.x2 * width))))
        py2 = max(py1 + 1, min(height, int(round(self.y2 * height))))
        return (px1, py1, px2, py2)

    def center(self) -> NormPoint:
        return NormPoint(x=(self.x1 + self.x2) / 2.0, y=(self.y1 + self.y2) / 2.0)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NormRect:
        return cls(
            x1=float(data["x1"]),
            y1=float(data["y1"]),
            x2=float(data["x2"]),
            y2=float(data["y2"]),
        )


@dataclass(frozen=True)
class BossSlotConfig:
    slot_id: int
    card_x: tuple[float, float]
    title_y: tuple[float, float]
    status_y: tuple[float, float]
    count_y: tuple[float, float]
    click_point: NormPoint

    def title_rect(self) -> NormRect:
        return NormRect(self.card_x[0], self.title_y[0], self.card_x[1], self.title_y[1])

    def status_rect(self) -> NormRect:
        return NormRect(self.card_x[0], self.status_y[0], self.card_x[1], self.status_y[1])

    def count_rect(self) -> NormRect:
        return NormRect(self.card_x[0], self.count_y[0], self.card_x[1], self.count_y[1])

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "card_x": list(self.card_x),
            "title_y": list(self.title_y),
            "status_y": list(self.status_y),
            "count_y": list(self.count_y),
            "click_point": asdict(self.click_point),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BossSlotConfig:
        return cls(
            slot_id=int(data["slot_id"]),
            card_x=(float(data["card_x"][0]), float(data["card_x"][1])),
            title_y=(float(data["title_y"][0]), float(data["title_y"][1])),
            status_y=(float(data["status_y"][0]), float(data["status_y"][1])),
            count_y=(float(data["count_y"][0]), float(data["count_y"][1])),
            click_point=NormPoint.from_dict(data["click_point"]),
        )


@dataclass
class TemplateSpec:
    name: str
    filename: str
    ref_width: int
    ref_height: int
    search_roi: NormRect
    threshold: float = 0.82
    color_check: bool = False
    max_color_diff: float = 28.0
    click_point: NormPoint | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "filename": self.filename,
            "ref_width": self.ref_width,
            "ref_height": self.ref_height,
            "search_roi": asdict(self.search_roi),
            "threshold": self.threshold,
            "color_check": self.color_check,
            "max_color_diff": self.max_color_diff,
            "click_point": asdict(self.click_point) if self.click_point is not None else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TemplateSpec:
        cp_raw = data.get("click_point")
        return cls(
            name=str(data["name"]),
            filename=str(data["filename"]),
            ref_width=int(data["ref_width"]),
            ref_height=int(data["ref_height"]),
            search_roi=NormRect.from_dict(data["search_roi"]),
            threshold=float(data.get("threshold", 0.82)),
            color_check=bool(data.get("color_check", False)),
            max_color_diff=float(data.get("max_color_diff", 28.0)),
            click_point=NormPoint.from_dict(cp_raw) if cp_raw is not None else None,
        )


def default_boss_slots() -> list[BossSlotConfig]:
    """Measured 16:9 normalized ROIs for the 4 Boss cards on 诸世垂临."""
    return [
        BossSlotConfig(
            slot_id=1,
            card_x=(0.020, 0.230),
            title_y=(0.200, 0.280),
            status_y=(0.520, 0.640),
            count_y=(0.575, 0.635),
            click_point=NormPoint(0.125, 0.430),
        ),
        BossSlotConfig(
            slot_id=2,
            card_x=(0.243, 0.453),
            title_y=(0.200, 0.280),
            status_y=(0.520, 0.640),
            count_y=(0.575, 0.635),
            click_point=NormPoint(0.348, 0.430),
        ),
        BossSlotConfig(
            slot_id=3,
            card_x=(0.467, 0.677),
            title_y=(0.200, 0.280),
            status_y=(0.520, 0.640),
            count_y=(0.575, 0.635),
            click_point=NormPoint(0.572, 0.430),
        ),
        BossSlotConfig(
            slot_id=4,
            card_x=(0.695, 0.955),
            title_y=(0.200, 0.280),
            status_y=(0.520, 0.640),
            count_y=(0.575, 0.635),
            click_point=NormPoint(0.825, 0.430),
        ),
    ]


@dataclass
class CalibrationConfig:
    boss_slots: list[BossSlotConfig] = field(default_factory=default_boss_slots)
    templates: dict[str, TemplateSpec] = field(default_factory=dict)
    support_list_roi: NormRect = field(default_factory=lambda: NormRect(0.15, 0.20, 0.85, 0.82))

    def to_dict(self) -> dict[str, Any]:
        return {
            "boss_slots": [slot.to_dict() for slot in self.boss_slots],
            "templates": {k: v.to_dict() for k, v in self.templates.items()},
            "support_list_roi": asdict(self.support_list_roi),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CalibrationConfig:
        slots_raw = data.get("boss_slots")
        slots = [BossSlotConfig.from_dict(s) for s in slots_raw] if slots_raw else default_boss_slots()
        tpls_raw = data.get("templates", {})
        templates = {k: TemplateSpec.from_dict(v) for k, v in tpls_raw.items()}
        roi_raw = data.get("support_list_roi")
        support_roi = NormRect.from_dict(roi_raw) if roi_raw else NormRect(0.15, 0.20, 0.85, 0.82)
        return cls(boss_slots=slots, templates=templates, support_list_roi=support_roi)


@dataclass
class SettingsConfig:
    window_title: str = "忘卻前夜 Morimens"
    poll_interval_sec: float = 0.8
    click_cooldown_sec: float = 1.2
    auto_click_cooldown_sec: float = 3.0
    battle_timeout_sec: float = 600.0
    unknown_timeout_sec: float = 45.0
    max_support_scrolls: int = 4
    max_support_refreshes: int = 3
    wheel_delta: int = -360
    scroll_mode: str = "wheel"
    support_select_mode: str = "first_filtered"
    event_mode: str = "auto"
    first_support_x: float = 0.385
    first_support_y: float = 0.287
    support_row_step_y: float = 0.160
    boss_order: list[int] = field(default_factory=lambda: [1, 2, 3, 4])
    defeat_action: str = "pause"
    max_consecutive_defeats: int = 2
    max_non_decrement_runs: int = 3
    focus_retry_sec: float = 3.0
    auto_focus_window: bool = True
    corner_failsafe: bool = True
    use_print_window: bool = True
    background_input: bool = False
    ocr_retry_limit: int = 3

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SettingsConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


DEFAULT_TEMPLATE_KEYS: list[dict[str, Any]] = [
    {
        "key": "hub_anchor",
        "label": "诸世垂临主页标志 (推荐，框选左上角「诸世垂临」标题；未采也支持 OCR 自动识别双活动)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "hub_anchor_qunxing",
        "label": "群星阖眼主页标志 (可选，框选左上角「群星阖眼」标题；不采也可自动 OCR 识别)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "boss_enter_btn",
        "label": "Boss 二级详情页进入按钮 (可选，点卡直达编队页请跳过)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_slot_btn",
        "label": "助战入口/空位按钮 (可选，进编队页若需点开助战列表则采集)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_list_roi",
        "label": "助战列表滚动区域 (推荐，框选整个助战列表范围作为搜索与滚轮区)",
        "kind": "region",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_1",
        "label": "助战角色 1 头像 (可选，仅 match_portrait 模式需要；默认模式自动选列表第 1 位)",
        "kind": "template",
        "required": False,
        "color_check": True,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_2",
        "label": "神图队助战角色 2 头像 (推荐)",
        "kind": "template",
        "required": False,
        "color_check": True,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_3",
        "label": "神图队助战角色 3 头像 (推荐)",
        "kind": "template",
        "required": False,
        "color_check": True,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_4",
        "label": "神图队助战角色 4 头像 (推荐)",
        "kind": "template",
        "required": False,
        "color_check": True,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_confirm_btn",
        "label": "助战「上场」确认按钮 (必填，选中助战亮起后采集)",
        "kind": "template",
        "required": True,
        "color_check": True,
        "default_threshold": 0.82,
        "max_color_diff": 22.0,
        "allow_custom_click": False,
    },
    {
        "key": "duplicate_wheel_confirm_btn",
        "label": "重复命轮确认弹窗「确认」按钮 (强烈推荐)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "support_refresh_btn",
        "label": "助战列表刷新按钮 (可选，翻页找不到目标时自动刷新)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "start_battle_btn",
        "label": "亮起状态的「调查」按钮 (必填，必须在选好助战亮起后采集!)",
        "kind": "template",
        "required": True,
        "color_check": True,
        "default_threshold": 0.84,
        "max_color_diff": 20.0,
        "allow_custom_click": False,
    },
    {
        "key": "auto_off",
        "label": "战斗内 AUTO 关闭状态图标 (必填)",
        "kind": "template",
        "required": True,
        "color_check": True,
        "default_threshold": 0.82,
        "max_color_diff": 20.0,
        "allow_custom_click": False,
    },
    {
        "key": "auto_on",
        "label": "战斗内 AUTO 开启状态图标 (强烈推荐，防止重复误关)",
        "kind": "template",
        "required": False,
        "color_check": True,
        "default_threshold": 0.82,
        "max_color_diff": 20.0,
        "allow_custom_click": False,
    },
    {
        "key": "settlement_1",
        "label": "胜利结算页 1 (必填，可右键指定安全空白点击点防点开道具)",
        "kind": "template",
        "required": True,
        "color_check": False,
        "default_threshold": 0.80,
        "allow_custom_click": True,
    },
    {
        "key": "settlement_2",
        "label": "胜利结算/领奖返回页 2 (可选，若结算有两步则采集)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.80,
        "allow_custom_click": True,
    },
    {
        "key": "boss_exhausted",
        "label": "Boss 已刷满 0/50 特殊图标 (可选，OCR 兜底用)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "defeat_indicator",
        "label": "战败界面标识 (可选，默认检测到即安全暂停)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
    {
        "key": "defeat_return_btn",
        "label": "战败界面专用「返回」按钮 (可选，绝不采集复活按钮)",
        "kind": "template",
        "required": False,
        "color_check": False,
        "default_threshold": 0.82,
        "allow_custom_click": False,
    },
]


def load_settings(path: Path) -> SettingsConfig:
    if not path.exists():
        return SettingsConfig()
    data = json.loads(path.read_text(encoding="utf-8"))
    return SettingsConfig.from_dict(data)


def save_settings(path: Path, cfg: SettingsConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_calibration(path: Path) -> CalibrationConfig:
    if not path.exists():
        return CalibrationConfig()
    data = json.loads(path.read_text(encoding="utf-8"))
    return CalibrationConfig.from_dict(data)


def save_calibration(path: Path, cfg: CalibrationConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
