"""Apache2 and certbot commands."""
import time
from pathlib import Path

from vh.config import VhostConfig
from vh.runner import print_output, run_cmd
from vh.ui import abort, info, ok, warn

LETSENCRYPT_LIVE = Path("/etc/letsencrypt/live")
LETSENCRYPT_RENEWAL = Path("/etc/letsencrypt/renewal")
GRACEFUL_WAIT_SECONDS = 2


def enable_site(conf: Path) -> None:
    """a2ensite <conf>; abort on error."""
    result = run_cmd(["a2ensite", conf.name])
    print_output(result)
    if result.returncode != 0:
        abort(f"a2ensite {conf.name} failed.")


def configtest() -> None:
    """apache2ctl configtest; abort on error."""
    result = run_cmd(["apache2ctl", "configtest"])
    print_output(result)
    if result.returncode != 0:
        abort("Apache configuration test failed.")
    ok("Apache configuration test passed.")


def graceful() -> None:
    """apache2ctl graceful; abort on error. Waits briefly for the reload."""
    result = run_cmd(["apache2ctl", "graceful"])
    print_output(result)
    if result.returncode != 0:
        abort("apache2ctl graceful failed.")
    time.sleep(GRACEFUL_WAIT_SECONDS)
    ok("Apache reloaded gracefully.")


def certificate_exists(cfg: VhostConfig) -> bool:
    """Check for an existing certificate named ${server_name}.

    If one exists, show certbot's details, warn if its domains differ
    from ${server_name}/${server_alias}, and return True.
    """
    live_dir = LETSENCRYPT_LIVE / cfg.server_name
    renewal_conf = LETSENCRYPT_RENEWAL / f"{cfg.server_name}.conf"
    if not live_dir.exists() and not renewal_conf.exists():
        return False
    info(f"A certificate named {cfg.server_name} already exists:")
    result = run_cmd(["certbot", "certificates", "--cert-name", cfg.server_name])
    print_output(result)
    cert_domains: set[str] = set()
    for line in result.stdout.splitlines():
        key, _, value = line.strip().partition(":")
        if key == "Domains":
            cert_domains = set(value.split())
    if cert_domains and cert_domains != set(cfg.hostnames):
        warn(f"Its domains ({', '.join(sorted(cert_domains))}) differ from "
             f"the configured ones ({', '.join(cfg.hostnames)}).")
    return True


def obtain_certificate(cfg: VhostConfig) -> bool:
    """Request a Let's Encrypt certificate via the webroot method.

    certbot runs attached to the terminal, because it may ask questions.
    """
    cmd = ["certbot", "certonly", "--webroot", "-w", str(cfg.doc_root)]
    for hostname in cfg.hostnames:
        cmd += ["-d", hostname]
    result = run_cmd(cmd, capture=False)
    live_dir = LETSENCRYPT_LIVE / cfg.server_name
    files_ok = (live_dir / "fullchain.pem").exists() and (live_dir / "privkey.pem").exists()
    return result.returncode == 0 and files_ok
