#!/bin/bash

# The script must be run as root
if [ "$EUID" -ne 0 ]; then
  echo "(X) Please run this script using sudo!"
  exit 1
fi

# Help message if too few parameters have been passed
if [ "$#" -ne 5 ]; then
  echo "-------------------------------------------------------------------------------------------"
  echo "Usage: $0 <WEB_USER> <PHP_REL> <POOL_NAME> <DOCROOT> <VHOST_PATH>"
  echo "Example: $0 web-scitemp 8.4 scitemp /var/www/scitemp /etc/apache2/sites-available/scitemp.conf"
  echo "-------------------------------------------------------------------------------------------"
  echo "<WEB_USER>: The new user under which the PHP pool runs."
  echo "<PHP_REL>: PHP release"
  echo "<POOL_NAME>: Name of the pool"
  echo "<DOCROOT>: Root of the vhost webfiles"
  echo "<VHOST_PATH>: Path to the vhost config file"
  echo "-------------------------------------------------------------------------------------------"
  echo "Create a new PHP-FPM pool. Use this pool to isolate an Apache vhost."
  echo "- Set up <WEB_USER> if it does not already exist."
  echo "- Create the pool's temporary directory /var/lib/php/tmp/<POOL_NAME> (outside <DOCROOT>)"
  echo "  via systemd-tmpfiles, configured in /etc/tmpfiles.d/php-pool-<POOL_NAME>.conf"
  echo "  (owner <WEB_USER>, mode 0700, entries older than 10 days are cleaned up)."
  echo "- Create a new PHP pool called <POOL_NAME> for PHP version <PHP_REL> using the user <WEB_USER>."
  echo "- Adapt the specified vhost configuration to the new PHP pool."
  echo "- Test the PHP-FPM configuration and restart the PHP-FPM release <PHP_REL>."
  echo "- Assign the the web file permissions under <DOCROOT> to the user <WEB_USER>."
  echo "- Restart Apache."
  echo "-------------------------------------------------------------------------------------------"
  exit 1
fi

# Assign parameters to variables
WEB_USER="$1"
PHP_REL="$2"
POOL_NAME="$3"
DOCROOT="$4"
VHOST="$5"
POOL_TMP="/var/lib/php/tmp/$POOL_NAME"
TMPFILES_CONF="/etc/tmpfiles.d/php-pool-$POOL_NAME.conf"

