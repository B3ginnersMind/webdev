"""Reading and validating create_vhost.ini."""
import configparser
import grp
import pwd
import re
from dataclasses import dataclass
from pathlib import Path

from vh.ui import abort

SECTION = "newvhost"
NONE = "none"
SITES_AVAILABLE = Path("/etc/apache2/sites-available")
KEYS = ("conf", "server_name", "server_alias", "doc_root",
        "default_user", "php_rel", "pool_name", "pool_user")

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")
_PHP_REL_RE = re.compile(r"^\d+\.\d+$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def is_none(value: str) -> bool:
    """True if an INI value means 'none'."""
    return value.strip().lower() == NONE


@dataclass(frozen=True)
class VhostConfig:
    conf: Path
    server_name: str
    server_alias: str
    doc_root: Path
    default_user: str
    php_rel: str
    pool_name: str
    pool_user: str

    @property
    def has_alias(self) -> bool:
        return not is_none(self.server_alias)

    @property
    def has_php(self) -> bool:
        return not is_none(self.php_rel)

    @property
    def has_pool(self) -> bool:
        return not is_none(self.pool_name)

    @property
    def hostnames(self) -> list[str]:
        """server_name and, if set, server_alias."""
        return [self.server_name, self.server_alias] if self.has_alias else [self.server_name]

    def template_vars(self) -> dict[str, str]:
        """Values for ${...} placeholders in the templates."""
        return {key: str(getattr(self, key)) for key in KEYS}


def load_config(path: Path) -> VhostConfig:
    """Read the INI file, validate it and return the configuration."""
    if not path.is_file():
        abort(f"INI file {path} not found.\n"
              f"    Copy demo_create_vhost.ini to {path.name} and edit it.")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except configparser.Error as exc:
        abort(f"Cannot parse {path}: {exc}")
    if not parser.has_section(SECTION):
        abort(f"Section [{SECTION}] missing in {path}.")

    section = parser[SECTION]
    missing = [key for key in KEYS if not section.get(key, "").strip()]
    if missing:
        abort(f"Missing or empty keys in {path}: {', '.join(missing)}")
    values = {key: section[key].strip() for key in KEYS}
    for key, value in values.items():
        if is_none(value):
            values[key] = NONE
    values["server_name"] = values["server_name"].lower()
    values["server_alias"] = values["server_alias"].lower()

    cfg = VhostConfig(
        conf=Path(values["conf"]),
        server_name=values["server_name"],
        server_alias=values["server_alias"],
        doc_root=Path(values["doc_root"]),
        default_user=values["default_user"],
        php_rel=values["php_rel"],
        pool_name=values["pool_name"],
        pool_user=values["pool_user"],
    )
    _validate(cfg)
    return cfg


def _validate(cfg: VhostConfig) -> None:
    """Abort on inconsistent or implausible values."""
    errors: list[str] = []
    if cfg.conf.parent != SITES_AVAILABLE or cfg.conf.suffix != ".conf":
        errors.append(f"conf must be a *.conf file in {SITES_AVAILABLE} (needed by a2ensite).")
    if not cfg.doc_root.is_absolute() or cfg.doc_root == Path("/"):
        errors.append("doc_root must be an absolute path (not /).")
    if is_none(cfg.server_name) or not _HOSTNAME_RE.match(cfg.server_name):
        errors.append(f"server_name '{cfg.server_name}' is not a valid hostname.")
    if cfg.has_alias:
        if not _HOSTNAME_RE.match(cfg.server_alias):
            errors.append(f"server_alias '{cfg.server_alias}' is not a valid hostname.")
        if cfg.server_alias == cfg.server_name:
            errors.append("server_alias must differ from server_name.")
    if cfg.has_php and not _PHP_REL_RE.match(cfg.php_rel):
        errors.append(f"php_rel '{cfg.php_rel}' must look like 8.4 or be none.")
    if cfg.has_pool:
        if not cfg.has_php:
            errors.append("pool_name is set, but php_rel is none.")
        if not _NAME_RE.match(cfg.pool_name):
            errors.append(f"pool_name '{cfg.pool_name}' contains invalid characters.")
        if is_none(cfg.pool_user) or not _NAME_RE.match(cfg.pool_user):
            errors.append(f"pool_user '{cfg.pool_user}' is invalid.")
    try:
        pwd.getpwnam(cfg.default_user)
        grp.getgrnam(cfg.default_user)
    except KeyError:
        errors.append(f"default_user '{cfg.default_user}' has no matching user and group.")
    if errors:
        abort("Invalid configuration:\n    " + "\n    ".join(errors))


def show_config(cfg: VhostConfig) -> None:
    """Print all configuration values aligned."""
    width = max(len(key) for key in KEYS)
    for key, value in cfg.template_vars().items():
        print(f"{key.ljust(width)} = {value}")
