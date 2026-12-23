# Webdev Package Release 2.4.0

## Installation

Simple Python tools for managing websites. Used with Python 3.11 and 3.12.

### Manual installation

Download a zip file of the latest version from https://github.com/B3ginnersMind/webdev/zipball/main/

Download and unzip this zip file e.g. from a console using curl (use curl.exe in Powershell):

    curl -L -o webdev.zip https://github.com/B3ginnersMind/webdev/zipball/main/
    unzip webdev.zip

Go to the newly created subfolder *B3ginnersMind-webdev-xxxxxx* where xxxxxx is the tag of the downloaded revision. Copy the content to the desired location.

### Script supported installation

This is especially useful if you want to update webdev. Get the download script:

    curl -LJO https://raw.githubusercontent.com/B3ginnersMind/webdev/main/download_webdev.py

This script requires the Python "requests" package to perform the download. 

- Navigate to a folder designated for downloading Webdev.
- Run *download_webdev.py*.
- The archive is then downloaded and unzipped.
- You will be asked whether you want to run the install script.
- If you run the install script, only the python files will be updated.
- This means that the readme and the sample files will not be copied.
- You can run *install_webdev.py* any time when you want to copy the python files again.
- If you allow tidying up, the download archive will be removed and its
  content will be moved to folder ./latest_webdev.

## Folder websitemanager

The tools in this folder share the modules in the subfolder *wm* and,
except for *php_killswitch.py* and *switch_to_maintenance.py*, the two
configuration files of website_manager.py:

- *website_manager_config.ini* with the general settings
  (see *demo_website_manager_config.ini*),
- *website_table.txt* with the data of the managed websites
  (see *demo_website_table.txt*).

Copy and rename the demo files to create your own configuration.
The demo files contain further documentation.
All tools show their help with option -h and their version with -v.

### website_manager.py (version 1.9.5)

Backup and recovery of websites with or without a database, e.g.
WordPress, Joomla, MediaWiki, Drupal or static sites.

- Web files and database dump are saved together in a tar.gz archive.
- Bulk backups and single snapshots are supported.
- Both automatic (cron) and interactive modes are supported.
- Backups may additionally be pushed to a remote location via scp or
  to a mounted storage device. Optionally, only the remote copy is kept.
- A missing database and a missing database user can be created to
  install a new content management system.
- After restoring a Joomla, MediaWiki or WordPress site, the database
  credentials in its CMS config file are adjusted to the values in the
  website table. Thus backups with outdated credentials work right away.
- Actions on single websites are logged per website, optionally with a
  comment.
- The configuration and the website table can be displayed with -d.
- Tested with MySQL 8, MariaDB 10.11 LTS and MariaDB 11.8 LTS.

Supported operations:

- saveall: bulk backup of all sites in the website table
- snapshot: save one website
- replace: recover one website from a backup archive
- replace after snapshot: take a snapshot first, then recover
- prepare database: only prepare the database for a website
  (only possible for localhost and with sudo rights)

Snapshots are time stamped. Bulk backups are kept daily for a week,
weekly for a month, and monthly for a year. They are labeled with
wd#, w# and m#, where # is an integer, wd denotes weekday, w denotes
week and m denotes month. Bulk backups are intended to be run as
nightly cron jobs.

For the release history see *website_manager_history.md*.

### copy_website.py (version 2.1.0)

Duplicate a website on the same server, e.g. to refresh a dev or test
site from the production site.

- Source and target website must be listed in the website table.
- Each copy job is a section of *copy_website.ini*
  (see *demo_copy_website.ini*); another ini file may be given with -c.
- The source database is dumped and imported into the existing target
  database.
- The web files are mirrored with rsync (or in Python if rsync is missing).
- Selected target files, e.g. config files, are preserved.
- Owner and permissions of the target files are adjusted.
- For Joomla, MediaWiki and WordPress the database credentials in the
  CMS config file are checked and adjusted.
- Optional WP-CLI commands (e.g. wp search-replace) are run on the
  target, but only if it really uses the target database.

Usage: `copy_website.py section_name [-c file.ini]`

### dbaccess_adjustment.py (version 1.2.0)

Read, compare and, optionally, adjust the database credentials of CMS
websites. All websites of the website table or only one given site name
are treated.

- Test whether the database credentials in the website table are valid.
- Compare them with the credentials in the CMS config file and report
  differences.
