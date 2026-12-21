#!/usr/bin/env python3
"""
-------------------------------------------------------------------------------
Duplicate a website on the same server, e.g. refresh a dev or test site
from the production site.

Web files and database are copied from the source website to the target
website. Both websites must be listed in the website table (website_table.txt).
The general parameters are read from website_manager_config.ini.

Each copy job is described by a section of the ini file copy_website.ini
(located in the folder of this script). See demo_copy_website.ini.
  source_siteName         siteName of the source website
  target_siteName         siteName of the target website
  preserved_target_files  files of the target website (relative to its
                          document root) which are kept, e.g. config files
  wp_cli_postprocess      WP-CLI commands executed in the target folder
                          after copying, or "none"

Workflow:
  1. dump the source database and import it into the target database
     (the target database must exist and be accessible)
  2. save the preserved target files
  3. mirror the source folder to the target folder (rsync or Python)
  4. restore the preserved target files
  5. adjust owner and permissions of the target files
  6. For Joomla, Mediawiki and Wordpress: check and adjust DB credentials
     (CMS from the comment column or, if missing there, from the config file)
  7. run the optional WP-CLI postprocessing commands, but only if
     "wp config get DB_NAME" in the target folder returns the target database

Usage:
  copy_website.py section_name                 (uses copy_website.ini)
  copy_website.py section_name -c file.ini     (uses alternative ini file)
-------------------------------------------------------------------------------
"""
import argparse
import configparser
import contextlib
import filecmp
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import cast

import wm.utils as utils
import wm.dbaccess as dbaccess
from wm.backup import dump_database
from wm.config import Parameters
from wm.dbutils import is_database_accessible
from wm.restore import restore_database
from wm.utils import abort, print_line, query_continue, rmtree_force
from wm.websites import WebSiteData, WebSiteTable

__version__ = "2.1.0"

SCRIPT_FOLDER = Path(__file__).resolve().parent
DEFAULT_INI_FILE = "copy_website.ini"
PARAMS_FILE = "website_manager_config.ini"
WEBSITES_FILE = "website_table.txt"
NONE = "none"


# -----------------------------------------------------------------------------
# Directory mirroring
# -----------------------------------------------------------------------------
def mirror_directory(source: str | Path, destination: str | Path) -> None:
    """
    Mirror the directory tree source exactly at destination.
    Files and folders in destination which are missing in source are deleted.
    Uses rsync if available, otherwise a pure Python implementation.
    """
    src = Path(source)
    dst = Path(destination)
    if not src.is_dir():
        abort("mirror_directory: source folder missing:", str(src))
    dst.parent.mkdir(parents=True, exist_ok=True)

    rsync = shutil.which("rsync")
    if rsync:
        print("Mirroring with rsync:", src, "->", dst)
        # Trailing slashes: copy the content of src into dst
        cmd = [rsync, "-a", "--delete", f"{src}/", f"{dst}/"]
        result = subprocess.run(cmd)
        if result.returncode != 0:
            abort("rsync failed with exit code", str(result.returncode))
    else:
        print("rsync not available, mirroring with Python:", src, "->", dst)
        _mirror_python(src, dst)


