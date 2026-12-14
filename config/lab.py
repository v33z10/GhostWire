"""Settings for the private localhost UDP test."""

from dataclasses import asdict, dataclass

DIRECTIONS = ("inbound", "outbound", "both")
KEY_MODES = ("toggle", "hold")
RANGES = {"loss": (0, 100), "delay": (0, 2000), "jitter": (0, 2000), "seconds": (1, 120)}
MAX_PROFILES = 20
MAX_NAME = 32


@dataclass(frozen=True)
class LabProfile:
    direction: str = "both"
    loss: int = 0
    delay: int = 0
    jitter: int = 0
    seconds: int = 10
    key_mode: str = "toggle"
    hud: bool = True

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS or self.key_mode not in KEY_MODES or type(self.hud) is not bool:
            raise ValueError("Invalid UDP lab option")
        for field, (minimum, maximum) in RANGES.items():
            value = getattr(self, field)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"{field} must be an integer from {minimum} to {maximum}")

    def to_dict(self) -> dict:
        return asdict(self)


PRESETS = {
    "baseline": LabProfile(),
    "lossy": LabProfile(direction="outbound", loss=25),
    "variable": LabProfile(direction="inbound", delay=350, jitter=200),
    "outage": LabProfile(loss=100, seconds=5),
}


def valid_profile_name(name: str) -> bool:
    return 0 < len(name) <= MAX_NAME and all(character.isprintable() for character in name)


def load_lab_profiles(raw: object) -> dict[str, dict]:
    if not isinstance(raw, dict):
        return {}
    profiles = {}
    for name, value in raw.items():
        if len(profiles) == MAX_PROFILES:
            break
        if not isinstance(name, str) or not valid_profile_name(name.strip()) or not isinstance(value, dict):
            continue
        try:
            profiles[name.strip()] = LabProfile(**value).to_dict()
        except (TypeError, ValueError):
            continue
    return profiles
