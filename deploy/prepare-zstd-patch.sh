#!/bin/sh
# Assemble a complete signed-repository Debian package in Distroless format.
set -eu
version='1.5.7+dfsg-1+deb13u1'
export DEBIAN_FRONTEND=noninteractive
apt-get -o APT::Update::Error-Mode=any update
mkdir -p /tmp/zstd-download /patch/var/lib/dpkg/status.d
cd /tmp/zstd-download
apt-get download "libzstd1:amd64=$version"
set -- ./*.deb
test "$#" = 1
deb="$1"
test "$(dpkg-deb -f "$deb" Package)" = libzstd1
test "$(dpkg-deb -f "$deb" Version)" = "$version"
test "$(dpkg-deb -f "$deb" Architecture)" = amd64
# APT validates repository signatures and the package hash. Preserve original
# control and md5sums as specified by Distroless PACKAGE_METADATA.md.
printf '%s  %s\n' '23a6f8a774d5dceda5f759b4ecdcdd652dfbefbf8271912e6a7ab0ee3250dc75' "$deb" | sha256sum -c -
sha256sum "$deb"
dpkg-deb -x "$deb" /patch
dpkg-deb -e "$deb" /tmp/zstd-control
dpkg-deb -f "$deb" > /patch/var/lib/dpkg/status.d/libzstd1
cp /tmp/zstd-control/md5sums /patch/var/lib/dpkg/status.d/libzstd1.md5sums
(cd /patch && md5sum -c var/lib/dpkg/status.d/libzstd1.md5sums)
echo "PASS: signed repository libzstd1 $version package payload and metadata"

# DSA-6682-1: install the actual full SSL package in every Distroless runtime.
# Exact AMD64 hash from Debian's official package download page.
ssl_version='3.5.10-1~deb13u1'
mkdir -p /tmp/ssl-download
cd /tmp/ssl-download
apt-cache show "libssl3t64:amd64=$ssl_version" | grep -Fx "SHA256: 0637cf06d62cb22ef7b285b2e9b43a2ad6c27efcd6cc477e4b17115ded573031"
apt-get download "libssl3t64:amd64=$ssl_version"
set -- ./*.deb
test "$#" = 1
deb="$1"
test "$(dpkg-deb -f "$deb" Package)" = libssl3t64
test "$(dpkg-deb -f "$deb" Version)" = "$ssl_version"
test "$(dpkg-deb -f "$deb" Architecture)" = amd64
printf '%s  %s\n' '0637cf06d62cb22ef7b285b2e9b43a2ad6c27efcd6cc477e4b17115ded573031' "$deb" | sha256sum -c -
dpkg-deb -x "$deb" /patch
dpkg-deb -e "$deb" /tmp/ssl-control
dpkg-deb -f "$deb" > /patch/var/lib/dpkg/status.d/libssl3t64
cp /tmp/ssl-control/md5sums /patch/var/lib/dpkg/status.d/libssl3t64.md5sums
(cd /patch && md5sum -c var/lib/dpkg/status.d/libssl3t64.md5sums)
echo "PASS: signed repository libssl3t64 $ssl_version package payload and metadata"


# DSA-6693-1: replace glibc and its matching dynamic loader as one package.
# Use the signed APT index's SHA256 for the exact reviewed security version.
# Never patch only the scanner metadata or mix the loader with another libc.
libc_version='2.41-12+deb13u6'
mkdir -p /tmp/libc-download
cd /tmp/libc-download
expected="$(apt-cache show "libc6:amd64=$libc_version" | awk '/^SHA256: / {print $2}' | sort -u)"
printf '%s\n' "$expected" | grep -Ex '[a-f0-9]{64}'
apt-get download "libc6:amd64=$libc_version"
set -- ./*.deb
test "$#" = 1
deb="$1"
test "$(dpkg-deb -f "$deb" Package)" = libc6
test "$(dpkg-deb -f "$deb" Version)" = "$libc_version"
test "$(dpkg-deb -f "$deb" Architecture)" = amd64
printf '%s  %s\n' "$expected" "$deb" | sha256sum -c -
dpkg-deb -x "$deb" /patch
dpkg-deb -e "$deb" /tmp/libc-control
dpkg-deb -f "$deb" > /patch/var/lib/dpkg/status.d/libc6
cp /tmp/libc-control/md5sums /patch/var/lib/dpkg/status.d/libc6.md5sums
(cd /patch && md5sum -c var/lib/dpkg/status.d/libc6.md5sums)
test -f /patch/usr/lib/x86_64-linux-gnu/libc.so.6
test -f /patch/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2
echo "PASS: signed repository libc6 $libc_version SHA256 $expected package payload and metadata"