def _remove_path(path: Path) -> None:
    """Remove a file, symlink or directory tree."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        rmtree_force(path)
    elif path.exists():
        # special files like fifos or sockets
        path.unlink()


def _mirror_python(src: Path, dst: Path) -> None:
    """
    rsync-like mirroring (rsync -a --delete) with filecmp and shutil.
    Files are compared by type, size and modification time first
    (quick check), their content is only compared if these differ.
    Symlinks are copied as symlinks. Special files are skipped.
    """
    if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
        _remove_path(dst)
    dst.mkdir(parents=True, exist_ok=True)

    src_names: set[str] = set()
    with os.scandir(src) as it:
        entries = list(it)
    for entry in entries:
        src_names.add(entry.name)
        s = Path(entry.path)
        d = dst / entry.name
        if entry.is_symlink():
            link_target = os.readlink(s)
            if d.is_symlink() and os.readlink(d) == link_target:
                continue
            if d.exists() or d.is_symlink():
                _remove_path(d)
            os.symlink(link_target, d)
        elif entry.is_dir(follow_symlinks=False):
            _mirror_python(s, d)
        elif entry.is_file(follow_symlinks=False):
            if d.is_symlink() or (d.exists() and not d.is_file()):
                _remove_path(d)
            if d.exists() and filecmp.cmp(s, d, shallow=True):
                continue
            # unlink first: copying onto a read-only file would fail
            d.unlink(missing_ok=True)
            shutil.copy2(s, d)
        else:
            print("Skipping special file:", s)

    # delete everything which is not present in source
    for d in dst.iterdir():
        if d.name not in src_names:
            _remove_path(d)
    shutil.copystat(src, dst)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def read_lines(section: configparser.SectionProxy, key: str) -> list[str]:
    """Read a (multi-line) ini value as list of non-empty stripped lines."""
    raw = section.get(key, fallback="")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def query_yes_no(msg: str) -> bool:
    answer = input(msg + " [y/N]: ").strip().lower()
    return answer in ("y", "yes", "j", "ja")

def query_yes_no_quit(msg: str) -> bool:
    answer = input(msg + " [(y)es/(n)o/(q)uit]: ").strip().lower()
    if answer in ("q", "quit"):
        quit()
    return answer in ("y", "yes", "j", "ja")

def get_site_or_abort(websites: WebSiteTable, site_name: str, websitesfile: Path) -> WebSiteData:
    if not websites.hasSite(site_name):
        websites.show()
        abort(f'Website "{site_name}" not present in website table {websitesfile}')
    return websites.getSite(site_name)


def run_or_abort(cmd: list[str]) -> None:
    print(" ".join(cmd))
    result = subprocess.run(cmd)
    if result.returncode != 0:
        abort("Command failed:", " ".join(cmd))


def is_relative_to(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def get_files_to_be_checked(
    wwwroot: str | Path,
    site_source: WebSiteData,
    site_target: WebSiteData,
    preserved_target_files: list[str],
) -> list[str]:
    """
    Return the files (.htaccess and known CMS configs) that exist in the
    source website and are either missing in the target website or not
    listed in preserved_target_files.
    """
    source_folder = Path(wwwroot) / site_source.wwwSubdir
    target_folder = Path(wwwroot) / site_target.wwwSubdir
    files_to_be_checked: list[str] = []
    for file in [".htaccess", *dbaccess.get_known_configs()]:
        if not (source_folder / file).is_file():
            continue
        if not (target_folder / file).is_file() or file not in preserved_target_files:
            files_to_be_checked.append(file)
    return files_to_be_checked


def check_cms_consistency(
    source_folder: Path,
    site_source: WebSiteData,
    site_target: WebSiteData,
) -> None:
    """
    Abort if a CMS named in the comment column of source or target website
    contradicts the CMS config file found in the source folder.
    The target folder becomes a mirror of the source folder, so the config
    files of the source folder are relevant for both websites.
    """
    file_cms = dbaccess.detect_cms_from_files(source_folder)
    if len(file_cms) > 1:
        abort("Multiple CMS config files in source folder:", ", ".join(file_cms))
    for site in (site_source, site_target):
        comment_cms = dbaccess.detect_cms_from_comment(site, quiet=True)
        if comment_cms != NONE and file_cms and comment_cms != file_cms[0]:
            abort(f"Website '{site.siteName}': comment names CMS '{comment_cms}',",
                  f"but the source folder contains the config of '{file_cms[0]}'.",
                  "Edit website table first!")
    if file_cms:
        print(f"CMS of source folder: {file_cms[0]}",
              f"(config file {dbaccess.CMS_DICT[file_cms[0]].config})")


def wp_cli_base(site_target: WebSiteData) -> list[str]:
    """
    Return the command prefix for WP-CLI calls in the target folder:
    "sudo -u owner wp" for websites with an own owner, otherwise "wp"
    ("wp --allow-root" when running as root, WP-CLI refuses root otherwise).
    """
    if site_target.owner != "default":
        return ["sudo", "-u", site_target.owner.split(":")[0], "wp"]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return ["wp", "--allow-root"]
    return ["wp"]


def is_wp_config_on_target_db(site_target: WebSiteData, target_folder: Path) -> bool:
    """
    Safety check before WP-CLI postprocessing: the wp-config.php of the target
    folder must exist and "wp config get DB_NAME" must return exactly the
    target database of the website table. Otherwise WP-CLI could modify
    another database, e.g. the database of the source website.
    """
    config_file = target_folder / dbaccess.WORDPRESS.config
    if not config_file.is_file():
        # WP-CLI would also search the parent folder for wp-config.php
        print("==> wp-config.php missing in target folder:", config_file)
        return False
    cmd = [*wp_cli_base(site_target), "config", "get", "DB_NAME"]
    print(" ".join(cmd))
    result = subprocess.run(cmd, cwd=target_folder, capture_output=True, text=True)
    if result.returncode != 0:
        print("==> WP-CLI could not read DB_NAME:", result.stderr.strip())
        return False
    wp_db_name = result.stdout.strip()
    if wp_db_name != site_target.dbName:
        print(f"==> wp-config.php uses database '{wp_db_name}',",
              f"website table expects '{site_target.dbName}'.")
        return False
    print(f"wp-config.php uses target database '{wp_db_name}'.")
    return True


# -----------------------------------------------------------------------------
# Main program
# -----------------------------------------------------------------------------
def main() -> None:
    # ===== 1. Script options =================================================
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("section_name", nargs="?", type=str, default=None,
                   help="section of the ini file which describes the copy job")
    p.add_argument("-c", "--config", type=str, default=DEFAULT_INI_FILE,
                   help=f"alternative ini file (default: {DEFAULT_INI_FILE})")
    p.add_argument("-v", "--version", action="version",
                   version=f"%(prog)s version {__version__}")
    args = p.parse_args()

    # Enables line editing and history for input(), where available.
    with contextlib.suppress(ImportError):
        importlib.import_module("readline")

    # ===== 2. Read data =====================================================
    os.chdir(SCRIPT_FOLDER)
    paramsfile = SCRIPT_FOLDER / PARAMS_FILE
    websitesfile = SCRIPT_FOLDER / WEBSITES_FILE
    utils.is_file_or_abort(str(paramsfile))
    utils.is_file_or_abort(str(websitesfile))

    ini_file = Path(args.config)
    if not ini_file.is_absolute():
        ini_file = SCRIPT_FOLDER / ini_file
    utils.is_file_or_abort(str(ini_file))

    print_line()
    params = Parameters(str(paramsfile))
    if params.get("runasroot") == "true":
        utils.check_root_user()
    websites = WebSiteTable(str(websitesfile))

    # Interpolation disabled: WP-CLI commands may contain '%'
    copy_config = configparser.ConfigParser(interpolation=None)
    print("Reading:", ini_file)
    copy_config.read(ini_file, encoding="utf-8")
    if not args.section_name:
        print("Available sections:", ", ".join(copy_config.sections()))
        abort("Please enter a section name.")
    if not copy_config.has_section(args.section_name):
        print("Available sections:", ", ".join(copy_config.sections()))
        abort(f'Section "{args.section_name}" missing in {ini_file}')
    print("Section:", args.section_name)
    section = copy_config[args.section_name]

    # option names are case-insensitive in configparser
    source_siteName: str = section.get("source_siteName", fallback="").strip()
    target_sitename: str = section.get("target_sitename", fallback="").strip()
    if not source_siteName or not target_sitename:
        abort("source_siteName or target_sitename missing in section", args.section_name)
    if source_siteName == target_sitename:
        abort("Source and target website must be different.")

    preserved_target_files: list[str] = read_lines(section, "preserved_target_files")
    if preserved_target_files in ([], [NONE]):
        preserved_target_files = []
    wp_cli_postprocess: list[str] = read_lines(section, "wp_cli_postprocess")
    if not wp_cli_postprocess:
        wp_cli_postprocess = [NONE]
    do_postprocess = wp_cli_postprocess[0] != NONE

    wwwroot = Path(params.get("wwwroot"))
    site_source: WebSiteData = get_site_or_abort(websites, source_siteName, websitesfile)
    site_target: WebSiteData = get_site_or_abort(websites, target_sitename, websitesfile)

    if site_target.wwwSubdir.strip("/ ") in ("", ".", NONE):
        abort("Invalid wwwSubdir of target website:", site_target.wwwSubdir)
    source_folder = wwwroot / site_source.wwwSubdir
    target_folder = wwwroot / site_target.wwwSubdir
    source_database = site_source.dbName
    target_database = site_target.dbName
    source_has_database = source_database != NONE

    target_database_exists: bool = (
        target_database != NONE
        and is_database_accessible(params, site_target, show="silent"))

    # ===== 3. Show data =====================================================
    print_line()
    info: list[tuple[str, object]] = [
        ("webroot base folder", wwwroot),
        ("source website", source_siteName),
        ("source webSubdir", site_source.wwwSubdir),
        ("source database", source_database),
        ("source comment", site_source.comment),
        ("target website", target_sitename),
        ("target webSubdir", site_target.wwwSubdir),
        ("target database", target_database),
        ("target database exists", target_database_exists),
        ("target owner", site_target.owner),
        ("target comment", site_target.comment),
        ("target preserved", preserved_target_files),
        ("target postprocess", wp_cli_postprocess),
    ]
    width = max(len(label) for label, _ in info)
    for label, value in info:
        if isinstance(value, list) and value:
            # First entry next to the label, further entries aligned below it
            print(f"{label.ljust(width)} : {value[0]}")
            for item in cast(list[object], value)[1:]:
                print(f"{' '.ljust(width)} : {item}")
        else:
            print(f"{label.ljust(width)} : {value}")
    print_line()

    # ===== 4. Checks ========================================================
    if not source_folder.is_dir():
        abort("Source folder missing:", str(source_folder))
    if is_relative_to(target_folder, source_folder) or is_relative_to(source_folder, target_folder):
        abort("Source and target folder must not be nested:",
              str(source_folder), str(target_folder))
    if not dbaccess.is_sitedata_copy_compatible(site_source, site_target):
        abort("Incompatibe website entries.")
    check_cms_consistency(source_folder, site_source, site_target)
    if source_has_database and not is_database_accessible(params, site_source):
        abort("Source database", source_database, "does not exist or is not accessible.")
    if do_postprocess and shutil.which("wp") is None:
        abort('WP-CLI command "wp" not available.')
    for rel in preserved_target_files:
        if Path(rel).is_absolute() or not is_relative_to(target_folder / rel, target_folder):
            abort("Preserved file must be a relative path inside the target folder:", rel)
    if source_has_database and not target_database_exists:
        abort(f"Target database {target_database} does not exist. Create it first!")
    if params.get("runasroot") != "true":
        if site_target.owner != "default" or params.get("wwwusergroup") != NONE:
            abort("Changing file owner only with root permissions.")

    print_line()
    print("WARNING: The web folder", target_folder, "will be overwritten!")
    if target_database_exists:
        print("WARNING: The database", target_database, "will be overwritten!")
    files_to_be_checked =  get_files_to_be_checked(wwwroot, site_source, site_target,
                                                   preserved_target_files)

    # A snapshot needs the target folder and, if any, the target database
    if target_folder.is_dir() and (target_database == NONE or target_database_exists):
        if query_yes_no_quit(f"Create a snapshot of {target_sitename} with website_manager.py first?"):
            cmd = [sys.executable, str(SCRIPT_FOLDER / "website_manager.py"),
                   "--snapshot", target_sitename]
            run_or_abort(cmd)
    else:
        print("Continue with processing?")
        query_continue()

    temp_dir = Path(tempfile.mkdtemp(prefix="copy_website_"))
    success = False
    postprocess_skipped = False
    try:
        # ===== 5. Copy database =============================================
        if source_has_database:
            print_line()
            print("Dumping source database", source_database, "...")
            dump_dir = Path(dump_database(params, site_source))
            sql_dir = temp_dir / "database"
            shutil.move(str(dump_dir), str(sql_dir))
            restore_database(params, site_target, str(sql_dir))
        else:
            print("No database to be copied.")

        # ===== 6. Save preserved target files ===============================
        if preserved_target_files:
            print_line()
        saved_dir = temp_dir / "preserved"
        saved_files: list[str] = []
        for rel in preserved_target_files:
            target_path = target_folder / rel
            if not target_path.exists():
                print("Preserved file missing in target folder, ignored:", rel)
                continue
            if (source_folder / rel).exists():
                print("Preserved file replaces source version:", rel)
            else:
                print("Preserved file missing in source folder, will be added:", rel)
            backup_path = saved_dir / rel
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            if target_path.is_dir() and not target_path.is_symlink():
                shutil.copytree(target_path, backup_path, symlinks=True)
            else:
                shutil.copy2(target_path, backup_path, follow_symlinks=False)
            saved_files.append(rel)

        # ===== 7. Mirror source folder, restore preserved files =============
        print_line()
        mirror_directory(source_folder, target_folder)
        for rel in saved_files:
            backup_path = saved_dir / rel
            target_path = target_folder / rel
            if target_path.exists() or target_path.is_symlink():
                _remove_path(target_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if backup_path.is_dir() and not backup_path.is_symlink():
                shutil.copytree(backup_path, target_path, symlinks=True)
            else:
                shutil.copy2(backup_path, target_path, follow_symlinks=False)
            print("Restored preserved file:", rel)

        # ===== 8. Adjust permissions ========================================
        print_line()
        if site_target.owner == "default":
            www_user = params.get("wwwusergroup")
        elif ":" in site_target.owner:
            www_user = site_target.owner
        else:
            www_user = site_target.owner + ":" + site_target.owner
        if www_user != NONE:
            run_or_abort(["chown", "-R", www_user, str(target_folder)])
        if params.get("wwwbanothers") == "true":
            run_or_abort(["chmod", "-R", "o-rwx", str(target_folder)])

        # ===== 9. Check and adjust DB credentials of CMS ===================
        opt = dbaccess.Options(adjust=True)
        config_ok = dbaccess.test_or_adjust_cms_config(params, site_target, opt)
        if source_has_database and not config_ok:
            print("==> WARNING: DB credentials of the CMS config file could not be",
                  "verified or adjusted!")

        # ===== 10. Optional WordPress postprocessing =========================
        if do_postprocess:
            print_line()
            print("Checking database of wp-config.php before postprocessing ...")
            if not is_wp_config_on_target_db(site_target, target_folder):
                postprocess_skipped = True
        if do_postprocess and not postprocess_skipped:
            wp_cli_prefix = ""
            if site_target.owner != "default":
                wp_cli_prefix = "sudo -u " + site_target.owner.split(":")[0] + " "
            for wp_command in wp_cli_postprocess:
                command = wp_cli_prefix + wp_command
                print_line("-")
                print(textwrap.fill(command, utils.WRAP_LENGTH))
                print_line("-")
                # shell needed because the commands contain quoted arguments
                result = subprocess.run(command, shell=True, cwd=target_folder)
                if result.returncode != 0:
                    abort("WP-CLI command failed:", command)
        success = True

    finally:
        # ===== 11. Remove temp dir ==========================================
        if success:
            rmtree_force(temp_dir)
        else:
            print("Temporary folder kept for inspection:", temp_dir)

    print_line()
    if files_to_be_checked:
        print("Warning! These files may still cause the website to malfunction:")
        for file in files_to_be_checked:
            print(f"-> {file}")
        print("Look there for URLs or file paths and edit them if necessary.")
    if postprocess_skipped:
        print_line()
        print("==> WARNING: WP-CLI postprocessing was NOT executed, because the")
        print("    wp-config.php of the target does not use the target database",
              target_database + ".")
        print("    Fix wp-config.php, then run these commands manually in", target_folder)
        for wp_command in wp_cli_postprocess:
            print(f"-> {wp_command}")
    print("...", source_siteName, "copied to", target_sitename, "complete.")


if __name__ == "__main__":
    main()
