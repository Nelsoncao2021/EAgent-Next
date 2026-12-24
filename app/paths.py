"""Path helpers for EAgent Next (works in dev and in a PyInstaller one-file build)."""
import os
import sys
import tempfile

APP_NAME = "EAgent Next"
APP_ID = "EAgentNext"
APP_VERSION = "2.0.0"
GITHUB_URL = "https://github.com/YaoGaoChaoLe/EAgent"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> str:
    """Directory that contains bundled resources (app/resources)."""
    if is_frozen():
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return base


def resource_path(*parts) -> str:
    return os.path.join(resource_dir(), "app", "resources", *parts)


def web_dir() -> str:
    if is_frozen():
        return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), "web")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def data_root() -> str:
    """Writable application data root."""
    override = os.environ.get("EAGENT_NEXT_DATA")
    if override:
        return os.path.abspath(override)
    local = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(local, APP_ID)


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def data_dir(*parts) -> str:
    return ensure_dir(os.path.join(data_root(), *parts))


def config_path() -> str:
    return os.path.join(ensure_dir(data_root()), "config.json")


def temp_dir() -> str:
    return data_dir("temp")


def log_dir() -> str:
    return data_dir("logs")


def history_dir() -> str:
    return data_dir("history")


def skills_dir() -> str:
    return data_dir("SKILL")


def profile_dir() -> str:
    return data_dir("browser_profile")


def legacy_root() -> str:
    return r"C:\_EAgent"
