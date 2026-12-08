"""DNS, HTTP(S) and PHP checks."""
import ipaddress
import secrets
import socket
from dataclasses import dataclass
from pathlib import Path

from vh.fsutil import write_new_file
from vh.runner import run_cmd
from vh.ui import abort, ok, warn

CURL_TIMEOUT_SECONDS = "15"
_META_MARKER = "\n__CURL_META__ "
REDIRECT_CODES = (301, 302, 307, 308)


# ----------------------------------------------------------------------- DNS

def get_server_ips() -> list[str]:
    """IP addresses of this server according to 'hostname -I'."""
    result = run_cmd(["hostname", "-I"])
    if result.returncode != 0:
        abort("'hostname -I' failed.")
    ips = [str(ipaddress.ip_address(ip)) for ip in result.stdout.split()]
    if not ips:
        abort("'hostname -I' returned no IP addresses.")
    print(f"Server IPs: {', '.join(ips)}")
    return ips


def resolve_host(hostname: str) -> set[str]:
    """All IPv4/IPv6 addresses a hostname resolves to (empty if none)."""
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return set()
    return {str(ipaddress.ip_address(info[4][0].split("%")[0])) for info in infos}


def check_dns(hostnames: list[str], server_ips: list[str]) -> bool:
    """Every hostname must resolve, and only to addresses of this server."""
    all_ok = True
    for hostname in hostnames:
        addresses = resolve_host(hostname)
        if not addresses:
            warn(f"{hostname} cannot be resolved.")
            all_ok = False
            continue
        foreign = sorted(addresses - set(server_ips))
        if foreign:
            warn(f"{hostname} resolves to {', '.join(foreign)}, not an address of this server.")
            all_ok = False
        else:
            ok(f"{hostname} -> {', '.join(sorted(addresses))}")
    return all_ok


def pick_test_ip(server_ips: list[str]) -> str:
    """IP used for curl --resolve: the first IPv4 address, else the first one."""
    for ip in server_ips:
        if ipaddress.ip_address(ip).version == 4:
            return ip
    return server_ips[0]


# ---------------------------------------------------------------------- HTTP

@dataclass(frozen=True)
class HttpResult:
    status: int
    body: str
    redirect_url: str
    error: str


def curl(url: str, hostnames: list[str], ip: str, follow: bool) -> HttpResult:
    """Fetch url while all hostnames are pinned to ip (curl --resolve)."""
    ip_text = f"[{ip}]" if ":" in ip else ip
    cmd = ["curl", "-sS", "--max-time", CURL_TIMEOUT_SECONDS, "-o", "-",
           "-w", _META_MARKER + "%{http_code} %{redirect_url}"]
    for hostname in hostnames:
        for port in (80, 443):
            cmd += ["--resolve", f"{hostname}:{port}:{ip_text}"]
    if follow:
        cmd += ["-L", "--max-redirs", "5"]
    cmd.append(url)
    result = run_cmd(cmd)
    if result.returncode != 0:
        return HttpResult(0, "", "", result.stderr.strip())
    body, _, meta = result.stdout.rpartition(_META_MARKER)
    status, _, redirect_url = meta.partition(" ")
    return HttpResult(int(status or 0), body, redirect_url.strip(), "")


def check_content(hostnames: list[str], scheme: str, ip: str, expected: str) -> bool:
    """index.html must be served with status 200 and the expected content."""
    all_ok = True
    for hostname in hostnames:
        url = f"{scheme}://{hostname}/index.html"
        # https: follow redirects (the alias redirects to server_name)
        res = curl(url, hostnames, ip, follow=(scheme == "https"))
        if res.error:
            warn(f"{url}: {res.error}")
            all_ok = False
        elif res.status != 200:
            warn(f"{url}: HTTP status {res.status}")
            all_ok = False
        elif res.body.strip() != expected.strip():
            warn(f"{url}: content differs from index.html in the document root.")
            all_ok = False
        else:
            ok(f"{url}: status 200, content matches.")
    return all_ok


def check_redirect(hostnames: list[str], server_name: str, ip: str) -> bool:
    """http://<host>/index.html must redirect to https://<server_name>/..."""
    all_ok = True
    target = f"https://{server_name}/"
    for hostname in hostnames:
        url = f"http://{hostname}/index.html"
        res = curl(url, hostnames, ip, follow=False)
        if res.error:
            warn(f"{url}: {res.error}")
            all_ok = False
        elif res.status not in REDIRECT_CODES or not res.redirect_url.startswith(target):
            warn(f"{url}: status {res.status}, redirect to '{res.redirect_url}' "
                 f"(expected {target}...)")
            all_ok = False
        else:
            ok(f"{url}: {res.status} -> {res.redirect_url}")
    return all_ok


# ----------------------------------------------------------------------- PHP

def check_php(doc_root: Path, server_name: str, php_rel: str, ip: str, owner: str) -> bool:
    """Place a temporary PHP file in doc_root and fetch it via HTTPS."""
    test_file = doc_root / f"create_vhost_check_{secrets.token_hex(8)}.php"
    code = "<?php echo 'PHP_OK ' . PHP_MAJOR_VERSION . '.' . PHP_MINOR_VERSION;\n"
    if not write_new_file(test_file, code, owner, 0o640):
        return False
    try:
        url = f"https://{server_name}/{test_file.name}"
        res = curl(url, [server_name], ip, follow=False)
    finally:
        test_file.unlink(missing_ok=True)
    expected = f"PHP_OK {php_rel}"
    if res.error:
        warn(f"{url}: {res.error}")
    elif res.status != 200:
        warn(f"{url}: HTTP status {res.status}")
    elif res.body.strip() != expected:
        warn(f"{url}: unexpected output '{res.body.strip()[:200]}' (expected '{expected}')")
    else:
        ok(f"PHP {php_rel} is executed ({url}).")
        return True
    return False
