#!/bin/bash
# One-shot cluster setup. Safe to run again: every step checks whether it is already done.
set -euo pipefail

say() { echo "[init $(date -u +%H:%M:%S)] $*"; }

wait_for() { # host port
  until mongosh --host "$1" --port "$2" --quiet --eval 'db.adminCommand({ping: 1}).ok' >/dev/null 2>&1; do
    say "waiting for $1:$2"
    sleep 2
  done
}

initiate() { # host port config
  mongosh --host "$1" --port "$2" --quiet --eval "
    try { rs.status(); print('$1: replica set already initiated'); }
    catch (e) { rs.initiate($3); print('$1: replica set initiated'); }"
}

wait_primary() { # host port
  until [ "$(mongosh --host "$1" --port "$2" --quiet --eval 'db.hello().isWritablePrimary ? 1 : 0' 2>/dev/null)" = "1" ]; do
    say "waiting for $1:$2 to become primary"
    sleep 2
  done
}

say "1/5 waiting for all mongod processes"
for h in cfg1 cfg2 cfg3; do wait_for "$h" 27019; done
for h in rsm1 rsm2 rsm3 rsl1 rsl2 rsl3 rsf1 rsf2 rsf3; do wait_for "$h" 27018; done

say "2/5 initiating replica sets"
initiate cfg1 27019 "{_id: 'cfgRS', configsvr: true, members: [
  {_id: 0, host: 'cfg1:27019'}, {_id: 1, host: 'cfg2:27019'}, {_id: 2, host: 'cfg3:27019'}]}"
# rsM: all three members at Main.
initiate rsm1 27018 "{_id: 'rsM', members: [
  {_id: 0, host: 'rsm1:27018', priority: 2}, {_id: 1, host: 'rsm2:27018', priority: 1},
  {_id: 2, host: 'rsm3:27018', priority: 1}]}"
# rsL and rsF: two members at the home campus, one at Main with priority 0 (never primary).
initiate rsl1 27018 "{_id: 'rsL', members: [
  {_id: 0, host: 'rsl1:27018', priority: 2}, {_id: 1, host: 'rsl2:27018', priority: 1},
  {_id: 2, host: 'rsl3:27018', priority: 0}]}"
initiate rsf1 27018 "{_id: 'rsF', members: [
  {_id: 0, host: 'rsf1:27018', priority: 2}, {_id: 1, host: 'rsf2:27018', priority: 1},
  {_id: 2, host: 'rsf3:27018', priority: 0}]}"

wait_primary cfg1 27019
wait_primary rsm1 27018
wait_primary rsl1 27018
wait_primary rsf1 27018

say "3/5 waiting for the routers"
for h in mongos-m mongos-l mongos-f; do wait_for "$h" 27017; done

say "4/5 adding shards, zones and shard keys"
mongosh --host mongos-m --port 27017 --quiet /init/setup-sharding.js

say "5/5 seeding the dataset through the router (first run takes a few minutes)"
mongosh --host mongos-m --port 27017 --quiet /init/seed-cluster.js

say "cluster ready"
