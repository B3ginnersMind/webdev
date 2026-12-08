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
  echo "- Create a new PHP pool called <POOL_NAME> for PHP version <PHP_REL> using the user <WEB_USER>."
  echo "- Adapt the specified vhost configuration to the new PHP pool."
  echo "- Restart the PHP-FPM release <PHP_REL>."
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

echo "=== Start the vHost and PHP-FPM configuration ==="
echo "User:      $WEB_USER"
echo "PHP-Rel:   $PHP_REL"
echo "Pool:      $POOL_NAME"
echo "Docroot:   $DOCROOT"
echo "vHost-File:$VHOST"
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


# 2. Create a pool configuration
POOL_CONF="/etc/php/$PHP_REL/fpm/pool.d/$POOL_NAME.conf"
echo "-> Generate pool configuration under $POOL_CONF ..."

# Check whether the directory exists at all (if that version of PHP is not installed)
if [ ! -d "/etc/php/$PHP_REL/fpm/pool.d" ]; then
    echo "(X) Error: The directory /etc/php/$PHP_REL/fpm/pool.d does not exist!"
    echo "Is PHP $PHP_REL installed?"
    exit 1
fi

cat <<EOF > "$POOL_CONF"
[$POOL_NAME]
user = $WEB_USER
group = $WEB_USER
listen = /run/php/php$PHP_REL-fpm-$POOL_NAME.sock
listen.owner = www-data
listen.group = www-data
listen.mode = 0660
php_admin_value[open_basedir] = $DOCROOT:/tmp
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
