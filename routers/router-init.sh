#!/bin/sh
# Entrypoint must use LF line endings for Alpine's kernel.
set -eu

wait_for_interfaces() {
  for interface do
    attempts=0
    until ip link show dev "$interface" >/dev/null 2>&1; do
      if [ "$attempts" -ge 180 ]; then
        echo "Interface $interface não apareceu após 60 segundos" >&2
        return 1
      fi
      sleep 1
      attempts=$((attempts + 1))
    done
  done
}

router_name="${ROUTER_NAME:?ROUTER_NAME precisa ser definido}"
case "$router_name" in
  r-matriz)
    wait_for_interfaces eth1 eth2 eth3
    ;;
  r-filial)
    wait_for_interfaces eth1 eth2
    ;;
  *)
    echo "Roteador não reconhecido: ${router_name}" >&2
    exit 2
    ;;
esac

iptables -P FORWARD ACCEPT
if ! iptables -C FORWARD -o eth0 -d 172.20.0.0/16 -j DROP 2>/dev/null; then
  iptables -A FORWARD -o eth0 -d 172.20.0.0/16 -j DROP
fi

configure_wan_address() {
  docker_address="$1"
  router_address="$2"
  if ip -o -4 addr show dev eth1 | grep -Fq "inet $docker_address"; then
    ip addr del "$docker_address" dev eth1
  fi
  ip addr replace "$router_address" dev eth1
}

apply_static_routes() {
  case "$router_name" in
    r-matriz)
      ip route replace prohibit 172.20.20.0/24 metric 32760
      ip route replace 172.20.20.0/24 via 10.0.0.2 metric 100
      ;;
    r-filial)
      ip route replace prohibit 172.20.10.0/24 metric 32760
      ip route replace prohibit 172.20.99.0/24 metric 32760
      ip route replace 172.20.10.0/24 via 10.0.0.1 metric 100
      ip route replace 172.20.99.0/24 via 10.0.0.1 metric 100
      ;;
  esac
}

community="${SNMP_COMMUNITY:-labpublic}"
case "$community" in
  *[!A-Za-z0-9_-]*|'')
    echo "SNMP_COMMUNITY deve conter apenas letras, números, _ ou -" >&2
    exit 2
    ;;
esac
sed -i "s/@SNMP_COMMUNITY@/$community/" /etc/snmp/snmpd.conf

case "$router_name" in
  r-matriz)
    configure_wan_address 10.0.0.1/29 10.0.0.1/30
    ip addr replace 172.20.10.1/24 dev eth2
    ip addr replace 172.20.99.1/24 dev eth3
    ;;
  r-filial)
    configure_wan_address 10.0.0.2/29 10.0.0.2/30
    ip addr replace 172.20.20.1/24 dev eth2
    ;;
  *)
    echo "Roteador não reconhecido: ${router_name}" >&2
    exit 2
    ;;
esac

apply_static_routes

(
  while true; do
    if ip link show dev eth1 | grep -q 'state UP'; then
      apply_static_routes
    fi
    sleep 2
  done
) &

exec snmpd -f -Lo -C -c /etc/snmp/snmpd.conf
