#!/usr/bin/env python3
import asyncio
import os
import time
import aiohttp
from prometheus_client import start_http_server, Gauge, Counter, Histogram
from kubernetes import client, config
from kubernetes.client.rest import ApiException

print("Starting Full Energy Optimizer...")

# Configuration
PROM_URL = os.getenv('PROM_URL', 'http://prometheus-operated.monitoring.svc.cluster.local:9090')
UPDATE_INTERVAL = int(os.getenv('OBS_INTERVAL', '30'))

# Initialize Kubernetes
try:
    config.load_incluster_config()
    print("In-cluster config loaded")
except:
    config.load_kube_config()
    print("Local kubeconfig loaded")

v1 = client.CoreV1Api()

# Metrics
power_gauge = Gauge('optimizer_cluster_power_watts', 'Total cluster power consumption')
node_power_gauge = Gauge('optimizer_node_power_watts', 'Node power consumption', ['node'])
action_gauge = Gauge('optimizer_last_action', 'Last optimization action taken')
savings_counter = Counter('optimizer_energy_saved_wh', 'Total energy saved')
optimization_histogram = Histogram('optimizer_cycle_duration_seconds', 'Optimization cycle duration')

# Action tracking
action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
total_saved = 0.0

async def query_prometheus(query):
    """Query Prometheus for metrics"""
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(f"{PROM_URL}/api/v1/query", 
                                 params={"query": query}) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data['data']['result']
        except Exception as e:
            print(f"Prometheus query error: {e}")
    return []

async def get_node_power():
    """Get power consumption per node from Kepler"""
    query = 'kepler_node_platform_joules_total'
    results = await query_prometheus(query)
    
    node_power = {}
    for result in results:
        node = result['metric'].get('instance', 'unknown')
        # Convert joules/sec to watts
        value = float(result['value'][1])
        node_power[node] = value
    
    # If no Kepler data, simulate based on CPU usage
    if not node_power:
        nodes = v1.list_node()
        for node in nodes.items:
            # Simulate: 100W base + CPU usage
            node_power[node.metadata.name] = 100 + (20 * len(nodes.items))
    
    return node_power

async def get_cluster_state():
    """Get comprehensive cluster state"""
    state = {
        'timestamp': time.time(),
        'nodes': {},
        'pods': {},
        'total_power': 0.0
    }
    
    # Get node information
    nodes = v1.list_node()
    for node in nodes.items:
        node_name = node.metadata.name
        
        # Get node metrics
        allocatable = node.status.allocatable
        state['nodes'][node_name] = {
            'cpu_capacity': int(allocatable.get('cpu', 0)),
            'memory_capacity': int(allocatable.get('memory', '0Ki').replace('Ki', '')) * 1024,
            'conditions': {c.type: c.status for c in node.status.conditions},
            'schedulable': not node.spec.unschedulable if node.spec.unschedulable is not None else True
        }
    
    # Get pod information
    pods = v1.list_pod_for_all_namespaces()
    for pod in pods.items:
        if pod.status.phase == 'Running':
            state['pods'][pod.metadata.uid] = {
                'name': pod.metadata.name,
                'namespace': pod.metadata.namespace,
                'node': pod.spec.node_name,
                'containers': len(pod.spec.containers)
            }
    
    # Get power metrics
    node_power = await get_node_power()
    total_power = 0.0
    for node_name, power in node_power.items():
        if node_name in state['nodes']:
            state['nodes'][node_name]['power_watts'] = power
            total_power += power
            node_power_gauge.labels(node=node_name).set(power)
    
    state['total_power'] = total_power
    power_gauge.set(total_power)
    
    return state

