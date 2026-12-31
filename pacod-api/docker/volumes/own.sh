#!/bin/sh
# own.sh <uid>: lets the services' user write what they keep. Run as root before they start
# (compose's one-shot ap-volumes, which mounts each volume and log directory under /own; pacod-kb
# has the same script for kb-volumes). The images ran as root once: their volumes and log files
# are still root's, and so is a host directory that Docker had to make.
#
#   what root owns           becomes the user's
#   what anybody else owns   (a host directory made by the person who runs make) stays theirs; the
#                            user gets at it through its group
#
# Runs at every start: a restored backup or baseline brings the old owners back. Nothing to do
# takes a moment and prints nothing.
set -eu
uid=$1

failed=0
for dir in /own/data/* /own/logs/*; do
	[ -d "$dir" ] || continue
	n=$(find "$dir" -user 0 | wc -l)
	[ "$n" -eq 0 ] || echo "own.sh: ${dir#/own/}: $n files and directories go from root to uid $uid"
	# A file can go while this runs (a service that is up); what counts is the check below.
	find "$dir" -user 0 -exec chown -h "$uid:$uid" {} + || true
	find "$dir" ! -user "$uid" ! -group "$uid" -exec chgrp -h "$uid" {} + || true
	# g+s: what the person adds later has the group too.
	find "$dir" -type d ! -user "$uid" ! -perm -2070 -exec chmod g+rwxs {} + || true
	find "$dir" -type f ! -user "$uid" ! -perm -060 -exec chmod g+rw {} + || true

	if [ -z "$(find "$dir" -maxdepth 0 \( -user "$uid" -perm -700 -o -group "$uid" -perm -070 -o -perm -007 \))" ]; then
		echo "own.sh: uid $uid cannot write ${dir#/own/} ($(stat -c 'owner %u:%g, mode %a' "$dir")), and this could" \
			"not change it. As root on the host: chown -R $uid:$uid <the directory mounted there>" >&2
		# Without its log file a service still runs, and says so.
		case $dir in /own/data/*) failed=1 ;; esac
	fi
done
exit "$failed"
