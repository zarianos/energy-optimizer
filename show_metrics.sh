#!/bin/bash
while true; do
  clear
  echo "=== Energy Optimizer Metrics - $(date) ==="
  echo ""
  curl -s http://localhost:9105/metrics 2>/dev/null | grep "^optimizer_" | grep -v "_created\|_bucket" | while read line; do
    metric=$(echo $line | cut -d' ' -f1)
    value=$(echo $line | cut -d' ' -f2)
    case $metric in
      optimizer_cluster_power_watts)
        printf "Power:        %6.1f W\n" $value
        ;;
      optimizer_last_action)
        action=$value
        case $action in
          0) action_name="DO_NOTHING" ;;
          1) action_name="CONSOLIDATE" ;;
          2) action_name="DEFRAGMENT" ;;
          3) action_name="HARDWARE_TUNE" ;;
        esac
        printf "Last Action:  %s\n" $action_name
        ;;
      optimizer_pods_running)
        printf "Running Pods: %6.0f\n" $value
        ;;
      optimizer_energy_saved_wh_total)
        printf "Total Saved:  %6.1f Wh\n" $value
        ;;
    esac
  done
  echo ""
  echo "Press Ctrl+C to exit"
  sleep 5
done
