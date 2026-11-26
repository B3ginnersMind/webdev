
import configparser, grp, logging, os, platform, pwd
import shutil, tempfile, zipfile
import mu.constants as const
from mu.globals import update_data
from mu.dataclasses import Release
from subprocess import run
from pathlib import PurePosixPath, Path
temp_work_dir: Path | None = None

def query_continue():
    ch = input('Enter q to abort or other key to continue: ')
    if ch == 'q':
        quit()

def error_exit(reason: str, error_code: str=""):
    logging.error(reason)
    if error_code:
        logging.error(error_code)
    logging.error("Exiting...")
    quit()

def chown_chmod_of_dir_tree(folder: Path) -> None:
    """
    Adjust the permissions for the webfile tree (owner and mode).
    Take the values from the ini file. Owner change skipped without sudo!
    """
    if platform.system() != 'Linux':
        return
    if not folder.is_dir():
        error_exit(f"{folder} is not a directory")
    do_chown = os.getuid() == 0
    logging.info(f"Fix permissions of folder tree: {folder}")

    if not do_chown:
        logging.warning(f"Skipping {folder} owner fix since skript not run as root.")
    else: # Resolve uid and gid
        user = update_data.user_owner
        group = update_data.group_owner
        try:
            uid = pwd.getpwnam(user).pw_uid 
            gid = grp.getgrnam(group).gr_gid
            os.chown(folder, uid, gid)   # root folder
            for p in folder.rglob("*"):  # walk directory tree
                os.chown(p, uid, gid)
        except (PermissionError, KeyError) as e:
            error_exit(f"Cannot set owner {user}:{group} for {folder}", str(e))

    os.chmod(folder, update_data.dir_mode)
    for p in folder.rglob("*"):
        if p.is_dir():
            os.chmod(p, update_data.dir_mode)
        else:
            os.chmod(p, update_data.file_mode)

def create_work_dir() -> Path:
    """
    Create a temp directory that the caller must remove.
    Owner:group and permissions are adjusted according to the input settings.
    Thus requires root privileges unless the owner does not change.
    """
    global temp_work_dir
    if temp_work_dir is not None and temp_work_dir.exists():
        return temp_work_dir
    temp_work_dir = Path(tempfile.mkdtemp(prefix="mw_update_"))
    chown_chmod_of_dir_tree(temp_work_dir)
    return temp_work_dir    

def clean_work_dir() -> None:
    global temp_work_dir
    if temp_work_dir is None:
        return
    if temp_work_dir.exists() and temp_work_dir.name.startswith("mw_update_"):
        shutil.rmtree(temp_work_dir)
    temp_work_dir = None

def read_update_data_config(config_path: Path, section: str = "settings") -> None:
    """
    Read the input data from the ini config file. 
    See mediawiki_update.txt for details of the files's format.
    """
    logging.info(f"Reading configuration from: {config_path}")
    logging.info(f"Configuration section: {section}")
    if not config_path.is_file():
        error_exit(f"Configuration file not found: {config_path}")
    config = configparser.ConfigParser()
    config.read(config_path)
    update_data.mw_folder_live = Path(config.get(section, "mw_folder_live"))
    update_data.mw_basefolder_new = Path(config.get(section, "mw_basefolder_new"))
    update_data.release_new = Release(config.get(section, "release_new"))
    update_data.php_command = config.get(section, "php_command")
    update_data.composer_command = config.get(section, "composer_command", 
                                              fallback="composer")
    update_data.user_owner = config.get(section, "user_owner")
    update_data.group_owner = config.get(section, "group_owner")
    # int(value, 0):
    # Base 0 means "auto-detect the base from the prefix"
    update_data.dir_mode = int(config.get(section, "dir_mode"), 0)
    update_data.file_mode = int(config.get(section, "file_mode"), 0)


def remtree(path: Path) -> None:
    """Recursively remove a directory tree."""
    if path.is_dir():
        logging.warning(f"Removing already existing folder: {path}")
        shutil.rmtree(path)
    elif path.is_file():
        error_exit(f"Expected directory but found file: {path}")

def get_zip_root_folder(zip_path: str) -> str:
    """
    Returns the root directory name of a ZIP file that contains
    exactly one top-level directory tree.
    """
    with zipfile.ZipFile(zip_path, "r") as zf:
        roots: set[str] = set()

        for name in zf.namelist():
            # Ignore empty entries
            if not name.strip():
                continue

            parts = PurePosixPath(name).parts
            if parts:
                roots.add(parts[0])

        if len(roots) != 1:
            error_exit(f"ZIP does not contain exactly one root directory: {roots}")

        return roots.pop()

