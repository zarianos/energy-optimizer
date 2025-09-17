#!/bin/bash
# CI/CD Integration Test Script

set -e

echo "Running CI/CD Integration Tests for Energy Optimizer"
echo "==================================================="

# Exit codes
SUCCESS=0
FAILURE=1

# Test results
TESTS_PASSED=0
TESTS_FAILED=0

# Test function
run_test() {
    local test_name=$1
    local test_cmd=$2
    
    echo -n "Testing: $test_name... "
    if eval "$test_cmd" > /dev/null 2>&1
    then
        echo "PASSED"
        ((TESTS_PASSED++))
    else
        echo "FAILED"
        ((TESTS_FAILED++))
    fi
}

# Pre-flight checks
echo "Pre-flight checks..."
run_test "Kubernetes cluster accessible" "kubectl cluster-info"
run_test "Energy optimization namespace exists" "kubectl get namespace energy-optimization"

# Component tests
echo ""
echo "Component tests..."
run_test "Optimizer deployment ready" "kubectl wait --for=condition=available --timeout=30s deployment/energy-optimizer -n energy-optimization"
run_test "Node tuner daemonset ready" "kubectl get daemonset -n energy-optimization node-energy-tuner -o jsonpath='{.status.numberReady}' | grep -E '[0-9]+'"
run_test "Metrics service exists" "kubectl get service -n energy-optimization energy-optimizer-metrics"
run_test "ConfigMap exists" "kubectl get configmap -n energy-optimization optimizer-config"
run_test "RBAC configured" "kubectl get clusterrole energy-optimizer-role"

# Functional tests
echo ""
echo "Functional tests..."
run_test "Metrics endpoint accessible" "kubectl exec -n energy-optimization deployment/energy-optimizer -- wget -qO- http://localhost:9105/metrics | grep -q power_watts"
run_test "Prometheus can scrape metrics" "kubectl exec -n monitoring prometheus-prom-kube-prometheus-stack-prometheus-0 -c prometheus -- wget -qO- http://energy-optimizer-metrics.energy-optimization:9105/metrics | grep -q power_watts"

# Summary
echo ""
echo "Test Summary"
echo "============"
echo "Tests Passed: $TESTS_PASSED"
echo "Tests Failed: $TESTS_FAILED"
echo ""

if [ $TESTS_FAILED -eq 0 ]; then
    echo "All tests passed! ✓"
    exit $SUCCESS
else
    echo "Some tests failed! ✗"
    exit $FAILURE
fi