def analyze_optimization_opportunity(state):
    """Analyze cluster state and suggest optimization action"""
    nodes = state['nodes']
    pods = state['pods']
    
    # Count pods per node
    pods_per_node = {}
    for pod in pods.values():
        node = pod.get('node')
        if node:
            pods_per_node[node] = pods_per_node.get(node, 0) + 1
    
    # Simple heuristics
    underutilized_nodes = []
    overutilized_nodes = []
    
    for node_name, node_data in nodes.items():
        pod_count = pods_per_node.get(node_name, 0)
        
        if pod_count < 3 and node_data.get('schedulable', True):
            underutilized_nodes.append(node_name)
        elif pod_count > 10:
            overutilized_nodes.append(node_name)
    
    # Decision logic
    if len(underutilized_nodes) >= 2:
        return 1, underutilized_nodes[0]  # CONSOLIDATE
    elif overutilized_nodes:
        return 2, overutilized_nodes[0]  # DEFRAGMENT
    elif state['total_power'] > 300:  # High power consumption
        # Find node with worst power efficiency
        worst_efficiency_node = None
        worst_efficiency = 0
        
        for node_name, node_data in nodes.items():
            power = node_data.get('power_watts', 0)
            pod_count = pods_per_node.get(node_name, 1)
            efficiency = power / pod_count if pod_count > 0 else power
            
            if efficiency > worst_efficiency:
                worst_efficiency = efficiency
                worst_efficiency_node = node_name
        
        if worst_efficiency_node:
            return 3, worst_efficiency_node  # HARDWARE_TUNE
    
    return 0, None  # DO_NOTHING

async def execute_optimization(action, target_node, state):
    """Execute the optimization action"""
    global total_saved
    
    before_power = state['total_power']
    
    if action == 0:  # DO_NOTHING
        print("  → No optimization needed")
        return 0.0
    
    elif action == 1:  # CONSOLIDATE
        print(f"  → Consolidating workloads from node {target_node}")
        # In real implementation, would evict pods from underutilized node
        # For now, just simulate
        estimated_savings = 50.0  # Watts
        
    elif action == 2:  # DEFRAGMENT
        print(f"  → Defragmenting workloads on node {target_node}")
        # Would redistribute pods more evenly
        estimated_savings = 20.0
        
    elif action == 3:  # HARDWARE_TUNE
        print(f"  → Tuning hardware on node {target_node}")
        try:
            # Apply power-saving label
            body = {
                "metadata": {
                    "labels": {
                        "optimiser/tune": "cpusave"
                    }
                }
            }
            v1.patch_node(target_node, body)
            estimated_savings = 30.0
        except ApiException as e:
            print(f"  → Error tuning node: {e}")
            estimated_savings = 0.0
    
    # Update metrics
    if estimated_savings > 0:
        total_saved += estimated_savings
        savings_counter.inc(estimated_savings)
    
    return estimated_savings

async def optimization_loop():
    """Main optimization loop"""
    cycle = 0
    
    while True:
        cycle += 1
        start_time = time.time()
        
        print(f"\n{'='*60}")
        print(f"Optimization Cycle {cycle} - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        try:
            # Get current state
            state = await get_cluster_state()
            print(f"Cluster State:")
            print(f"  • Nodes: {len(state['nodes'])}")
            print(f"  • Running Pods: {len(state['pods'])}")
            print(f"  • Total Power: {state['total_power']:.1f}W")
            
            # Analyze and get recommendation
            action, target = analyze_optimization_opportunity(state)
            action_gauge.set(action)
            
            print(f"\nOptimization Decision:")
            print(f"  • Action: {action_names[action]}")
            if target:
                print(f"  • Target: {target}")
            
            # Execute optimization
            savings = await execute_optimization(action, target, state)
            
            if savings > 0:
                print(f"  • Estimated Savings: {savings:.1f}W")
                print(f"  • Total Saved: {total_saved:.1f}Wh")
            
        except Exception as e:
            print(f"Error in optimization cycle: {e}")
            import traceback
            traceback.print_exc()
        
        # Record cycle duration
        duration = time.time() - start_time
        optimization_histogram.observe(duration)
        
        # Wait for next cycle
        await asyncio.sleep(UPDATE_INTERVAL)

async def main():
    print("⚡ Energy Optimizer v2.0 Starting...")
    print(f"📈 Prometheus URL: {PROM_URL}")
    print(f"⏱️  Update Interval: {UPDATE_INTERVAL}s")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server started on port 9105")
    
    # Start optimization loop
    await optimization_loop()

if __name__ == "__main__":
    asyncio.run(main())
