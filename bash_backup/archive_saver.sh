#!/usr/local/bin/bash
# Note: This is the FreeBSD shebang! Change it for Linux!
#----------------------------------------------------------------------------
# - Pull current backup archives from a webserver and store them temporarily.
# - Rename their weekday timestamps to the current date.
# - Upload them to another storage device.
# - Keep the number of archives for each website below a threshold
#   by deleting the oldest archives on the storage device.
# - Create a listing of all backup archives currently on the webserver.
# - Tidy up all the temporary data.
#
# Usage without any argument: 
#   archive_saver
# expects input file archive_saver.conf in the same folder.
#   archive_saver /path/to/another.conf
# reads input file another.conf from argument instead.
# Input file format see "demo_archive_saver.conf".
# 
# Prerequisites: On the server on which this script is to be run, SSH login 
# using a private and public key must be set up for the web server and the 
# external storage device.
#
# Script developed for FreeBSD 14
# Note that FreeBSD 14 moved /usr/home to /home as it is in Linux
# Created by Manfred Feodor Koerkel, 2024, July 17
# Slight improvements, 2026, Nov 8
# Introduced configurable port for sftp to the storage device, 2026, Dec 19
# Check sftp exit codes, abort before touching the storage device on errors,
# exit with status 1 on any failure, 2026, Dec 20
#----------------------------------------------------------------------------
version="1.3.0"
doit="true"     # production
#doit="false"   # debugging

# "-": the following is the  fallback value if the argument is missing
# ":": use the fallback also if the argument is existing but empty
# In any case the conf file is assumed as trustworthy, 
# since it should never come from an external source.
# "./" would refer to the current working directory (e.g. $HOME under cron),
# so resolve the directory of this script itself (symlinks included).
scriptDir=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
source "${1:-${scriptDir}/archive_saver.conf}"

# Define further variables
weekday="wd"$(date "+%w")        # current weekday wd0, wd1 ...
fileMask=".*${weekday}.tar.gz"   # regular expression of archives to be saved
tmpFileListing=$(mktemp)         # temporary listing file
tmpDownloadDir=$(mktemp -d)      # temporary archive cache folder
# Abbreviated month (%b) and day of the month (%d) with leading zeros:
monthDay=$(date +"%b %d")        # current month & day, e.g. "Nov 07"
month=$(date +"%b")              # current month , e.g. "Nov"
day=$(date +"%d")                # current day, e.g. "07"
currentDate=$(date +"%Y-%m-%d")  # current YYYY-mm-dd, e.g. "2026-11-07"
timeStart=$(date)                # current time, e.g. "Sat Nov 7 16:44:03 CET 2026"
tmpSftpCommands=""               # sftp batch file for the upload, created later
exitStatus=0                     # set to 1 if a non-fatal error occurred

# Remove all temporary data, also when the script is aborted.
# "trap cleanup EXIT" registers function cleanup as exit handler for the script.
function cleanup {
    cd /
    rm -f "${tmpSftpCommands}" "${tmpFileListing}"
    rm -rf "${tmpDownloadDir}"
}
trap cleanup EXIT

# Report a fatal error and abort. The EXIT trap removes the temporary data.
# $1: error message
function die {
    echo "ERROR: $1" >&2
    echo "archive_saver aborted: $(date)" >&2
    echo "=================================================================="
    exit 1
}

echo "=================================================================="
# Create a listing of files in a folder of a reote host:
# $1: sftp command
# $2: user@host
# $3: remote directory where the files to be listed are
# $4: applied filtering file mask 
# $5: file with resulting list of files
# Returns the exit status of sftp (0 on success).
function write_file_listing {
    # Create a temporary file to save the sftp commands
    # An ls command is applied to reveive a list of files.
    local tmpSftpCommands=$(mktemp)
    echo "cd $3" >> "${tmpSftpCommands}"
    echo "ls -lht" >> "${tmpSftpCommands}"
    echo "bye" >> "${tmpSftpCommands}"
    # Create a temporary file to save the sftp listing output
    local tmpSftpOutput=$(mktemp)
    # Run sftp and execute all the commands from the temporary file
    # In batch mode (-b) sftp aborts at the first failing command
    # (e.g. a non-existing directory) and returns a non-zero exit status.
    local sftpStatus=0
    eval "$1 -b ${tmpSftpCommands} $2" > ${tmpSftpOutput} || sftpStatus=$?
    # Edit the sftp listing output to get a list of files with columns 5-9.
    # Day of month needs a leading 0 for values from 1-9.
    # This is achieved using the format %02d.
    eval grep "$4" ${tmpSftpOutput} | awk '{printf"%7s %s %02d %s %s\n",$5,$6,$7,$8,$9}' > $5
    # remove the temporary files
    rm ${tmpSftpCommands} ${tmpSftpOutput}
    return ${sftpStatus}
}

echo "This is archive_saver ${version}"
echo "Get list of backups from ${userAtWebsrv} in ${websrvDir}"
echo "Look for backups which match ${fileMask}"
write_file_listing "${sftpFromWebsrv}" ${userAtWebsrv} ${websrvDir} ${fileMask} ${tmpFileListing} \
    || die "cannot list ${websrvDir} on ${userAtWebsrv}"

