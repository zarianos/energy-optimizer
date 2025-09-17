#!/bin/bash
echo "=== Energy Optimizer Status ==="
echo ""
echo "Cluster State:"
kubectl get nodes -o custom-columns=NAME:.metadata.name,STATUS:.status.conditions[?(@.type=="Ready")].status,TUNE:.metadata.labels.optimiser/tune
echo ""
echo "Pod Distribution:"
kubectl get pods -A -o json | jq -r '.items[] | select(.status.phase=="Running") | .spec.nodeName' | sort | uniq -c
echo ""
echo "Current Metrics:"
curl -s http://localhost:9105/metrics | grep -E "^optimizer_" | grep -v "#" | sort
echo ""
echo "Recent Optimizer Logs:"
kubectl logs -n energy-optimization deployment/energy-optimizer --tail=20 | grep -E "(Action:|Saving:|Target:|Reason:)"
