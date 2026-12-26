#!/bin/sh
# Build only. A fallback changes the active sources for subsequent RUN layers.
set -eu

mirror='mirrors.tuna.tsinghua.edu.cn'
official='deb.debian.org'
sources='/etc/apt/sources.list.d/debian.sources /etc/apt/sources.list'

source_host=$official
for file in $sources; do
    if [ -f "$file" ] && grep -Fq "://$mirror/debian" "$file"; then
        source_host=$mirror
    fi
done

# Plugin downloads immediately follow install in the same layer.
refresh=yes
if [ "$1" = download ]; then refresh=no; fi
while :; do
    for attempt in 1 2 3; do
        echo "apt $1: $source_host ($attempt/3)" >&2
        if { [ "$refresh" = no ] || apt-get -o APT::Update::Error-Mode=any update; } && apt-get "$@"; then
            exit 0
        fi
        # Only unpack files from a single successful download.
        if [ "$1" = download ]; then
            for package in "$@"; do rm -f ./"${package}"_*.deb; done
        fi
        refresh=yes
        if [ "$attempt" != 3 ]; then sleep 3; fi
    done
    if [ "$source_host" = "$official" ]; then
        echo "apt $1 failed on $official. Check the build log." >&2
        exit 1
    fi
    echo "apt: $mirror failed, switching to $official" >&2
    # Preserve suites, /debian-security, Signed-By and the transport scheme.
    for file in $sources; do
        if [ -f "$file" ]; then
            sed -i 's|://mirrors\.tuna\.tsinghua\.edu\.cn/debian|://deb.debian.org/debian|g' "$file"
        fi
    done
    rm -rf /var/lib/apt/lists/*
    source_host=$official
done