- With option -c/--change:
  + change the password of an existing database user to the value in
    the website table,
  + adjust database name, user, password and host in the CMS config
    file to the values in the website table.
- Supported for Joomla, MediaWiki and WordPress. The CMS is taken from
  the comment column of the website table or, if it is missing there,
  detected from the config file in the web folder.

### load_site_from_ftp.py (version 1.1.0)

Overwrite a local website with a backup archive from a remote server.
This little helper is intended to refresh a local dev installation.

- The archive is downloaded via SFTP into the local snapshot folder and
  restored with website_manager.py.
- A local configuration file of the site may be preserved (--configSaved).
- An older archive may be selected with --timestamp (containing yyyy-mm-dd).
- Requires the Python module paramiko (Ubuntu package python3-paramiko).

### php_killswitch.py (version 1.0.1)

Redirect all PHP-powered websites to a static maintenance page. This may
be advisable in the event of a critical security vulnerability in PHP
for which a patch is pending. Requires root privileges.
Configuration: *php_killswitch_config.ini*
(see *demo_php_killswitch_config.ini*).

- -m/--maintenance:
  + All Apache vhost conf files are backed up to a timestamped folder.
  + All vhosts are checked whether they use PHP.
  + If so, their document root is switched to a folder with static HTML.
  + The Apache web server is then restarted.
- -r/--recover: the vhost confs are restored from the backup folder.

### switch_to_maintenance.py (version 1.0.0)

Switch a single website between its original content and a maintenance
page by renaming its document root folders
(docroot <-> docroot_original / docroot_maintenance).

- The docroots are listed in *switch_to_maintenance_config.ini*
  (see *demo_switch_to_maintenance_config.ini*).
- The website is chosen interactively; each run flips its current state.
- Option -s shows the state of all docroots.
- The URL stays online, so certbot can still renew the certificate.
  A CMS that is no longer maintained is protected from attacks.
- The subfolder *utils* contains a template index.html and .htaccess
  for the maintenance page.

## Other folders

### Folder bash_backup: archive_saver.sh (version 1.3.0)

Bash script that runs on a separate backup server (developed for
FreeBSD 14, also usable on Linux after adjusting the shebang).

- Pull the current daily backup archives from the web server via SFTP.
- Rename their weekday timestamps to the current date.
- Upload them to an external storage device (SFTP port configurable).
- Keep the number of archives per website below a threshold by deleting
  the oldest ones on the storage device.
- Create a listing of all backup archives on the web server.
- Abort before touching the storage device on errors and exit with
  status 1 on any failure.
- Configuration: *archive_saver.conf* (see *demo_archive_saver.conf*)
  or a conf file given as argument.
- *run_archive_saver.sh* is a wrapper for cron usage.

SSH login with keys must be set up for the web server and the storage
device. See also *bash_backup/README.md*.

### Folder certs: test_cert_renewal.sh

Test the renewal of a certificate for a vhost using Certbot.
Streamlines bug fixing. Designed for Ubuntu file paths.

- Create a backup of the Apache2 configuration of a virtual host.
- Allow editing the virtual host configuration (bug fixing step).
- Check the configuration syntax and load the configuration into Apache2.
- Run a Certbot dry run to simulate the certificate renewal.

### Folder certs: parse_certificates.py

Display the Let's Encrypt certificates in a clear format so that those
that need to be renewed soon are at the top.

- Read file *certificates.txt* containing the output of
  "certbot certificates".
- Shorten the content to one line per certificate.
- Sort the lines such that the oldest certificates are on top.
- Print the result to stdout.

### Folder mediawiki: mediawiki_update.py (version 2.1.1)

Update a live MediaWiki installation to a new release, including the
database update script.

- Download and extract the new MediaWiki release in a temporary folder.
- Detect the versions of the live and the new installation.
- Fetch missing extensions and skins; skin Citizen is updated to the
  newest release compatible with the new MediaWiki.
- Preserve the configuration and data of the live site and set proper
  file permissions.
- Check the vendor packages and call composer if necessary.
- Move the new folder to the live website only after its final setup,
  then run the database update script.

