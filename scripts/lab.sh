#!/bin/sh
# Disposable Odoo with invented data, for testing. Usage: scripts/lab.sh up 19 | down 19
# Uses podman, or docker with RUNTIME=docker. Listens on 127.0.0.1:80<version>.
set -eu
action=$1
version=$2
run=${RUNTIME:-podman}
net=mcp-lab-$version
db=mcp-lab-db-$version
web=mcp-lab-odoo-$version
port=80$version

if [ "$action" = down ]; then
    $run rm -f -v "$web" "$db" >/dev/null 2>&1 || true
    $run network rm "$net" >/dev/null 2>&1 || true
    exit 0
fi

$run network create "$net" >/dev/null
$run run -d --name "$db" --network "$net" -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=lab -e POSTGRES_DB=postgres docker.io/library/postgres:16 >/dev/null
until $run exec "$db" pg_isready -q -h 127.0.0.1 -U odoo; do sleep 1; done

# The image entrypoint reads the connection from these variables.
dbenv="-e HOST=$db -e USER=odoo -e PASSWORD=lab"
$run run --rm --network "$net" $dbenv -v "mcp-lab-data-$version:/var/lib/odoo" docker.io/library/odoo:$version \
    odoo -d lab -i account --stop-after-init >/dev/null 2>&1
$run run -d --name "$web" --network "$net" $dbenv -v "mcp-lab-data-$version:/var/lib/odoo" -p "127.0.0.1:$port:8069" \
    docker.io/library/odoo:$version odoo -d lab --db-filter='^lab$' >/dev/null
until curl -fs "http://127.0.0.1:$port/web/login" >/dev/null 2>&1; do sleep 2; done
echo "Odoo $version ready at http://127.0.0.1:$port (db lab, user admin, password admin)"
