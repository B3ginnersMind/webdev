import os, datetime, platform, tarfile, tempfile
import wm.utils as u
import wm.dbutils as db
import wm.timeutils as t
from wm.websites import WebSiteData
from wm.config import Parameters

BAN_OTHERS_RECURSIVE = "chmod -R o-rwx "
BAN_OTHERS_SINGLE = "chmod o-rwx "

def get_archive_dir(params : Parameters, timestamp: str, altdir: str = 'none') -> str:
    logdir = params.get('logdir')
    u.ensure_dir(logdir)
    archiveDir = 'none'
    if t.isSnapshot(timestamp):
        if altdir != 'none':
            archiveDir = altdir
            u.is_dir_or_abort(archiveDir)
        else:
            archiveDir = params.get('snapshotdir')
            u.ensure_dir(archiveDir)
    else:
        archiveDir = params.get('sitedumpdir')
        u.ensure_dir(archiveDir)
    return archiveDir

def dumpwebsite(p : Parameters, d : WebSiteData):
    if d.save != "1":
        u.print_line()
        print(d.siteName, 'skipped due to column "save"')
        return
    dailydump = True
    backup(p, d, dailydump)

def backup(params : Parameters, site : WebSiteData, dailydump : bool, altdir: str = "none"):
    """
    Arguments:
      params:     Parameters object with general settings
      data:       WebSiteData object containing the website data
      dailydump:  True - daily dump, False - timed snapshot
      altdir:     If entered, alternative target directory
    """
    timer = t.TimerElapsed()
    
    # Current weekday time stamp wd0 ... wd6
    weekday = t.get_weekday()
    # year-month-day_hour-min
    time = t.get_time_tag()
    tag = time
    if dailydump:
        tag = weekday

    # Define directories:
    wwwRoot = params.get('wwwroot')               # web files' root directory
    remoteLocation = params.get('remotelocation') # remote backup location
    pushToRemote = params.get('remotebackups')    # push backups to remote location?
    wwwDir = wwwRoot + '/' + site.wwwSubdir       # website files' directory
    backupDir = get_archive_dir(params, tag, altdir) # backup archive target dir

    # Database and archive files
    zipArchive = site.siteName + '.' + tag + '.tar.gz'
    zipPath = backupDir + '/' + zipArchive

    # Will a longterm backup be created?
    longtermZipArchive = 'none'
    if dailydump:
        longtermZipArchive = get_longterm_archive(zipPath, site.siteName)
    # Will a backup be pushed to a remote location?
    usedRemoteLocation = 'none'
    onlyRemote = 'false'  # keep only the remote backup?
    if remoteLocation != 'none' and pushToRemote == 'true':
        usedRemoteLocation = remoteLocation
        onlyRemote = params.get('onlyremote')         

    u.print_line()
    print('Script started:       ', t.get_current_time())
    print('Time tag:             ', tag)
    print('Save website:         ', site.siteName)
    print('Webpage directory:    ', wwwDir)
    print('Included database:    ', site.dbName)
    print('Backup directory:     ', backupDir)
    print('Gzip archive written: ', zipArchive)
    print('Remote backup path:   ', usedRemoteLocation)
    print('Only remote backup:   ', onlyRemote)
    print('Longterm archive:     ', longtermZipArchive)
    
    # ========== Check that www directory exists ===================
    u.is_dir_or_abort(wwwDir)

    # ========== If there is a database, create SQL dump ===================
    tempSqlDumpDir = dump_database(params, site, backupDir)

    # ========== Create tar.gz archive ===================
    # rename archive as longterm archive if applicable
    longtermArchivePath = 'none'
    if longtermZipArchive != 'none':
        longtermArchivePath = backupDir + '/' + longtermZipArchive
        print('Replacing:', zipPath, longtermArchivePath)
        os.replace(zipPath, longtermArchivePath)

    # Open gz archive to be written, add webfiles and add SQL dump.
    with tarfile.open(zipPath, "w:gz", compresslevel=5, dereference=True) as tar:
        tar.add(wwwDir, arcname="www")
        if site.dbName != 'none':
            tar.add(tempSqlDumpDir, arcname="database")
        if os.path.isdir(tempSqlDumpDir):
            u.delete_dir(tempSqlDumpDir)
    timer.show_elapsed('Tarfile time elapsed')

    if os.path.exists(zipPath):
        if params.get('wwwbanothers') == 'true':
           u.RUNNER.do(BAN_OTHERS_SINGLE + zipPath)
        print('Gzip archive written: ', zipPath)
    else:
        u.abort('Gzip archive missing: ', zipPath)

    logFile = params.get('logdir') + '/' + site.siteName + '.txt'

    # Never log daily bulk backups, log only for snapshots:
    def appendLog(msg: str, comment: str=''):
        if params.get('querylogmsg') == 'false':
            comment = 'automatic mode'
        if not dailydump:
            u.append_logfile(logFile, msg, comment)

    appendLog(tag + ' saved: ')
    scp = params.get('scp')
    if usedRemoteLocation != 'none':
        print('Upload:               ', zipArchive)
        print('Upload started:       ', t.get_current_time())
        u.RUNNER.do(scp + ' -p ' + zipPath + ' ' + remoteLocation + '/' + zipArchive)
        if longtermArchivePath != 'none':
            print('Upload:               ', longtermZipArchive)
            print('Upload started:       ', t.get_current_time())
            u.RUNNER.do(scp + ' -p ' + longtermArchivePath + ' ' 
                        + remoteLocation + '/' + longtermZipArchive)
        appendLog(tag + ' pushed: ', 'to '+ remoteLocation)
        if onlyRemote == 'true':
           print('Remove local backup:  ', zipPath)
           u.RUNNER.do('rm ' + zipPath)
           appendLog(tag + ' tidied: ', 'local archive has been removed')

    timer.show_total_elapsed('Backup time elapsed')
    print('Finished:             ', t.get_current_time())


