#!/bin/bash
while true; do
  clear
  echo "=== Energy Optimizer Real-time Status ==="
  echo ""
  
  # Get metrics
  POWER=$(curl -s http://localhost:9105/metrics | grep "^optimizer_cluster_power_watts" | awk '{print $2}')
  PODS=$(curl -s http://localhost:9105/metrics | grep "^optimizer_pods_running" | awk '{print $2}')
  ACTION=$(curl -s http://localhost:9105/metrics | grep "^optimizer_last_action" | awk '{print $2}')
  SAVED=$(curl -s http://localhost:9105/metrics | grep "^optimizer_energy_saved_wh_total" | awk '{print $2}')
  
  # Map action number to name
  case $ACTION in
    0) ACTION_NAME="DO_NOTHING" ;;
    1) ACTION_NAME="CONSOLIDATE" ;;
    2) ACTION_NAME="DEFRAGMENT" ;;
    3) ACTION_NAME="HARDWARE_TUNE" ;;
    *) ACTION_NAME="UNKNOWN" ;;
  esac
  
  echo "Power: ${POWER:-0} W"
  echo "Pods: ${PODS:-0}"
  echo "Last Action: ${ACTION_NAME}"
  echo "Total Saved: ${SAVED:-0} Wh"
  echo ""
  echo "Press Ctrl+C to exit"
  
  sleep 5
done
