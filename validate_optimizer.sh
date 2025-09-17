#!/bin/bash
# Quick validation script for energy optimizer

echo "Quick Energy Optimizer Validation"
echo "================================"
echo ""

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

# Check function
check() {
    if eval "$2"; then
        echo -e "${GREEN}✓${NC} $1"
        return 0
    else
        echo -e "${RED}✗${NC} $1"
        return 1
    fi
}

# Checks
check "Optimizer deployment exists" "kubectl get deployment -n energy-optimization energy-optimizer &>/dev/null"
check "Optimizer pod is running" "kubectl get pods -n energy-optimization -l app=energy-optimizer | grep Running &>/dev/null"
check "Node tuner DaemonSet exists" "kubectl get daemonset -n energy-optimization node-energy-tuner &>/dev/null"
check "Metrics service exists" "kubectl get service -n energy-optimization energy-optimizer-metrics &>/dev/null"
check "ServiceMonitor configured" "kubectl get servicemonitor -n monitoring energy-optimizer &>/dev/null"
check "ConfigMap exists" "kubectl get configmap -n energy-optimization optimizer-config &>/dev/null"
check "RBAC configured" "kubectl get clusterrole energy-optimizer-role &>/dev/null"

echo ""
echo "Checking metrics endpoint..."
kubectl port-forward -n energy-optimization svc/energy-optimizer-metrics 9105:9105 &>/dev/null &
PF_PID=$!
sleep 3

if curl -s http://localhost:9105/metrics | grep -q "power_watts"; then
    echo -e "${GREEN}✓${NC} Metrics endpoint is accessible"
    echo ""
    echo "Sample metrics:"
    curl -s http://localhost:9105/metrics | grep -E "^(power_watts|optimizer_|cycle_count)" | head -5
else
    echo -e "${RED}✗${NC} Metrics endpoint not accessible"
fi

kill $PF_PID 2>/dev/null || true

echo ""
echo "Validation complete!"