def copy_live_site_data(src_dir: Path, dst_dir: Path) -> None:
    """
    src_dir is the root folder of the live Mediawiki.
    .htaccess, LocalSettings.php, images and txt files 
    are copied from src_dir to dst_dir if they exist in src_dir.
    Folder tree src_dir/images is copied to dst_dir/images.
    If a folder src_dir/files exists, it is also copied.
    """
    logging.info(const.SHORT_LINE + f" copy_live_site_data:")
    logging.info(f"Source directory: {src_dir}")
    logging.info(f"Destination directory: {dst_dir}")

    COPY_MASK = {
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp",
         ".txt", ".htaccess", ".htpasswd", "LocalSettings.php"
    }
    dst_dir.mkdir(parents=True, exist_ok=True)
    for src_path in src_dir.iterdir():
        if not src_path.is_file():
            continue
        if (
            src_path.suffix.lower() in COPY_MASK or
            src_path.name in COPY_MASK
           ):
            dst_path = dst_dir / src_path.name
            logging.info(f"Copying file: {src_path.name}")
            shutil.copy2(src_path, dst_path)

    src_images_dir = src_dir / "images"
    dst_images_dir = dst_dir / "images"
    remtree(dst_images_dir)
    logging.info(f"Copying images folder from: {src_images_dir}")
    logging.info(f"To: {dst_images_dir}")
    shutil.copytree(src_images_dir, dst_images_dir)

    src_files_dir = src_dir / "files"
    if src_files_dir.is_dir():
        dst_files_dir = dst_dir / "files"
        if dst_files_dir.exists():
            logging.warning(f"{dst_files_dir} already exists!")
            logging.warning(f"{src_files_dir} will not be copied!")
        else:
            logging.info(f"Copying files folder from: {src_files_dir}")
            logging.info(f"To: {dst_files_dir}")
            shutil.copytree(src_files_dir, dst_files_dir)

    logging.info(const.LONG_LINE)

def exchange_live_new_mw_folder():
    """
    Move the live folder to a backup folder.
    Move the new folder to the live folder path.
    """
    logging.info(const.SHORT_LINE + " exchange_live_new_mw_folder:")
    save_base_dir = update_data.mw_basefolder_new / "backup"
    os.makedirs(save_base_dir, exist_ok=True)
    save_dir = save_base_dir / update_data.mw_folder_live.name
    remtree(save_dir)
    logging.info(f"Move: {update_data.mw_folder_live}")
    logging.info(f"To: {save_dir}")
    shutil.move(str(update_data.mw_folder_live), str(save_dir))
    logging.info(f"Move: {update_data.mw_folder_new}")
    logging.info(f"To: {update_data.mw_folder_live}")
    shutil.move(str(update_data.mw_folder_new), str(update_data.mw_folder_live))
    logging.info(const.LONG_LINE)

def check_maintenance_scripts(skripts: list[str]):
    """
    Exit the operation if one of the required PHP scripts in the 
    maintenance folder of the new Mediawiki is missing.
    """
    ok = True
    for script in skripts:
        scriptPath = update_data.mw_folder_new / "maintenance" / script
        if not scriptPath.is_file():
            logging.error(f"{script} missing in maintenance folder.")
            ok = False
    if not ok:
        quit()

def run_php(php_script_call: str, err_exit: bool = True) -> int:
    """
    Run a PHP skript. The PHP interpreter command is taken from the ini file.
    'php_script_call' contains the actual PHP commands.
    If 'err_exit' is False, a non-zero exit code does not cause a program exit;
    the result.returncode is given back instead.
    """
    logging.info(const.SHORT_LINE + " run_php:")
    command: list[str] = [update_data.php_command, *php_script_call.split(" ")]
    logging.info(f"Running command: {' '.join(command)}")
    ret_code = run_subprocess(command)
    if err_exit and ret_code != 0:
        error_exit("php command failed:", error_code=f"(exit code {ret_code})")
    logging.info(const.LONG_LINE)
    return ret_code

# ["update", "--no-dev"])
def run_composer(composer_args: list[str], err_exit: bool = True) -> int:
    logging.info(const.SHORT_LINE + " run_composer:")
    # custom_env = os.environ | {"COMPOSER_ROOT_VERSION": str(update_data.release_new)}
    # root_version = {"COMPOSER_ROOT_VERSION": str(update_data.release_new)}
    root_version = "COMPOSER_ROOT_VERSION=" + str(update_data.release_new)
    comp = update_data.composer_command
    command: list[str] = []
    if os.getuid() == 0:
        command.extend(["sudo", "-u", update_data.user_owner])
    # sudo -u www-data env COMPOSER_ROOT_VERSION=1.43.12 composer --version
    command.extend(["env", root_version])
    command.append(comp)
    command.extend(composer_args)

    cwd = os.getcwd()
    logging.info(f"Go to folder: {update_data.mw_folder_new}")
    os.chdir(update_data.mw_folder_new)
    logging.info(f"Running command: {' '.join(command)}")
    ret_code = run_subprocess(command)
    
    os.chdir(cwd)
    if err_exit and ret_code != 0:
        error_exit("composer failed:", error_code=f"(exit code {ret_code})")
    logging.info(const.LONG_LINE)
    return ret_code

def run_subprocess(command: list[str]) -> int:
    """
    Run a subprocess command and log stdout and stderr. 
    """
    result = run(command, capture_output=True, text=True)
    if result.stdout.strip():
        logging.info("Result:\n\n" + result.stdout.rstrip("\n") + "\n")
    # drop blank (whitespace-only) lines from stderr
    stderr_lines = [line for line in result.stderr.splitlines() if line.strip()]
    if stderr_lines:
        logging.info("Stderr:\n\n" + "\n".join(stderr_lines) + "\n")
    return result.returncode

def run_checkComposerOk():
    run_script = update_data.mw_folder_new / "maintenance" / "run.php"
    ret_code = run_php(f"{run_script} checkComposerLockUpToDate", err_exit=False)
    if ret_code == 0:
        return
    logging.error("Invalid composer configuration encountered!")

    ret_code = run_composer(["update", "--no-dev"], err_exit=True)
    if ret_code == 0:
        return
    error_exit("composer failed:", error_code=f"(exit code {ret_code})")
