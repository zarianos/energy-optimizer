#!/bin/bash

echo "=== Testing Optimization Scenarios ==="

# Scenario 1: Many small pods (fragmentation)
echo "Scenario 1: Creating fragmented workload"
for i in {1..10}; do
    kubectl run small-pod-$i --image=busybox --command -- sleep 3600 &
done
wait
sleep 30

echo "Checking if optimizer suggests DEFRAGMENT action..."
curl -s http://localhost:9105/metrics | grep "optimizer_last_action"

# Scenario 2: Underutilized cluster (consolidation)
echo ""
echo "Scenario 2: Creating underutilized workload"
kubectl create deployment sparse --image=nginx --replicas=2
kubectl set resources deployment sparse --requests=cpu=10m,memory=10Mi

sleep 30
echo "Checking if optimizer suggests CONSOLIDATE action..."
curl -s http://localhost:9105/metrics | grep "optimizer_last_action"

# Cleanup
kubectl delete deployment sparse
kubectl delete pod -l run=small-pod --all-namespaces