def dump_database(params : Parameters, site : WebSiteData, backupDir : str) -> str:
    """
    Dump the database (if there is one) to a temp directory inside the backup directory.
    Returns the path to the temp directory with the SQL file or 'none'. 
    """
    tempDir = 'none'
    if site.dbName != 'none':
        # ========== Create SQL dump ===================
        # Create a temporary folder in the backup directory
        tempDir = tempfile.mkdtemp(prefix="wm_backup_")
        # Used Linux shell commands. Full path due to cron usage.
        mySqldump = params.get('sqldump')
        mySqldumpOptions = params.get('sqldumpoptions')
        # A global transaction identifier (GTID) for the SQL dump is not necessary.
        sqlFile = site.siteName  + '.sql'
        defaults_file, db_credential = db.get_db_defaults_file(params, site)
        sqlFilePath = tempDir + '/' + sqlFile
        sqlDumpCommand = (mySqldump + db_credential + ' -h ' + site.host + ' '
                        + mySqldumpOptions + ' ' + site.dbName + ' > ' + sqlFilePath)
        # Note: On Linux start a new shell to be able to redirect as root user!
        # sh -c "command > file"
        if platform.system() != 'Windows':
            sqlDumpCommand = ('sh -c "' + sqlDumpCommand + '"')
        u.RUNNER.do(sqlDumpCommand)
        os.remove(defaults_file)
        if not os.path.exists(sqlFilePath):
            u.abort(sqlFilePath + ' does not exist')
    return tempDir

def get_longterm_archive(zipPath: str, siteName: str) -> str:
    """
    Will a long-term backup archive be saved? If yes, the oldest
    daily archive will be renamed instead of overwritten. Each month
    the following will be saved: At the 8th, the archive of the 1st
    is renamed as monthly backup. At the 15th and the 23rd, the archives
    of the 8th and the 16th are saved as (roughly) weekly backups.
    At the 1st, the archive between the 22th and the 25th of the previous
    month is saved as a further (roughly) weekly backup. The exact date 
    depends on the number of days of the previous month.
    There will be at most 12 monthly backups and 3 'weekly' backups.
    The oldest of these archives will be cyclically overwritten.
    """
    # Is there already an 8 days old archive?
    if not os.path.exists(zipPath):
        return 'none'
    d = datetime.datetime.now()
    monthTag = 'm' + d.strftime("%m")
    day = d.strftime("%d")
    switcher = {
        '08': monthTag,
        '15': 'w1',
        '23': 'w2',
        '01': 'w3',
    }
    newTag = switcher.get(day, 'none')
    if newTag != 'none':
        return siteName + '.' + newTag + '.tar.gz'
    return 'none'

def remote_upload(zipArchive: str, 
                  longtermZipArchive: str, 
                  backupDir: str, 
                  scp: str, 
                  remoteLocation: str):
    """
    Save to remote host if configured.
    """
    print('Upload:               ', zipArchive)
    print('Upload started:       ', t.get_current_time())
    zipPath = backupDir + '/' + zipArchive
    scpCommand = (scp + ' -p ' + zipPath + ' ' 
                  + remoteLocation + '/' + zipArchive)
    u.RUNNER.do(scpCommand)
    if longtermZipArchive == 'none':
      return
    print('Upload:               ', longtermZipArchive)
    print('Upload started:       ', t.get_current_time())
    scpCommand = (scp + ' -p ' + backupDir + '/' + longtermZipArchive
                  + ' ' + remoteLocation + '/' + longtermZipArchive)
    u.RUNNER.do(scpCommand)
    return
