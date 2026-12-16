import json, logging, re, shutil
from typing import Any
import urllib.request
from pathlib import Path
import zipfile
import mu.constants as const
import mu.utils as utils
from mu.dataclasses import Release
from mu.globals import update_data

_HTTP_HEADERS = {"User-Agent": "mediawiki-updater", "Accept": "application/vnd.github+json"}


def _fetch_json(url: str) -> dict[str, Any] | list[Any]:
    """Download a URL and decode it as JSON."""
    request = urllib.request.Request(url, headers=_HTTP_HEADERS)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _version_tuple(text: str) -> tuple[int, int, int]:
    """Convert '1.43', '1.43.0' or '1.43.0-alpha' into a comparable tuple."""
    numbers = [int(n) for n in re.findall(r"\d+", text)[:3]]
    numbers += [0] * (3 - len(numbers))
    return (numbers[0], numbers[1], numbers[2])


def _satisfies(release: Release, constraint: str) -> bool:
    """
    Check a MediaWiki version against a constraint from skin.json,
    e.g. '>= 1.43.0', '>= 1.43 < 1.47' or '>= 1.39 || >= 1.43'.
    Comparators separated by spaces or commas must all match (AND),
    alternatives separated by '||' are ORed.
    """
    version = (release.main, release.major, release.minor)
    for alternative in constraint.split("||"):
        comparators = re.findall(r"(>=|<=|>|<|==|=|\^|~)?\s*v?(\d+(?:\.\d+){0,2})", alternative)
        if not comparators:
            continue
        ok = True
        for op, ver_text in comparators:
            target = _version_tuple(ver_text)
            if op in ("", "=", "=="):
                ok = version[:ver_text.count(".") + 1] == target[:ver_text.count(".") + 1]
            elif op == ">=":
                ok = version >= target
            elif op == ">":
                ok = version > target
            elif op == "<=":
                ok = version <= target
            elif op == "<":
                ok = version < target
            elif op == "^":
                ok = version >= target and version[0] == target[0]
            elif op == "~":
                ok = version >= target and version[:2] == target[:2]
            if not ok:
                break
        if ok:
            return True
    return False


def find_citizen_archive_url(release: Release) -> str | None:
    """
    Return the zip URL of the newest Citizen release whose skin.json
    declares compatibility with the given MediaWiki release.
    Drafts and pre-releases are skipped. Returns None if nothing fits.
    """
    releases = _fetch_json(const.URL_CITIZEN_RELEASES)
    assert isinstance(releases, list)
    for rel in releases:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        tag: str = rel["tag_name"]
        try:
            skin_json = _fetch_json(const.URL_CITIZEN_SKIN_JSON.format(ref=tag))
        except Exception as exc:
            logging.warning(f"Citizen {tag}: cannot read skin.json ({exc}), skipped")
            continue
        assert isinstance(skin_json, dict)
        constraint: str = skin_json.get("requires", {}).get("MediaWiki", "")
        if not constraint:
            logging.warning(f"Citizen {tag}: no MediaWiki requirement declared, skipped")
            continue
        if _satisfies(release, constraint):
            logging.info(f"Citizen {tag} requires MediaWiki {constraint}: compatible with {release}")
            return const.URL_CITIZEN_TAG_ARCHIVE.format(tag=tag)
        logging.info(f"Citizen {tag} requires MediaWiki {constraint}: not compatible with {release}")
    return None

def fetch_missing_skins(missing_skins: list[str]) -> None:
    """
    Docstring for fetch_missing_skins
    
    :param missing_skins: names of missing skins in new Mediawiki release
    :type missing_skins: list[str]

    Only skin Citizen is treated. The zip archive of its newest release that is
    compatible with the new Mediawiki release is downloaded and extracted.
    The skin is then moved to the folder of the new Mediawiki release.
    """
    if not missing_skins:
        return
    logging.info(const.SHORT_LINE + f" fetch_missing_skins: {len(missing_skins)}")
    for skin in missing_skins:
        logging.info(const.THIN_LINE)
        logging.info(f"Processing skin: {skin}")
        if skin == const.CITIZEN_NAME:
            logging.info(f"Special handling for {skin} skin")
            # download the archive into the mediawiki major release folder
            archive_path = update_data.release_basefolder() / const.ARCHIVE_CITIZEN_SKIN
            archive_url = find_citizen_archive_url(update_data.release_new)
            if archive_url is None:
                logging.warning(f"No Citizen release compatible with Mediawiki {update_data.release_new} found.")
                continue
            logging.info(f"Downloading from {archive_url}")
            logging.info(f"To: {archive_path}")
            urllib.request.urlretrieve(archive_url, archive_path)
            if not archive_path.is_file():
                logging.warning(f"Failed to download Citizen skin archive.")
                continue
            
            root: str = utils.get_zip_root_folder(str(archive_path))
            logging.info(f"Root folder in zip: {root}")
            extraction_folder: Path = update_data.release_basefolder() / root
            utils.remtree(extraction_folder)
            skin_folder = update_data.release_basefolder() / const.CITIZEN_NAME
            utils.remtree(skin_folder)
            
            # may raise a BadZipFile exception
            with zipfile.ZipFile(archive_path, "r") as zf:
                zf.extractall(path=str(update_data.release_basefolder()))
            if not extraction_folder.is_dir():
                logging.warning(f"Extraction failed, root folder missing: {root}")
                continue
            logging.info(f"Archive extracted")

            # rename the extracted folder to 'Citizen'
            skin_folder = update_data.release_basefolder() / const.CITIZEN_NAME
            extraction_folder.rename(skin_folder)
            logging.info(f"Skin folder renamed to: {const.CITIZEN_NAME}")

            # copy the skin folder into the new mediawiki installation
            target_folder = update_data.mw_folder_new / "skins" / skin
            logging.info(f"Move to: {target_folder}")
            utils.remtree(target_folder)
            shutil.move(skin_folder, target_folder)
            if target_folder.is_dir():
                logging.info(f"Skin {skin} installed into new Mediawiki installation.")
            else:
                utils.error_exit(f"Failed to move skin {skin} to target folder.")
        else:
            logging.warning(f"No special handling for skin: {skin}, skipping.")
            continue

    logging.info(const.LONG_LINE)
