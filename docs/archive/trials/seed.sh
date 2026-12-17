#!/bin/sh
# Scenario posts for the trials: T=<hive dir from setup-hive.sh> sh docs/archive/trials/seed.sh 1|2   (1: owner asks pollen-bee, clover-bee asks the owner; 2: clover-bee acknowledges)
set -eu
T=${T:?}; P=$(cat $T/port); U=http://127.0.0.1:$P
post() { # tokenfile channel json
  curl -s -H "Authorization: Bearer $(cat $T/$1)" -d "$3" "$U/v1/channels/$2/posts" ; echo
}
case "$1" in
 1) post owner.token ops '{"to":"pollen-bee","status":"request","text":"#lunch Which is quicker to make for lunch, soup or salad? Answer in one short line."}'
    post clover-bee.token ops '{"to":"boss","status":"request","text":"#budget May I order two more build-minutes packs this month? Reply when you can."}' ;;
 2) post clover-bee.token ops '{"to":"pollen-bee","status":"done","text":"#lunch thanks, got it"}' ;;
esac
