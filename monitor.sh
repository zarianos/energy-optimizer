#!/bin/bash
echo "Monitoring metrics (Ctrl+C to stop)..."
while true; do
  echo -n "$(date '+%H:%M:%S') - "
  curl -s http://localhost:9105/metrics 2>/dev/null | grep "^power_watts" | awk '{printf "Power: %.1f W\n", $2}'
  sleep 5
done
