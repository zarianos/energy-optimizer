#!/usr/bin/env python3
import asyncio
import os
import time
from prometheus_client import start_http_server, Gauge, Counter

# Try kubernetes import
try:
    from kubernetes import client, config
    print("Kubernetes import successful")
    try:
        config.load_incluster_config()
        print("In-cluster config loaded")
    except:
        config.load_kube_config()
        print("Local kubeconfig loaded")
    v1 = client.CoreV1Api()
except Exception as e:
    print(f"Kubernetes setup error: {e}")
    v1 = None

# Metrics
power_gauge = Gauge('optimizer_power_watts', 'Current power consumption')
action_gauge = Gauge('optimizer_last_action', 'Last action taken')
nodes_gauge = Gauge('optimizer_nodes_count', 'Number of nodes')
pods_gauge = Gauge('optimizer_pods_count', 'Number of pods')

async def main():
    print("⚡ Energy Optimizer Starting (Step 2)...")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server started on port 9105")
    
    cycle = 0
    while True:
        cycle += 1
        print(f"\nCycle {cycle}: Running optimization...")
        
        # Try to get cluster info
        if v1:
            try:
                nodes = v1.list_node()
                pods = v1.list_pod_for_all_namespaces()
                node_count = len(nodes.items)
                pod_count = len(pods.items)
                print(f"  Nodes: {node_count}, Pods: {pod_count}")
                nodes_gauge.set(node_count)
                pods_gauge.set(pod_count)
            except Exception as e:
                print(f"  Error getting cluster info: {e}")
        
        # Simulate metrics
        power_gauge.set(100 + (cycle % 10))
        action_gauge.set(cycle % 4)
        
        await asyncio.sleep(30)

if __name__ == "__main__":
    asyncio.run(main())