cd ${tmpDownloadDir} || die "cannot change to ${tmpDownloadDir}"
siteList=()         # define indexed array, aka vector
uploadList=()
echo "Download and rename these backups if they are from ${month} ${day}:"
echo "------------------------------------------------------------------"
while read line; do
    # Extract the 5th column containing the file name.
    filename=$(echo ${line} | cut -d " " -f 5)
    if ! ${doit}; then echo "does '${line}' contain '${month}[\t ]+${day}'?"; fi
    regex="${month}[\t ]+${day}"
    # 0 if found, 1 if not found. The if block is executed at 0!
    if [[ ${line} =~ ${regex} ]] ; then
        siteName=$(echo "${filename}" | sed "s/.${weekday}.tar.gz//")
        echo "download: ${siteName}"
        if ${doit}; then
            # Skip this archive if the download failed, but continue with
            # the others. stdin is closed so sftp cannot consume the listing.
            if ! eval ${sftpFromWebsrv} ${userAtWebsrv}:${websrvDir}${filename} ${filename} < /dev/null \
                || [[ ! -s ${filename} ]]; then
                echo "ERROR: download of ${filename} failed, skipped" >&2
                rm -f ${filename}
                exitStatus=1
                continue
            fi
        fi
        siteList+=(${siteName})
        newFilename=$(echo "${filename}" | sed "s/${weekday}/${currentDate}/")
        uploadList+=(${newFilename})
        echo "Rename from ${filename} to ${newFilename}"
        if ${doit}; then mv ${filename} ${newFilename}; fi
    fi
done < ${tmpFileListing}
timeAfterDownload=$(date)

# Get names of already stored archives on external device
fileMask=".*tar.gz"       # regular expression to obtain all archives
echo "------------------------------------------------------------------"
echo "Get list of backups from ${userAtStorage} in ${storageDir}:"
# Abort here: with an empty listing no old archives would be removed and
# an empty listing would be uploaded to the web server.
# Carry our (rc(write_file_listing) == 0) or (rc(die) == 0).
# This means 'die' will be executed only if 'rc(write_file_listing) != 0'
write_file_listing "${sftpToStorage}" ${userAtStorage} ${storageDir} ${fileMask} ${tmpFileListing} \
    || die "cannot list ${storageDir} on ${userAtStorage} (wrong port or path?)"

# The file names are in the 5th column. Sort the file names in 
# descending order so that the oldest backups are at the bottom.
tmp=$(mktemp)
cat ${tmpFileListing} | sort -r -k5,5 > ${tmp}
rm "${tmpFileListing}"
tmpFileListing=${tmp}
if ! ${doit}; then cat ${tmpFileListing}; fi

echo "------------------------------------------------------------------"
echo "Count already uploaded backups and remember the oldest if too many:"
echo "Maximum number of archives per website: ${maxStoredArchives}"
declare -A numberOfGz   # define associative array, aka dict or map
removeList=()
for site in ${siteList[@]}; do
    num=0
    while read line; do
        regex="[\t ]+${site}"
        if [[ ${line} =~ ${regex} ]] ; then
            ((num++))
            if ((num >= maxStoredArchives)); then
                #echo "to be removed: ${line}"
                filename=$(echo ${line} | cut -d " " -f 5)
                removeList+=(${filename})
            fi
        fi
    done < ${tmpFileListing}
    numberOfGz["${site}"]=${num}
    echo "Number of archives for ${site}: ${numberOfGz["${site}"]}"
done

# Create temporary file with the sftp commands to be carried out.
# Remove archives if there are too many and upload the new archives.
echo "------------------------------------------------------------------"
tmpSftpCommands=$(mktemp)
echo "cd ${storageDir}" >> "${tmpSftpCommands}"
echo "Number of backup archives to be removed: ${#removeList[@]}"
for file in ${removeList[@]}; do
    #echo "Remove file ${file}"
    echo "rm ${file}" >> "${tmpSftpCommands}"
done
for file in ${uploadList[@]}; do
    #echo "Upload file ${file}"
    echo "put ${file}" >> "${tmpSftpCommands}"
done
echo "bye" >> "${tmpSftpCommands}"

# Perform the sftp commands on the external storage device.
echo "------------------------------------------------------------------"
cat ${tmpSftpCommands}
echo "------------------------------------------------------------------"
echo "Start the upload:"
if ${doit}; then
    ${sftpToStorage} -b ${tmpSftpCommands} ${userAtStorage} \
        || die "upload to ${userAtStorage}:${storageDir} failed"
fi

# Get an updated filelist from external storage device.
write_file_listing "${sftpToStorage}" ${userAtStorage} ${storageDir} ${fileMask} ${tmpFileListing} \
    || die "cannot list ${storageDir} on ${userAtStorage} after the upload"
listing="${backupListDir}${pullBackupList}"
echo "$(date):" > "${listing}"
echo "daily backups on ${userAtStorage} at ${storageDir}" >> "${listing}"
echo " " >> ${listing}
cat ${tmpFileListing} >> ${listing}

# Upload this listing to web server.
listingTargetLocation="${userAtWebsrv}:${websrvListingDir}${pullBackupList}"
echo "Upload ${pullBackupList} to ${listingTargetLocation}"
if ${doit}; then
    if ! eval "${scpWebsrv} ${listing} ${listingTargetLocation}"; then
        echo "ERROR: upload of ${pullBackupList} failed" >&2
        exitStatus=1
    fi
fi

# The temporary data is removed by the EXIT trap (function cleanup).
echo "Clear temporary caching directory and files"
echo "------------------------------------------------------------------"
echo "Start operation:    ${timeStart}"
echo "Download finished:  ${timeAfterDownload}"
echo "Upload finished:    $(date)"
if ((exitStatus != 0)); then echo "Finished with errors, see ERROR lines above"; fi
echo "=================================================================="
exit ${exitStatus}