# Validate the pool name before anything is changed (it is used in paths and config files)
if [[ ! "$POOL_NAME" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo "(X) Error: Invalid pool name '$POOL_NAME'. Only letters, digits, '_' and '-' are allowed."
  exit 1
fi

echo "=== Start the vHost and PHP-FPM configuration ==="
echo "User:      $WEB_USER"
echo "PHP-Rel:   $PHP_REL"
echo "Pool:      $POOL_NAME"
echo "Docroot:   $DOCROOT"
echo "vHost-File:$VHOST"
echo "Pool-Tmp:  $POOL_TMP"
echo "Tmpfiles:  $TMPFILES_CONF"
echo "================================================="


# 1. Create user $WEB_USER
echo "-> Create system user and group ..."
if id "$WEB_USER" &>/dev/null; then
    echo "(i) User $WEB_USER already exists. Skip creation."
else
    adduser --system --group --disabled-login --shell /bin/false "$WEB_USER"
fi

echo "-> Add www-data to the $WEB_USER group ..."
usermod -aG "$WEB_USER" www-data


# 1b. Create the pool's temporary directory via systemd-tmpfiles
echo "-> Generate tmpfiles configuration under $TMPFILES_CONF ..."
TMPFILES_RULE="d $POOL_TMP 0700 $WEB_USER $WEB_USER 10d"

if [ -e "$TMPFILES_CONF" ]; then
    if [ "$(cat "$TMPFILES_CONF")" = "$TMPFILES_RULE" ]; then
        echo "(i) $TMPFILES_CONF already exists with identical content. Skip creation."
    else
        echo "(X) Error: $TMPFILES_CONF already exists with different content!"
        echo "--- Existing content ---"
        cat "$TMPFILES_CONF"
        echo "--- Expected content ---"
        echo "$TMPFILES_RULE"
        echo "------------------------"
        echo "Nothing has been overwritten. Please check the file manually."
        exit 1
    fi
else
    echo "$TMPFILES_RULE" > "$TMPFILES_CONF"
fi

echo "-> Create temporary directory $POOL_TMP ..."
if ! systemd-tmpfiles --create "$TMPFILES_CONF"; then
    echo "(X) Error: systemd-tmpfiles could not process $TMPFILES_CONF!"
    exit 1
fi

if [ ! -d "$POOL_TMP" ]; then
    echo "(X) Error: The temporary directory $POOL_TMP does not exist!"
    exit 1
fi
TMP_OWNER="$(stat -c '%U' "$POOL_TMP")"
TMP_MODE="$(stat -c '%a' "$POOL_TMP")"
if [ "$TMP_OWNER" != "$WEB_USER" ] || [ "$TMP_MODE" != "700" ]; then
    echo "(X) Error: $POOL_TMP has owner '$TMP_OWNER' and mode '$TMP_MODE' (expected '$WEB_USER' and '700')!"
    exit 1
fi
echo "(ok) Temporary directory ready:"
ls -ld "$POOL_TMP"


# 2. Create a pool configuration
POOL_CONF="/etc/php/$PHP_REL/fpm/pool.d/$POOL_NAME.conf"
echo "-> Generate pool configuration under $POOL_CONF ..."

# Check whether the directory exists at all (if that version of PHP is not installed)
if [ ! -d "/etc/php/$PHP_REL/fpm/pool.d" ]; then
    echo "(X) Error: The directory /etc/php/$PHP_REL/fpm/pool.d does not exist!"
    echo "Is PHP $PHP_REL installed?"
    exit 1
fi

# /tmp intentionally stays in open_basedir because Joomla checks /tmp hard-coded.
cat <<EOF > "$POOL_CONF"
[$POOL_NAME]
user = $WEB_USER
group = $WEB_USER
listen = /run/php/php$PHP_REL-fpm-$POOL_NAME.sock
listen.owner = www-data
listen.group = www-data
listen.mode = 0660
php_admin_value[open_basedir] = $DOCROOT:$POOL_TMP:/tmp
php_admin_value[upload_tmp_dir] = $POOL_TMP
php_admin_value[sys_temp_dir] = $POOL_TMP
pm = dynamic
pm.max_children = 5
pm.start_servers = 2
pm.min_spare_servers = 1
pm.max_spare_servers = 3
EOF


# 3. Customise the vhost configuration
if [ ! -f "$VHOST" ]; then
    echo "(X) Error: The vHost file $VHOST could not be found!"
    exit 1
fi

echo "-> Adjust SetHandler in $VHOST ..."
# Safely replaces the entire line containing "SetHandler" with the new definition.
# We use "#" as a separator in "sed" because the path contains slashes.
sed -i "s#SetHandler .*#SetHandler \"proxy:unix:/run/php/php$PHP_REL-fpm-$POOL_NAME.sock|fcgi://localhost\"#g" "$VHOST"


# 4. Restart PHP-FPM and check it
echo "-> Test the php$PHP_REL-fpm configuration ..."
if ! "php-fpm$PHP_REL" -t; then
    echo "(X) Error: The php$PHP_REL-fpm configuration is incorrect! PHP-FPM restart aborted."
    exit 1
fi

echo "-> Restart php$PHP_REL-fpm ..."
systemctl restart "php$PHP_REL-fpm"

if [ $? -ne 0 ]; then
    echo "(X) Error: php$PHP_REL-fpm could not be restarted!"
    echo "=== Systemd status ==="
    systemctl status "php$PHP_REL-fpm.service" --no-pager
    exit 1
fi

# Check whether the socket has been created successfully
SOCKET_PATH="/run/php/php$PHP_REL-fpm-$POOL_NAME.sock"
if [ -S "$SOCKET_PATH" ]; then
    echo "(ok) PHP-FPM socket created successfully:"
    ls -la "$SOCKET_PATH"
else
    echo "(X) Error: The socket file $SOCKET_PATH could not be found on the file system!"
    exit 1
fi


# 5. Adjust web directory permissions
if [ ! -d "$DOCROOT" ]; then
    echo "-> The $DOCROOT directory does not exist. Creating it ..."
    mkdir -p "$DOCROOT"
fi

echo "-> Adjust file permissions ..."
chown -R "$WEB_USER:$WEB_USER" "$DOCROOT"
# Set the folder permissions to 750 (owner has full access, Apache/group has read and access permissions)
find "$DOCROOT" -type d -exec chmod 750 {} +
# Set file permissions to 640 (owner has write access, Apache/group has read access)
find "$DOCROOT" -type f -exec chmod 640 {} +


# 6. Restart the web server
echo "-> Restart Apache ..."
apache2ctl configtest
if [ $? -ne 0 ]; then
    echo "(X) Error: The Apache configuration is incorrect! Apache restart aborted."
    exit 1
fi

apache2ctl restart
echo "=> Done! The virtual host and PHP pool have been successfully set up."
