#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="0.27.0"
APP=dist/linux/sd2snes-link-ubuntu
[ -x "$APP/sd2snes-link-ubuntu" ] || { echo "Execute packaging/build_linux.sh primeiro" >&2; exit 1; }
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
PKGROOT="$STAGE/root"
mkdir -p "$PKGROOT/usr/lib/sd2snes-link-ubuntu" \
         "$PKGROOT/usr/bin" \
         "$PKGROOT/usr/share/applications" \
         "$PKGROOT/usr/share/icons/hicolor/scalable/apps" \
         "$PKGROOT/usr/share/sd2snes-link-ubuntu/qusb2snes" \
         "$PKGROOT/usr/share/doc/sd2snes-link-ubuntu/LICENSES"
cp -a "$APP/." "$PKGROOT/usr/lib/sd2snes-link-ubuntu/"
install -m 755 packaging/linux/wrapper.sh "$PKGROOT/usr/bin/sd2snes-link-ubuntu"
install -m 644 sd2snes-link-ubuntu.desktop "$PKGROOT/usr/share/applications/sd2snes-link-ubuntu.desktop"
install -m 644 packaging/linux/sd2snes-link-ubuntu.svg "$PKGROOT/usr/share/icons/hicolor/scalable/apps/sd2snes-link-ubuntu.svg"
install -m 644 vendor/qusb2snes/linux/QUsb2Snes-v0.7.42-x86_64.flatpak "$PKGROOT/usr/share/sd2snes-link-ubuntu/qusb2snes/"
install -m 644 MANUAL_INSTALACAO.md README.md THIRD_PARTY_NOTICES.md "$PKGROOT/usr/share/doc/sd2snes-link-ubuntu/"
install -m 644 LICENSES/* "$PKGROOT/usr/share/doc/sd2snes-link-ubuntu/LICENSES/"
install -m 644 vendor/qusb2snes/README.md "$PKGROOT/usr/share/doc/sd2snes-link-ubuntu/LICENSES/QUsb2Snes-README.md"
mkdir -p dist/packages
OUT="$ROOT/dist/packages"

# --- .deb ---
DEBROOT="$STAGE/deb"
cp -a "$PKGROOT" "$DEBROOT"
mkdir -p "$DEBROOT/DEBIAN"
INSTALLED_KB=$(du -sk "$DEBROOT/usr" | cut -f1)
cat > "$DEBROOT/DEBIAN/control" <<CONTROL
Package: sd2snes-link-ubuntu
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: $INSTALLED_KB
Maintainer: Fabio <fabio@localhost>
Depends: libc6 (>= 2.38), libgcc-s1
Recommends: flatpak
Description: Ponte USB sd2snes+ Link para SD2SNES/FXPAK Pro
 Rede virtual no menu Wi-Fi, RetroAchievements, Satellaview/GamesDB,
 nuvem de saves, patches e instalacao de firmware pelo computador.
 Usa o QUsb2Snes local como unico dono da porta USB. Inclui o flatpak
 do QUsb2Snes. Nao altera rede, autostart, udev ou portas do sistema.
CONTROL
(cd "$DEBROOT" && find usr -type f -print0 | sort -z | xargs -0 md5sum > DEBIAN/md5sums)
dpkg-deb --build --root-owner-group "$DEBROOT" "$OUT/sd2snes-link-ubuntu_${VERSION}_amd64.deb" >/dev/null

# --- .rpm ---
RPMBUILD="$STAGE/rpmbuild"
mkdir -p "$RPMBUILD"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
tar czf "$RPMBUILD/SOURCES/sd2snes-link-ubuntu-${VERSION}-root.tar.gz" \
    --exclude='./DEBIAN' -C "$PKGROOT" .
cat > "$RPMBUILD/SPECS/sd2snes-link-ubuntu.spec" <<SPEC
%global debug_package %{nil}
%define __os_install_post %{nil}
Name:           sd2snes-link-ubuntu
Version:        $VERSION
Release:        1
Summary:        Ponte USB sd2snes+ Link para SD2SNES/FXPAK Pro
License:        Proprietary
BuildArch:      x86_64
Source0:        sd2snes-link-ubuntu-${VERSION}-root.tar.gz
AutoReqProv:    no
Recommends:     flatpak

%description
Rede virtual no menu Wi-Fi, RetroAchievements, Satellaview/GamesDB, nuvem de
saves, patches e instalacao de firmware pelo computador usando o QUsb2Snes
local como unico dono da porta USB. Inclui o flatpak do QUsb2Snes.

%prep
%build
%install
mkdir -p %{buildroot}
tar xzf %{SOURCE0} -C %{buildroot}

%files
/usr/bin/sd2snes-link-ubuntu
/usr/lib/sd2snes-link-ubuntu
/usr/share/applications/sd2snes-link-ubuntu.desktop
/usr/share/icons/hicolor/scalable/apps/sd2snes-link-ubuntu.svg
/usr/share/sd2snes-link-ubuntu
/usr/share/doc/sd2snes-link-ubuntu

%changelog
* Sun Dec 20 2026 Fabio <fabio@localhost> - $VERSION-1
- Primeiro pacote
SPEC
rpmbuild -bb --define "_topdir $RPMBUILD" "$RPMBUILD/SPECS/sd2snes-link-ubuntu.spec" >/dev/null
cp "$RPMBUILD"/RPMS/x86_64/sd2snes-link-ubuntu-${VERSION}-1.x86_64.rpm "$OUT/"
ls -lh "$OUT"/*.deb "$OUT"/*.rpm
