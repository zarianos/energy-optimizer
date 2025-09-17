#!/bin/bash
echo "=== Debugging Energy Optimizer ==="
echo ""
echo "1. Pod Status:"
kubectl get pod -n energy-optimization -l app=energy-optimizer -o wide
echo ""
echo "2. Recent Events:"
kubectl get events -n energy-optimization --sort-by='.lastTimestamp' | tail -10
echo ""
echo "3. Node Labels:"
kubectl get nodes --show-labels | grep -E "(NAME|optimiser)"
echo ""
echo "4. Current Deployments:"
kubectl get deployments -A | grep -v "kube-system\|monitoring"
echo ""
echo "5. Pod Distribution Details:"
for node in $(kubectl get nodes -o name | cut -d/ -f2); do
  echo -n "$node: "
  kubectl get pods -A --field-selector spec.nodeName=$node -o json | jq '.items | length'
done
echo ""
echo "6. Optimizer Decision Process (last 5 cycles):"
kubectl logs -n energy-optimization deployment/energy-optimizer --tail=200 | grep -A15 "Optimization Cycle" | tail -80
