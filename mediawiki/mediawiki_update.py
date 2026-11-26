#!/usr/bin/env python
"""
Update a Mediawiki installation. Also perform the database update.
Input data is taken from a section of an INI config file.
The default INI file is 'mediawiki_update.ini'.
See the template file 'mediawiki_update.txt'. 
"""
__version__ = "2.0.0"
import argparse, logging, os, platform
from pathlib import Path
import mu.utils as utils
import mu.constants as const
from mu.globals import update_data
from mu.mediawiki_fetcher import get_mediawiki_release
from mu.mediawiki_version_detector import detect_mediawiki_version
from mu.missing_folders import get_missing_folders
from mu.extension_fetcher import fetch_missing_extensions
from mu.skin_fetcher import fetch_missing_skins

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.FileHandler("mediawiki_update.log"),
        logging.StreamHandler()
    ]
)

def update(config_path: Path, config_section: str):
    current_sysem =  platform.system()
    # "Linux" may be Ubuntu, Debian, RHEL ...
    if current_sysem != 'Linux':
        if current_sysem in ('FreeBSD', 'OpenBSD'):
            logging.warning(f"Untested operation system type: {current_sysem}")
        else:
            logging.error(f"Unsupported system: {current_sysem}")
            quit()

    if platform.system() != 'Windows' and os.getuid() != 0: # type: ignore
        logging.warning(f"Skript not run as root. Proceed anyway?")
        utils.query_continue()

    utils.read_update_data_config(config_path, config_section)
    update_data.test_input()
    update_data.release_live = detect_mediawiki_version(update_data.mw_folder_live)
    update_data.show()
    update_data.test_before_update()

    logging.info("Files of live website will be updated, as will its database.")
    logging.info("Have you made a backup yet? Procceed with the update?")
    utils.query_continue()

    get_mediawiki_release()
    detected_new_release = detect_mediawiki_version(update_data.mw_folder_new)
    if detected_new_release != update_data.release_new:
        logging.error(
            "Version mismatch: requested %s but got %s",
            update_data.release_new,
            detected_new_release
        )
        utils.error_exit("Version mismatch after download")

    # Do the the maintenance skripts exist? If not: error exit.
    skripts = ["run.php", "checkComposerLockUpToDate.php", "update.php"]
    utils.check_maintenance_scripts(skripts)

    # which extensions are missing in the new code base?
    missing_extensions = get_missing_folders("extensions")
    # which skins are missing in the new code base?
    missing_skins = get_missing_folders("skins")
    # fetch missing components
    fetch_missing_extensions(missing_extensions)
    fetch_missing_skins(missing_skins)

    # import data from the live website
    utils.copy_live_site_data(update_data.mw_folder_live, update_data.mw_folder_new)
    # run chown and chmod for new Mediawiki folder
    utils.chown_chmod_of_dir_tree(update_data.mw_folder_new)
    # utils.fix_permissions_mw_folder_new()

    # do the libraries in vendor/ match composer.json?
    utils.run_checkComposerOk()

    # go live
    utils.exchange_live_new_mw_folder()
    # run database update
    utils.run_php(str(update_data.mw_folder_live) + "/maintenance/run.php update")
    # tidy up the temporary work directory
    utils.clean_work_dir()

def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        # formatter used to preserve the raw doc format
        formatter_class=argparse.RawTextHelpFormatter
        )
    
    p.add_argument("-c", "--config", type=str,
                   help="config file path instead of default './mediawiki_update.ini'")
    p.add_argument("section", type=str, default='none',
                   help="section of the config file to be read")
    p.add_argument("-v", "--version", action='version', 
                   version='%(prog)s version {version}'.format(version=__version__))
    args = p.parse_args()

    ini_file = Path(__file__).parent.resolve() / "mediawiki_update.ini"
    if args.config:
        ini_file = Path(args.config)

    logging.info(const.UNDER_LINE)
    logging.info(const.LONG_LINE)
    logging.info("Starting Mediawiki update")
    update(ini_file, args.section)

if __name__ == "__main__":
    main()
