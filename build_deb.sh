#!/bin/bash
# Builds a .deb package for mate-smart-lock

set -e

VERSION="0.1.3"
PACKAGE_FILE="mate-smart-lock_${VERSION}_all.deb"

# Keep staging on the system's temporary filesystem for permission handling.
BUILD_DIR=$(mktemp -d "${TMPDIR:-/tmp}/mate-smart-lock-deb-build.XXXXXX")
trap 'rm -rf -- "$BUILD_DIR"' EXIT

echo "Building Debian package structure..."
mkdir -p "$BUILD_DIR/DEBIAN"
mkdir -p "$BUILD_DIR/usr/bin"
mkdir -p "$BUILD_DIR/usr/share/applications"
mkdir -p "$BUILD_DIR/usr/lib/python3/dist-packages/"

# Create control file
cat <<EOF > "$BUILD_DIR/DEBIAN/control"
Package: mate-smart-lock
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-3.0, bluez
Suggests: gir1.2-appindicator3-0.1 | gir1.2-ayatanaappindicator3-0.1
Maintainer: Mate Smart Lock <info@ismailnasry.it>
Description: Automagic screen lock/unlock based on Bluetooth proximity
 A modern replacement for BlueProximity designed for the MATE desktop environment.
 It uses native GTK3 and bluetoothctl to monitor device connection states and
 trigger loginctl lock-session commands accordingly.
EOF

# Copy standard python package files
cp -r mate_smart_lock "$BUILD_DIR/usr/lib/python3/dist-packages/"
# Remove any pycache
find "$BUILD_DIR/usr/lib/python3/dist-packages/" -type d -name "__pycache__" -exec rm -rf {} +

# Copy desktop file
cp data/mate-smart-lock.desktop "$BUILD_DIR/usr/share/applications/"
install -Dm644 LICENSE "$BUILD_DIR/usr/share/doc/mate-smart-lock/copyright"

# Create executable wrapper
cat <<EOF > "$BUILD_DIR/usr/bin/mate-smart-lock"
#!/bin/sh
export PYTHONPATH=/usr/lib/python3/dist-packages:\$PYTHONPATH
exec python3 -m mate_smart_lock.main "\$@"
EOF

# Fix all permissions for dpkg-deb correctly
find "$BUILD_DIR" -type d -exec chmod 755 {} +
find "$BUILD_DIR" -type f -exec chmod 644 {} +
chmod 755 "$BUILD_DIR/usr/bin/mate-smart-lock"

# Build deb
dpkg-deb --root-owner-group --build "$BUILD_DIR" "$PACKAGE_FILE"
echo "Successfully built $PACKAGE_FILE"
