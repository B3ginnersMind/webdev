#!/usr/bin/env python3
"""
-------------------------------------------------------------------------
Create a new Apache2 vhost with a Let's Encrypt certificate and,
optionally, a dedicated PHP-FPM pool.
Settings are read from create_vhost.ini (see demo_create_vhost.ini).

Steps:
 1. Create ${doc_root} and copy vh/index.html into it.
 2. Check that ${server_name} / ${server_alias} resolve to this server.
 3. Create ${conf} from vh/template_http_vhost.conf, enable it, reload Apache.
 4. Check index.html via HTTP.
 5. Request a certificate with certbot (webroot method).
 6. Create ${conf} from vh/template_https_vhost.conf, reload Apache.
 7. Check the HTTP -> HTTPS redirect and index.html via HTTPS.
 8. Optionally create a PHP pool (create_vhost_pool.sh) and check PHP.

Existing folders and files are never overwritten.
Usage: sudo python3 create_vhost.py
Manfred Koerkel, 08.12.2026
-------------------------------------------------------------------------
"""
import os
import shutil
from pathlib import Path

from vh.apache import (certificate_exists, configtest, enable_site, graceful,
                       obtain_certificate)
from vh.checks import (check_content, check_dns, check_php, check_redirect,
                       get_server_ips, pick_test_ip)
from vh.config import VhostConfig, load_config, show_config
from vh.fsutil import copy_new_file, ensure_dir, replace_own_file, write_new_file
from vh.runner import run_cmd
from vh.template import render_template
from vh.ui import abort, header, ok, query_continue, warn

__version__ = "1.0.0"

SCRIPT_DIR = Path(__file__).resolve().parent
VH_DIR = SCRIPT_DIR / "vh"
INI_FILE = SCRIPT_DIR / "create_vhost.ini"
POOL_SCRIPT = SCRIPT_DIR / "create_vhost_pool.sh"
INDEX_HTML = VH_DIR / "index.html"
HTTP_TEMPLATE = VH_DIR / "template_http_vhost.conf"
HTTPS_TEMPLATE = VH_DIR / "template_https_vhost.conf"
SSL_OPTIONS = Path("/etc/letsencrypt/options-ssl-apache.conf")
REQUIRED_TOOLS = ("hostname", "a2ensite", "apache2ctl", "curl", "certbot")

DOC_ROOT_DIR_MODE = 0o750
DOC_ROOT_FILE_MODE = 0o640
CONF_FILE_MODE = 0o644


def check_prerequisites(cfg: VhostConfig) -> None:
    """Abort early if tools or program files are missing."""
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    if missing:
        abort(f"Required commands not found: {', '.join(missing)}")
    needed = [INDEX_HTML, HTTP_TEMPLATE, HTTPS_TEMPLATE]
    if cfg.has_pool:
        needed.append(POOL_SCRIPT)
    absent = [str(path) for path in needed if not path.is_file()]
    if absent:
        abort(f"Program files not found: {', '.join(absent)}")


def render(template: Path, cfg: VhostConfig) -> str:
    try:
        return render_template(template, cfg.template_vars())
    except ValueError as exc:
        abort(f"Template error: {exc}")


def continue_on_failure(passed: bool, what: str) -> None:
    """Report the result of a check; on failure ask whether to go on."""
    if passed:
        ok(f"{what}: passed.")
    else:
        warn(f"{what}: FAILED.")
        query_continue("Continue anyway?")


def main() -> None:
    if os.geteuid() != 0:
        abort("Please run this script using sudo!")

    header(f"create_vhost.py {__version__}: variables from {INI_FILE.name}")
    cfg = load_config(INI_FILE)
    show_config(cfg)
    query_continue()
    check_prerequisites(cfg)

    header(f"Document root {cfg.doc_root}")
    ensure_dir(cfg.doc_root, cfg.default_user, DOC_ROOT_DIR_MODE)
    index_file = cfg.doc_root / INDEX_HTML.name
    copy_new_file(INDEX_HTML, index_file, cfg.default_user, DOC_ROOT_FILE_MODE)
    expected_index = index_file.read_text(encoding="utf-8", errors="replace")

    header("DNS check")
    server_ips = get_server_ips()
    if not check_dns(cfg.hostnames, server_ips):
        abort("DNS does not point to this server.")
    test_ip = pick_test_ip(server_ips)

    header(f"HTTP vhost {cfg.conf}")
    http_conf = render(HTTP_TEMPLATE, cfg)
    write_new_file(cfg.conf, http_conf, None, CONF_FILE_MODE)
    enable_site(cfg.conf)
    configtest()
    graceful()

    header("HTTP check")
    if not check_content(cfg.hostnames, "http", test_ip, expected_index):
        abort("index.html is not reachable via HTTP; no certificate requested.")

    header("Let's Encrypt certificate")
    if certificate_exists(cfg):
        # Reusing the certificate avoids Let's Encrypt rate limits
        query_continue("Use the existing certificate (no new request)?")
    elif not obtain_certificate(cfg):
        abort("Certificate could not be obtained.")
    else:
        ok(f"Certificate for {', '.join(cfg.hostnames)} obtained.")

    header(f"HTTPS vhost {cfg.conf}")
    if not SSL_OPTIONS.is_file():
        abort(f"{SSL_OPTIONS} not found (package python3-certbot-apache installed?).")
    replace_own_file(cfg.conf, http_conf, render(HTTPS_TEMPLATE, cfg), CONF_FILE_MODE)
    configtest()
    graceful()

    header("Redirect check HTTP -> HTTPS")
    continue_on_failure(check_redirect(cfg.hostnames, cfg.server_name, test_ip), "Redirect check")

    header("HTTPS check")
    continue_on_failure(check_content(cfg.hostnames, "https", test_ip, expected_index),
                        "HTTPS check")

    if cfg.has_pool:
        header(f"PHP pool {cfg.pool_name}")
        result = run_cmd(["bash", str(POOL_SCRIPT), cfg.pool_user, cfg.php_rel,
                          cfg.pool_name, str(cfg.doc_root), str(cfg.conf)], capture=False)
        if result.returncode != 0:
            abort(f"{POOL_SCRIPT.name} failed.")

    if cfg.has_php:
        header(f"PHP {cfg.php_rel} check")
        # After create_vhost_pool.sh the doc_root belongs to pool_user, and
        # the pool runs as pool_user: the test file must be readable for it.
        owner = cfg.pool_user if cfg.has_pool else cfg.default_user
        if not check_php(cfg.doc_root, cfg.server_name, cfg.php_rel, test_ip, owner):
            warn("PHP check failed.")

    header(f"Done: https://{cfg.server_name}/")


if __name__ == "__main__":
    main()
