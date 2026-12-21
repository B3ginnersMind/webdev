import copy, os, re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Union
from wm.utils import print_line
from wm.config import Parameters
import wm.dbutils as db
import wm.utils as u
from wm.websites import WebSiteData
VERSION: str = '1.2.0'

# Supported CMS types and their corresponding database credential definitions.
#--------------------------------------------------------------------------------------------
# Joomla configuration.php    | WordPress wp-config.php         | Mediawiki LocalSettings.php
#--------------------------------------------------------------------------------------------
# public $db = 'XXX';         | define('DB_NAME', 'XXX');       | $wgDBname = "XXX";
# public $user = 'XXX';       | define('DB_USER', 'XXX');       | $wgDBuser = "XXX";
# public $password = 'XXX';   | define('DB_PASSWORD', 'XXX');   | $wgDBpassword = "XXX";
# public $host = 'localhost'; | define('DB_HOST', 'localhost'); | $wgDBserver = "localhost";

@dataclass
class Options:
    adjust: bool = False
    verbose: int = 1
    dbverbose: str = "quiet"

@dataclass
class DatabaseAccess:
    userExists: bool = False
    dbAccessible: bool = False

@dataclass
class MyCmsDataBase:
    """Gemeinsame Basisklasse, die alle Funktionen bereitstellt."""

    def db_values(self) -> list[str]:
        return [str(value) for name, value in self.__dict__.items() 
                if name.startswith('db')]

    def show_values(self) -> None:
        values = ""
        for value in self.__dict__.values():
            values += " - " + value
        print(values)

    def show(self, info: str = "") -> None:
        print("------- MyData contents --------------", info)
        for name, value in self.__dict__.items():
            print(f"{name}: {value}")
        print("--------------------------------------")

@dataclass
class Joomla(MyCmsDataBase):
    cms: str = "Joomla"
    config: str = "configuration.php"
    dbname: str = "$db"
    dbuser: str = "$user"
    dbpass: str = "$password"
    dbhost: str = "$host"

@dataclass
class Wordpress(MyCmsDataBase):
    cms: str = "Wordpress"
    config: str = "wp-config.php"
    dbname: str = "DB_NAME"
    dbuser: str = "DB_USER"
    dbpass: str = "DB_PASSWORD"
    dbhost: str = "DB_HOST"

@dataclass
class Mediawiki(MyCmsDataBase):
    cms: str = "Mediawiki"
    config: str = "LocalSettings.php"
    dbname: str = "$wgDBname"
    dbuser: str = "$wgDBuser"
    dbpass: str = "$wgDBpassword"
    dbhost: str = "$wgDBserver"

JOOMLA = Joomla()
WORDPRESS = Wordpress()
MEDIAWIKI = Mediawiki()

@dataclass
class DbVar2Data:
    dbName: tuple[str, str] = ("", "")
    dbUser: tuple[str, str] = ("", "")
    dbPassWord: tuple[str, str] = ("", "")
    host: tuple[str, str] = ("", "")
    
    def show(self, msg: str = "") -> None:
        if msg:
            print(f"------ DbVar2Data: {msg} -------")
        for f in fields(self):
            name = f.name
            tpl = getattr(self, name)
            print(f"Feld '{name}' hat das Tupel: {tpl}")
        if msg:
            line = "-" * (len(msg) + 27)
            print(line)

# CMS types. 'static' means there is no CMS.
CMS_LIST = ['joomla', 'wordpress', 'mediawiki', 'static']
# Dictionary which contains CMS-specific dataclasses.
CMS_DICT : dict[str, Union[Joomla, Wordpress, Mediawiki]] =  {
    "joomla"   : JOOMLA, 
    "wordpress": WORDPRESS,
    "mediawiki": MEDIAWIKI
    }
NONE = "none"

def get_known_configs() -> list[str]:
    """
    Return the config file names of all supported CMS types.
    """
    return [cms_attribs.config for cms_attribs in CMS_DICT.values()]

