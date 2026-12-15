"""Device-local send-scope templates. Reading a template never grants consent."""

from dataclasses import dataclass, asdict

from . import settings
from .persistence import FileLock, PersistenceError, read_json_object, atomic_write_json


@dataclass(frozen=True)
class Scope:
    material: bool
    live: bool
    excerpts: bool

    def summary(self):
        labels = ["会前理解材料", "会中发送新增定稿", "会中附带材料摘录"]
        return (
            "、".join(
                label for label, enabled in zip(labels, (self.material, self.live, self.excerpts)) if enabled
            )
            or "全部关闭（仅本地）"
        )


def template(mode, *, save=None, forget=False):
    """Load, explicitly save, or explicitly forget one mode in a locked transaction."""
    if mode not in ("listen", "present"):
        raise ValueError("未知汇报模式")
    root = settings.data_dir()
    path = root / "briefing_preferences.json"
    if save is None and not forget and not path.exists():
        return None
    with FileLock(root / ".briefing_preferences.lock"):
        value = read_json_object(path) if path.exists() else {"version": 1, "modes": {}}
        modes = value.get("modes")
        if (
            type(value.get("version")) is not int
            or value["version"] != 1
            or not isinstance(modes, dict)
            or set(modes) - {"listen", "present"}
        ):
            raise PersistenceError("偏好格式不兼容，未覆盖。")
        keys = {"material", "live", "excerpts"}
        for fields in modes.values():
            if (
                not isinstance(fields, dict)
                or set(fields) != keys
                or any(type(v) is not bool for v in fields.values())
            ):
                raise PersistenceError("偏好数据无效，未覆盖。")
        if forget:
            modes.pop(mode, None)
        elif save is not None:
            if not isinstance(save, Scope) or any(type(v) is not bool for v in asdict(save).values()):
                raise ValueError("预期三个布尔开关")
            modes[mode] = asdict(save)
        if forget or save is not None:
            atomic_write_json(path, value)
        return Scope(**modes[mode]) if mode in modes else None
