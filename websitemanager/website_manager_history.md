### Version 1.9.5 (2026-12-21)

- CMS detection improved: if the comment column of the website table names no
  CMS, the CMS is detected from the config file present in the web folder
  (Joomla, WordPress, MediaWiki). Thus the database credentials of the CMS
  config file are adjusted after a restore even without a CMS comment.
- The config file is left unchanged if the website table entry has no database.
- wm/dbaccess.py bumped to version 1.2.0.

### Version 1.9.4 (2026-12-17)

- New CMS compatibility functions in wm/dbaccess.py (CMS detection from the
  website table comment refactored, check whether two website table entries are
  compatible for copying a website). These are used by copy_website.py.
- Unused import removed in backup.py.

### Version 1.9.3 (2026-12-13)

- Refactoring of the database backup and restore functions: The SQL dump
  directory is passed directly, the obsolete Windows special case for the
  mysqldump shell call was removed.

### Version 1.9.2 (2026-12-13)

- The database host is now written into the temporary MySQL defaults file
  instead of being passed with "-h" on the command line.
- The temporary defaults file is created securely with tempfile.mkstemp
  (mode 0600, unique name).
- Database access functions renamed for clarity
  (is_database_accessible, analyse_database_access).

### Version 1.9.1 (2026-12-12)

- Temporary directories for backup and restore are created with
  tempfile.mkdtemp instead of a fixed folder name in the backup directory.
- The temporary SQL dump directory is always removed after backup.
- Log entries for remote push and local tidy-up get automatic comments.
- The script aborts with a clear message when started on Windows.

### Version 1.9.0 (2026-11-19)

- New option -d/--display to show the configuration file and the website table.
- Backups can be pushed to a remote location (new config parameters
  "remotebackups" and "onlyremote"); with onlyremote = true the local
  archive is removed after the upload. Push and tidy-up are logged.
- New config parameter "querylogmsg": if false, no log comment is queried
  (automatic mode, e.g. for cron jobs).
- Database access test and adjustment functions (test_dbaccess,
  adjust_dbaccess) added in wm/dbaccess.py, which is now version 1.1.0.
  They are used by dbaccess_adjustment.py, which can also align the database
  user password to the website table.
- Line editing for input() is enabled centrally via readline.
- Deleting read-only files uses the onexc handler for Python 3.12+.
- Obsolete wm/cms_configs.py removed.

### Version 1.8.0

- After restoration of a CMS (Joomla, Wordpress oder Mediawiki) the database
  credentials are adjusted to the corresponding values in the website table.
  This makes it possible to restore backups with outdated database settings 
  and get them up and running right away.

### Version 1.7.0

- Introduced column "owner" of webfiles for PHP pool isolation.

### Version 1.6.3

- Fixed lineedit on comment input.
- "load_site_from_ftp.py" made compatible to website_manager.
- Comment added that web subdirectory paths are possible.

### Version 1.6.2

- Bugfix for database passwords with special characters.

### Version 1.6.1

- fix for webfolder with symbolic links

### Version 1.6

- Websites without databases may also be saved and recovered.
- No more warnings about passing DB passwords in command line.

### Version 1.5.2

- if runasroot is 'false', restore does not try to create DB or dBuser.

### Version 1.5

- order of columns in website_table.txt may vary.
- Database host column is included in website_table.txt.

### Version 1.4

- website_manager_config.ini file instead of website_manager_params.txt.
  See demo_website_manager_config.ini.
- Module pandas no longer necessary to read ini and website table input.

### Version 1.3

- Added -t option to specify a snapshot timestamp to be used to locate
  the backup archive from which a site is being restored.

### Version 1.2

- Added -c option to overwrite default parameter file
- Added -w option to overwrite default websites table

### Version 1.1

- Treated website may be entered by argument for all modes dealing with a single website.
- An alternative folder path for snapshots may be entered.
- Improved output of available backup archives in the restore mode.
- Improved logfile handling. The logfile folder may be configured.

### Version 1.0

Initial version
