#!/bin/bash
set -e

echo "=== Comprehensive Energy Optimizer Test ==="
echo ""

# Colors for output
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Helper functions
get_metric() {
    local metric=$1
    curl -s http://localhost:9105/metrics 2>/dev/null | grep "^$metric" | grep -v "#" | awk '{print $2}' | head -1
}

wait_for_condition() {
    local condition=$1
    local timeout=${2:-60}
    local interval=${3:-5}
    local elapsed=0
    
    echo -n "Waiting for: $condition"
    while [ $elapsed -lt $timeout ]; do
        if eval "$condition"; then
            echo -e " ${GREEN}✓${NC}"
            return 0
        fi
        echo -n "."
        sleep $interval
        elapsed=$((elapsed + interval))
    done
    echo -e " ${RED}✗${NC} (timeout)"
    return 1
}

# Test 1: Baseline Metrics
echo -e "${YELLOW}Test 1: Checking baseline metrics${NC}"
BASELINE_POWER=$(get_metric "power_watts")
BASELINE_CLUSTER=$(get_metric "optimizer_cluster_power_watts")
BASELINE_SAVED=$(get_metric "optimizer_energy_saved_wh_total")
BASELINE_ACTION=$(get_metric "optimizer_last_action")

echo "Baseline power: ${BASELINE_POWER}W"
echo "Baseline cluster: ${BASELINE_CLUSTER}W"
echo "Energy saved: ${BASELINE_SAVED}Wh"
echo "Last action: ${BASELINE_ACTION}"
echo ""

# Test 2: Create Light Load
echo -e "${YELLOW}Test 2: Creating light load${NC}"
kubectl create namespace test-workloads --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f - << 'YAML'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: light-load
  namespace: test-workloads
spec:
  replicas: 3
  selector:
    matchLabels:
      app: light-load
  template:
    metadata:
      labels:
        app: light-load
    spec:
      containers:
      - name: app
        image: nginx:alpine
        resources:
          requests:
            cpu: "10m"
            memory: "32Mi"
          limits:
            cpu: "50m"
            memory: "64Mi"
YAML

wait_for_condition "kubectl get pods -n test-workloads -l app=light-load --field-selector=status.phase=Running --no-headers | wc -l | grep -q 3"

sleep 20  # Let metrics stabilize
LIGHT_POWER=$(get_metric "power_watts")
echo "Power with light load: ${LIGHT_POWER}W"
echo "Power increase: $(echo "$LIGHT_POWER - $BASELINE_POWER" | bc)W"
echo ""

# Test 3: Create Heavy Load
echo -e "${YELLOW}Test 3: Creating heavy load${NC}"
kubectl apply -f - << 'YAML'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: heavy-load
  namespace: test-workloads
spec:
  replicas: 5
  selector:
    matchLabels:
      app: heavy-load
  template:
    metadata:
      labels:
        app: heavy-load
    spec:
      containers:
      - name: stress
        image: progrium/stress
        args: ["--cpu", "1", "--vm", "1", "--vm-bytes", "128M"]
        resources:
          requests:
            cpu: "100m"
            memory: "128Mi"
          limits:
            cpu: "200m"
            memory: "256Mi"
YAML

wait_for_condition "kubectl get pods -n test-workloads -l app=heavy-load --field-selector=status.phase=Running --no-headers | wc -l | grep -q 5"

sleep 30  # Let optimizer react
HEAVY_POWER=$(get_metric "power_watts")
NEW_ACTION=$(get_metric "optimizer_last_action")
echo "Power with heavy load: ${HEAVY_POWER}W"
echo "Total power increase: $(echo "$HEAVY_POWER - $BASELINE_POWER" | bc)W"
echo "Optimizer action changed from $BASELINE_ACTION to $NEW_ACTION"
echo ""

# Test 4: Check optimizer cycles
echo -e "${YELLOW}Test 4: Monitoring optimization cycles${NC}"
CYCLES_START=$(get_metric "cycle_count_total")
echo "Starting cycles: $CYCLES_START"
echo "Waiting 60 seconds for optimization cycles..."
sleep 60
CYCLES_END=$(get_metric "cycle_count_total")
CYCLES_DIFF=$(echo "$CYCLES_END - $CYCLES_START" | bc)
echo "Ending cycles: $CYCLES_END"
echo "Cycles in 60s: $CYCLES_DIFF"

if [ "$CYCLES_DIFF" -gt 0 ]; then
    echo -e "${GREEN}✓ Optimizer is cycling${NC}"
else
    echo -e "${RED}✗ Optimizer might be stuck${NC}"
fi
echo ""

# Test 5: Scale down and observe
echo -e "${YELLOW}Test 5: Scaling down workloads${NC}"
kubectl scale deployment -n test-workloads heavy-load --replicas=1
kubectl scale deployment -n test-workloads light-load --replicas=1

sleep 45  # Let system stabilize
SCALED_POWER=$(get_metric "power_watts")
FINAL_SAVED=$(get_metric "optimizer_energy_saved_wh_total")
echo "Power after scaling down: ${SCALED_POWER}W"
echo "Total energy saved: ${FINAL_SAVED}Wh"

if (( $(echo "$FINAL_SAVED > $BASELINE_SAVED" | bc -l) )); then
    SAVED_DIFF=$(echo "$FINAL_SAVED - $BASELINE_SAVED" | bc)
    echo -e "${GREEN}✓ Energy saved during test: ${SAVED_DIFF}Wh${NC}"
fi
echo ""

# Test 6: Action distribution
echo -e "${YELLOW}Test 6: Checking action distribution${NC}"
echo "Action counts:"
curl -s http://localhost:9105/metrics | grep "optimizer_actions_total" | grep -v "#" || echo "No action metrics found"
echo ""

# Cleanup
echo -e "${YELLOW}Cleaning up test resources${NC}"
kubectl delete namespace test-workloads --wait=false
echo ""

# Summary
echo -e "${YELLOW}=== Test Summary ===${NC}"
echo "Power range: ${BASELINE_POWER}W - ${HEAVY_POWER}W"
echo "Optimization cycles: $CYCLES_DIFF in 60s"
echo "Energy saved: $(echo "$FINAL_SAVED - $BASELINE_SAVED" | bc)Wh"
echo ""

# Prometheus queries to verify
echo -e "${YELLOW}Verify in Prometheus with these queries:${NC}"
echo "- power_watts"
echo "- rate(cycle_count_total[5m])"
echo "- optimizer_last_action"
echo "- rate(optimizer_energy_saved_wh_total[5m])"
echo ""
echo "Grafana dashboard: http://localhost:3000"