def detect_cms_from_comment(site: WebSiteData, quiet: bool = False) -> str:
    """
    Look for a known CMS name in the comment column of the website table.
    The known CMS names are stored in CMS_LIST.
    """
    siteComment = site.comment.lower()
    found = [cms for cms in CMS_LIST if cms in siteComment]
    if len(found) == 0:
        if not quiet:
            print("No known CMS found in website table comment.")
        return NONE
    elif len(found) > 1:
        if not quiet:
            print("Multiple CMS found in website table comment.")
        return NONE
    elif found[0] == 'static':
        if not quiet:
            print("No CMS in website table comment due to 'static'.")
        return NONE
    return found[0]

def detect_cms_from_files(folder: str | Path) -> list[str]:
    """
    Return the names of all CMS whose config file exists in folder.
    Normally the list is empty or contains exactly one CMS.
    """
    return [cms_name for cms_name, cms_attribs in CMS_DICT.items()
            if (Path(folder) / cms_attribs.config).is_file()]

def detect_cms(site: WebSiteData, folder: str | Path) -> str:
    """
    Detect the CMS of a website. The comment of the website table has priority.
    If it names no CMS, the CMS is detected from the config file in folder,
    so that the database credentials are adjusted even without a CMS comment.
    """
    cms_name = detect_cms_from_comment(site)
    if cms_name != NONE:
        return cms_name
    found = detect_cms_from_files(folder)
    if len(found) == 1:
        print(f"CMS '{found[0]}' detected from config file {CMS_DICT[found[0]].config}.")
        return found[0]
    if len(found) > 1:
        print("Multiple CMS config files found:", ", ".join(found))
    return NONE

def get_config_cms(
    params: Parameters, 
    site: WebSiteData
) -> tuple[bool, str, str]:
    """
    Detect CMS type and get the corresponding config file path.
    """
    wwwRoot = params.get('wwwroot')
    wwwDir = wwwRoot + '/' + site.wwwSubdir
    cms_name = detect_cms(site, wwwDir)
    if cms_name == NONE:
        return (False, "No known CMS config detected", NONE)

    cms_attribs = CMS_DICT[cms_name]
    # cms_attribs.show("CMS data for " + cms_name)
    config_path = wwwDir + '/' + cms_attribs.config
    if not os.path.isfile(config_path):
        print(f"==> Website '{site.siteName}': missing CMS config file", config_path)
        return (False, "no config due to missing_file", cms_name)
    print(f"Website '{site.siteName}' config file: {config_path}")
    return (True, config_path, cms_name)

def is_sitedata_copy_compatible(src: WebSiteData, dest: WebSiteData) -> bool:
    """
    Check whether the website table entries of source and destination
    allow copying the source website to the destination website.
    """
    local_or_none = ["localhost", NONE]
    incompatible = (
        src.siteName == dest.siteName
        or src.wwwSubdir == dest.wwwSubdir
        or (src.dbName == NONE and dest.dbName != NONE)
        or (src.dbName != NONE and dest.dbName == NONE)
        or (src.dbName != NONE and dest.dbName != NONE
            and src.dbName == dest.dbName)
        or (src.host == "localhost" and dest.host != "localhost")
        or (src.host == NONE and dest.host != NONE)
        or (src.host not in local_or_none and dest.host in local_or_none)
        or detect_cms_from_comment(src) != detect_cms_from_comment(dest)
    )
    if incompatible:
        print("The website table data on these entries is incompatible:")
        src.show()
        dest.show()
        print("Edit website table first!")
        return False
    return True

def test_dbaccess(
    params: Parameters,
    site: WebSiteData
) -> None:
    _opt = Options(adjust=False)
    if site.dbUser == 'none':
        print(f"==> Website '{site.siteName}' without database. Nothing to test.")
        return
    analyse_database_access(params, site, _opt)
    test_or_adjust_cms_config(params, site, _opt)

