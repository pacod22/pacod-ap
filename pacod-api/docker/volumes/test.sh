#!/bin/sh
# Tests own.sh with the image and the rights compose gives it (ap-volumes), on throwaway volumes: on
# a Mac a mounted directory of the host does not keep owners apart, a volume does.
#   docker/volumes/test.sh     (needs Docker; CI runs it)
set -eu
cd "$(dirname "$0")"
image=$(sed -n '/^  ap-volumes:/,/^    image:/s/^    image: *//p' ../../docker-compose.yml)
v=own-test-$$
trap 'docker volume rm -f $v-data $v-logs >/dev/null 2>&1' EXIT
docker volume create $v-data >/dev/null
docker volume create $v-logs >/dev/null

fail() { echo "FAILED: $*" >&2; exit 1; }
as() { # USER SCRIPT: in the volumes, as they are for the services
	docker run --rm -i --network none --user "$1" -v $v-data:/data -v $v-logs:/logs "$image" sh -euc "$2"
}
own() { # [ro]: own.sh as compose runs it
	docker run --rm --network none --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE \
		--cap-add FOWNER --cap-add FSETID --security-opt no-new-privileges:true \
		-v "$PWD/own.sh:/own.sh:ro" -v "$v-data:/own/data/one${1:+:$1}" -v "$v-logs:/own/logs/one${1:+:$1}" \
		--entrypoint sh "$image" /own.sh 10001 2>&1
}

# What an image that ran as root left: a photo only its owner can read (mkstemp's 0600), a log file,
# a link out of the volume. And what a person has there: a directory, a private file.
as 0:0 '
	mkdir -p /data/profile/reading /data/mine /logs/old
	echo photo > /data/profile/reading/1.jpg; chmod 600 /data/profile/reading/1.jpg
	echo line > /logs/ap-api.log
	ln -s /etc/passwd /data/link
	echo note > /data/mine/note.md; chmod 600 /data/mine/note.md
	chown -R 1000:1000 /data/mine
	echo own > /data/own.txt; chown 10001:10001 /data/own.txt; chmod 600 /data/own.txt'
as 10001:10001 'cat /data/profile/reading/1.jpg' >/dev/null 2>&1 && fail "the test's own data is readable already"

out=$(own) || fail "own.sh: $out"
as 10001:10001 '
	[ "$(cat /data/profile/reading/1.jpg)" = photo ]
	echo new > /data/profile/reading/1.jpg
	mv /data/profile/reading/1.jpg /data/profile/2.jpg
	echo more >> /logs/ap-api.log; mv /logs/ap-api.log /logs/ap-api.1.log
	[ "$(cat /data/mine/note.md)" = note ]; echo more >> /data/mine/note.md
	mv /data/mine/note.md /data/done.md' || fail "uid 10001 cannot work with what root and a person left"
as 1000:1000 '
	[ "$(stat -c %u /data/mine /data/done.md | sort -u)" = 1000 ]
	echo dropped > /data/mine/file; rm /data/mine/file; echo dropped > /data/mine/file' ||
	fail "the person's directory is no longer theirs"
as 10001:10001 'mv /data/mine/file /data/file' || fail "a file the person adds later cannot be moved"
[ "$(as 0:0 'stat -c "%u %a" /data/own.txt')" = "10001 600" ] || fail "the user's own file was changed"
[ "$(as 0:0 'find /data /logs -user 0 | wc -l')" = 0 ] || fail "something is still root's"
[ -z "$(own)" ] || fail "a second run finds something to do"

# What it cannot change stops the start; a log directory does not (the services run without files).
as 0:0 'chown 0:0 /data /logs'
out=$(own ro) && fail "data nobody can write must stop the start: $out"
case $out in *"uid 10001 cannot write data/one (owner 0:0, mode 755)"*"cannot write logs/one"*) ;; *) fail "says: $out" ;; esac
own >/dev/null || fail "own.sh after the read-only mount"
echo "own.sh: ok"