The settings are read from a section of an INI file. Without option -c,
*mediawiki_update.ini* in the script folder is used. See
*mediawiki_update.txt* and *mediawiki/README.md* for details.

    mediawiki_update.py mysite                      : read section 'mysite' from default INI file
    mediawiki_update.py mysite -c /path/to/conf.ini : read from INI file /path/to/conf.ini instead

### Folder mediawiki: get_mediawiki.sh

Download and unpack a MediaWiki release into a folder, e.g.
`get_mediawiki.sh 43 5 /var/www/mediawiki` for version 1.43.5.

### Folder vhosts

- *create_vhost.py (version 1.0.0):* Create a new Apache2 vhost with a
  Let's Encrypt certificate and, optionally, a dedicated PHP-FPM pool.
  It checks DNS, HTTP, the HTTPS redirect and PHP step by step and never
  overwrites existing files. Settings are read from *create_vhost.ini*
  (see *demo_create_vhost.ini*).
- *show_vhosts.py (version 1.03):* Print the running virtual hosts of an
  Ubuntu server with Apache2 and the PHP-FPM versions used, truncated
  and formatted for clarity.
- *backup_vhost_confs.sh:* Back up all files in
  /etc/apache2/sites-available to a timestamped tar archive.
- *create_vhost_pool.sh:* Create a PHP-FPM pool with its own user for
  an Apache vhost. The pool gets its own temporary directory
  `/var/lib/php/tmp/<POOL>` (mode 0700, cleaned up after 10 days via
  systemd-tmpfiles) for upload_tmp_dir and sys_temp_dir.
- *update_pools_tmpdir.sh (version 1.0.0):* Give existing PHP-FPM pools
  the same kind of temporary directory as create_vhost_pool.sh does. It
  creates `/etc/tmpfiles.d/php-pool-<POOL>.conf` and the directory, sets
  upload_tmp_dir and sys_temp_dir in the pool file and appends the
  directory to an open_basedir set there.
  - Without options it only shows a diff of the planned changes per pool.
  - --apply makes the changes after a confirmation prompt,
    --pool NAME limits the run to one pool.
  - Pool files are backed up to `/var/backups/php-pools-<TIMESTAMP>/`
    first. If `php-fpm<VERSION> -t` fails, the pool files of that version
    are restored and the service is not reloaded. Only services that
    were running are reloaded.
  - Pools that cannot be changed safely (e.g. several pools in one file,
    chroot, missing user, conflicting settings) are skipped and listed.
  - A second run changes nothing. Global upload_tmp_dir entries in
    php.ini are only reported, to be commented out by hand.
- *show_pool_folders.sh:* Show the pool.d folders of all installed PHP
  versions, /var/lib/php/tmp, /etc/tmpfiles.d and the users that run
  the configured PHP-FPM pools. Option --all-users lists all users of
  the system instead. It also shows which pool serves which vhost in
  /etc/apache2/sites-available (matched via the pool's listen socket)
  and which pools are not used by any vhost. Read-only.

### Folder showdns: show_dns.py (version 1.02)

Query the DNS records of a list of domains and write the results to
text files.

- Requires dnspython 2.x or later.
- *exampleDomains.txt* is a demo domain file.
- *exampleHosts.txt* is a demo file with known hosts.
- Option -ip: Only query IP from A record
- Option -ns 8.8.8.8: optional IP4 address of alternative DNS server
- Option -k otherKnownHosts.txt: optional alternative known hosts file

### Folder websitereporter: website_reporter.py (version 1.7.8)

Generate reports on the virtual hosts installed in the web root
directories. By default the document roots are taken from the Apache
vhost config files.

- Without arguments, only the detected vhost types are listed.
- Detectable types are Joomla, MediaWiki, WordPress, Drupal and static sites.
- Options -j, -m, -w and -d check the sites of the corresponding CMS,
  -u outputs the CMS user lists.
- --check_files reports program source files in upload folders,
  --accept_files accepts them.
- A single document root may be given as argument.
- Settings are read from *website_reporter_config.ini* in the script
  folder; without it the defaults are used
  (see *demo_website_reporter_config.ini*).

### Folder websitereporter: update_wordfence_db.py (version 1.1.2)

Helper script for website_reporter.py. It downloads the Wordfence
vulnerability database in JSON format and converts it into a
memory-optimized SQLite database. website_reporter.py uses it to check
installed WordPress cores, plugins and themes for known CVEs. Settings
are also read from *website_reporter_config.ini*.
