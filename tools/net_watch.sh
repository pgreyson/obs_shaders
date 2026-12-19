#!/bin/zsh
# net_watch — log every change in reachability, so outages have exact times (for the router
# log / the ISP). One line per change in ~/Library/Logs/net_watch.log:
#   time  router=  isp_gw=  internet=  dns_router=  dns_direct=      (each up|DOWN)
#   router      ping the LAN gateway
#   isp_gw      ping the ISP's first hop past the router (2nd arg; skipped if empty)
#   internet    ping 1.1.1.1, else 8.8.8.8
#   dns_router  the router's resolver answers a name it cannot have cached
#   dns_direct  1.1.1.1 answers the same lookup (bypasses the router's resolver)
#   gw_mac      hardware address currently answering for the router's IP: if this ever changes,
#               another device on the LAN is claiming the router's address
LOG="$HOME/Library/Logs/net_watch.log"
GW=${1:-192.168.50.1}
ISP=${2:-157.131.132.176}
prev=""
while true; do
  r=DOWN; g=DOWN; i=DOWN; dr=DOWN; dd=DOWN
  ping -c 1 -t 1 $GW >/dev/null 2>&1 && r=up
  [ -n "$ISP" ] && ping -c 1 -t 1 $ISP >/dev/null 2>&1 && g=up
  { ping -c 1 -t 1 1.1.1.1 >/dev/null 2>&1 || ping -c 1 -t 1 8.8.8.8 >/dev/null 2>&1; } && i=up
  n="nw-$RANDOM$RANDOM.example.com"          # uncached: any reply (even "no such name") counts
  dig +time=2 +tries=1 @$GW $n >/dev/null 2>&1 && dr=up
  dig +time=2 +tries=1 @1.1.1.1 $n >/dev/null 2>&1 && dd=up
  m=$(arp -n $GW 2>/dev/null | sed -n 's/.* at \([0-9a-f:]*\) .*/\1/p'); [ -z "$m" ] && m=none
  cur="router=$r isp_gw=$g internet=$i dns_router=$dr dns_direct=$dd gw_mac=$m"
  [ "$cur" != "$prev" ] && echo "$(date '+%Y-%m-%d %H:%M:%S') $cur" >> "$LOG"
  prev="$cur"
  sleep 2
done
