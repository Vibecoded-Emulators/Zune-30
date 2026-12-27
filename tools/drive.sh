#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# drive.sh <outdir> [-- extra qemu args] < script
# Boot headless and run a script read from stdin, one command per line:
#   wait <secs>        sleep
#   key <qcode> [ms]   press a key through the monitor (sendkey), held ms
#   shot <name>        screendump to <outdir>/<name>.png
#   mon <command>      any monitor command; output goes to <outdir>/mon.txt
# Device accesses are logged to <outdir>/unimp.log.
Z=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift; mkdir -p "$O"
[ "$1" = "--" ] && shift
M=$(mktemp -u "${TMPDIR:-/tmp}/zmon.XXXXXX")
"$Z/qemu/src/build/qemu-system-arm" -M zune30 -kernel "$Z/firmware/v3.3/nk.bin" \
  -display none -serial null -monitor unix:$M,server,nowait \
  -d unimp,guest_errors -D "$O/unimp.log" "$@" &
P=$!
mon() { printf '%s\n' "$1" | nc -U -w 2 $M >>"$O/mon.txt"; }
sleep 1
while read -r cmd a b; do
  case $cmd in
    wait) sleep "$a" ;;
    key)  echo "key $a at log line $(wc -l <"$O/unimp.log")" >>"$O/marks.txt"
          mon "sendkey $a ${b:-150}"; sleep 1 ;;
    shot) mon "screendump \"$O/$a.png\" -f png" ;;
    tick) sleep "$a"; mon "screendump \"$O/$b.png\" -f png" ;;
    mon)  mon "$a $b" ;;
  esac
done
kill $P; wait $P 2>/dev/null; rm -f $M; ls "$O"
