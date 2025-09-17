#!/usr/bin/env python3
import asyncio
import os
import time
from prometheus_client import start_http_server, Gauge, Counter

print("Starting Energy Optimizer with K8s integration...")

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
    k8s_available = True
except Exception as e:
    print(f"Kubernetes setup error: {e}")
    v1 = None
    k8s_available = False

# Metrics
power_gauge = Gauge('optimizer_power_watts', 'Current power consumption')
action_gauge = Gauge('optimizer_last_action', 'Last action taken')
nodes_gauge = Gauge('optimizer_nodes_count', 'Number of nodes')
pods_gauge = Gauge('optimizer_pods_count', 'Number of pods')
cycles_counter = Counter('optimizer_cycles_total', 'Total optimization cycles')
errors_counter = Counter('optimizer_errors_total', 'Total errors')

async def get_cluster_state():
    """Get basic cluster state"""
    state = {
        'nodes': 0,
        'pods': 0,
        'ready_nodes': 0,
        'running_pods': 0
    }
    
    if not k8s_available:
        return state
    
    try:
        # Get nodes
        nodes = v1.list_node()
        state['nodes'] = len(nodes.items)
        
        # Count ready nodes
        for node in nodes.items:
            for condition in node.status.conditions:
                if condition.type == "Ready" and condition.status == "True":
                    state['ready_nodes'] += 1
                    break
        
        # Get pods
        pods = v1.list_pod_for_all_namespaces()
        state['pods'] = len(pods.items)
        
        # Count running pods
        for pod in pods.items:
            if pod.status.phase == "Running":
                state['running_pods'] += 1
                
    except Exception as e:
        print(f"Error getting cluster state: {e}")
        errors_counter.inc()
    
    return state

async def main():
    print("⚡ Energy Optimizer Starting (with K8s)...")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server started on port 9105")
    
    # Check Prometheus URL
    prom_url = os.getenv('PROM_URL', 'Not configured')
    print(f"📈 Prometheus URL: {prom_url}")
    
    cycle = 0
    while True:
        cycle += 1
        cycles_counter.inc()
        
        print(f"\n{'='*50}")
        print(f"Cycle {cycle} - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        # Get cluster state
        state = await get_cluster_state()
        print(f"Cluster: {state['ready_nodes']}/{state['nodes']} nodes, {state['running_pods']}/{state['pods']} pods")
        
        # Update metrics
        nodes_gauge.set(state['nodes'])
        pods_gauge.set(state['pods'])
        
        # Simulate power based on pod count
        simulated_power = 100 + (state['running_pods'] * 2)
        power_gauge.set(simulated_power)
        print(f"Simulated Power: {simulated_power}W")
        
        # Simulate action
        action = cycle % 4
        action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
        action_gauge.set(action)
        print(f"Action: {action_names[action]}")
        
        await asyncio.sleep(30)

if __name__ == "__main__":
    asyncio.run(main())