def adjust_dbaccess(
    params: Parameters,
    site: WebSiteData
) -> None:
    _opt = Options(adjust=True)
    result: DatabaseAccess = analyse_database_access(params, site, _opt)
    if result.dbAccessible:
        test_or_adjust_cms_config(params, site, _opt)
    else:
        if result.userExists:
            print(f"==> Should the database password of '{site.dbUser}'",
                  "be aligned to the website table password?")
            u.query_continue()
            print(f"Changing password of database user '{site.dbUser}' to '{site.dbPassWord}' ...")
            db.change_dbuser_pw(params, site)
            result: DatabaseAccess = analyse_database_access(params, site, _opt)
            if not result.dbAccessible:
                print("==> Still not accessible! Check the database!")
                _opt.adjust = False
        else:
            print("==> Check the database users!")
            _opt.adjust = False
        test_or_adjust_cms_config(params, site, _opt)
        if not _opt.adjust:
            print("==> Adjustment failed! Further action necessary!")
            quit()

def test_or_adjust_cms_config(
    params: Parameters,
    site: WebSiteData, 
    opt: Options,
) -> bool:
    """"
    Update the database login details in the CMS configuration file.

    This requires that the database can be accessed using the login details stored 
    under 'site'. The database access details in the CMS configuration file may differ
    from those in the website table if the website was restored using a backup 
    containing out-of-date database access details. In this case, it is therefore 
    necessary to update the database access details in the CMS configuration file to 
    match those in the website table. This function takes care of this.
    Returns True if a CMS config file was found and its credentials match the
    website table (after adjustment, if requested), otherwise False.
    """
    print_line()
    print("Running test_or_adjust_cms_config ...")
    if opt.verbose > 1:
        site.show("Treated Website")
    elif opt.verbose == 1:
        print(f"Treating website '{site.siteName}' ...")
    found, config_path, cms_name = get_config_cms(params, site)
    # If the CMS config file is not found or if the CMS is unknown, nothing to adjust.
    if not found:
        print(config_path)
        return False
    if site.dbName == NONE:
        print(f"==> Website '{site.siteName}' has no database in website table,",
              "config file left unchanged.")
        return False

    cms_data = CMS_DICT[cms_name]
    # Set database variables from website table
    db_table_data = DbVar2Data()
    db_table_data.dbName = (cms_data.dbname, site.dbName)
    db_table_data.dbUser = (cms_data.dbuser, site.dbUser)
    db_table_data.dbPassWord = (cms_data.dbpass, site.dbPassWord)
    db_table_data.host = (cms_data.dbhost, site.host)
    return compare_and_adjust_table2config(Path(config_path), db_table_data, opt)[0]

def compare_and_adjust_table2config(
    config_path: Path, 
    db_table_data: DbVar2Data,
    opt: Options
) -> tuple [bool, DbVar2Data]:
    """
    Compare database credentials in the config file with the entries in the website table.
    Report any differences and, optionally, set the config file values to those in the table.
    config_path: Path to the CMS config file.
    db_table_data: Database credentials from the website table.
    opt: Options relating to verbosity and the possible adjustments of the config file.
    """
    print(opt)
    db_config_data = DbVar2Data()
    for f in fields(db_table_data):
        name = f.name
        variable = getattr(db_table_data, name)[0]
        setattr(db_config_data, name, (variable, ""))
    db_config_data_new = copy.deepcopy(db_config_data)
    new_lines: list[str] = []
    # config_text = conf.read_text(encoding="utf-8")
    config_text = config_path.read_text(encoding="utf-8").splitlines(keepends=True)    
    #for line in config_text.splitlines():
    for line in config_text:
        for f in fields(db_table_data):
            name = f.name
            variable = getattr(db_table_data, name)[0]
            value = getattr(db_table_data, name)[1]
            pattern = re.compile(r"(^|['\"\s])" + re.escape(variable) + r"(?=['\"=\s]|$)")
            # Search for the variable in the line, allowing for optional quotes and whitespace
            if bool(pattern.search(line)):
                if opt.verbose > 1:
                    print("==> Matching line", line)
                pattern = re.compile(r"""['"]""" + re.escape(value) + r"""['"]""")
                # Extract the value from the matching line, allowing for optional quotes.
                pattern = r"""(['"])([^'"]*)\1(?=[^'"]*$)"""
                match = re.search(pattern, line)
                if match:
                    found_config_value = match.group(2)
                    if opt.verbose > 1:
                        print(f"Field '{name}' found: Variable '{variable}' = '{found_config_value}'")
                    setattr(db_config_data, name, (variable, found_config_value))
                    if opt.adjust:
                        value_table = str(getattr(db_table_data, name)[1])
                        if value_table != found_config_value:
                            replaced, line = adjust_value(value_table, line)
                            if replaced:
                                setattr(db_config_data_new, name, (variable, value_table))
                            else:
                                setattr(db_config_data_new, name, (variable, found_config_value))
                        else:
                            setattr(db_config_data_new, name, (variable, value_table))
                    else:
                        setattr(db_config_data_new, name, (variable, found_config_value))
        new_lines.append(line)

    if opt.verbose > 2:
        print_line()
        print("".join(new_lines))
        print_line()
    if db_table_data == db_config_data:
        db_config_data.show("Database credentials in config.")
        print("MATCH: Database credentials from website table and config file matched.")
        return (True, db_config_data)
    elif not opt.adjust:
        db_table_data.show("Database credentials in table.")
        db_config_data.show("Database credentials in config.")
        print("==> CONFLICT: Database credentials from website table and config file conflicting.")
        return (False, db_config_data)
    elif db_table_data == db_config_data_new:
        # Write the patched CMS config file.
        config_path.write_text("".join(new_lines), encoding="utf-8")
        db_config_data_new.show("Adjusted database credentials in config.")
        print("ADJUST: Database credentials from website table inserted in config file.")
        return (True, db_config_data_new)
    else:
        db_table_data.show("Database credentials in table.")
        db_config_data.show("Database credentials from old config.")
        db_config_data_new.show("Adjusted database credentials in config.")
        print("==> FAIL: Adjustment of database credentials in config file incomplete or failed.")
        return (False, db_config_data_new)

def adjust_value(
    value_table: str,
    line: str,
) -> tuple[bool, str]:
    pattern = r"""(['"])[^'"]*\1(?=[^'"]*$)"""
    print(f"==> Old line: {line.rstrip()}")
    if re.search(pattern, line):
        new_line = re.sub(
            pattern,
            lambda m: m.group(1) + value_table + m.group(1),
            line,
            count=1
        )
        print(f"==> New line: {new_line.rstrip()}")
        return (True, new_line)
    return (False, line)

def analyse_database_access(
        params: Parameters, 
        site: WebSiteData,   # data from the website table
        opt: Options
        ) -> DatabaseAccess:
    """
    Check whether the database "dbName" of webite "site" is accessible by "dbUser".
    If yes, the database is accessible with the user and pw from the website table.
    """
    if opt.verbose > 1:
        site.show("Website configuration from config file")
    # Check if dbUser exists in the database software?
    if not db.dbuser_exists(params, site, opt.dbverbose):
        print(f"==> User '{site.dbUser}' missing in MYSQL user table")
        return DatabaseAccess(userExists=False)
    # Check whether the database exists and whether dbUser has access to it.
    if not db.is_database_accessible(params, site, opt.dbverbose):
        print(f"==> Database '{site.dbName}' not accessible by user '{site.dbUser}'")
        return DatabaseAccess(userExists=True, dbAccessible=False)
    print(f"Database '{site.dbName}' accessible by user '{site.dbUser}'")
    return DatabaseAccess(userExists=True, dbAccessible=True)
