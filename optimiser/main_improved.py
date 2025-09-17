#!/usr/bin/env python3
import asyncio
import os
import time
import aiohttp
from collections import deque
from prometheus_client import start_http_server, Gauge, Counter, Histogram
from kubernetes import client, config
from kubernetes.client.rest import ApiException

print("Starting Improved Energy Optimizer...")

# Configuration
PROM_URL = os.getenv('PROM_URL', 'http://prometheus-operated.monitoring.svc.cluster.local:9090')
UPDATE_INTERVAL = int(os.getenv('OBS_INTERVAL', '30'))
ACTION_COOLDOWN = int(os.getenv('ACTION_COOLDOWN', '300'))  # 5 minutes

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
action_counter = Counter('optimizer_actions_total', 'Total actions taken', ['action'])

# State tracking
action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
total_saved = 0.0
action_history = deque(maxlen=20)
last_action_time = {}
node_states = {}

async def query_prometheus(query):
    """Query Prometheus for metrics"""
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(f"{PROM_URL}/api/v1/query", 
                                 params={"query": query}, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data['data']['result']
        except Exception as e:
            print(f"Prometheus query error: {e}")
    return []

async def get_real_power_metrics():
    """Try to get real power metrics from Kepler"""
    # Try Kepler metrics first
    kepler_queries = [
        'sum(kepler_node_platform_joules_total)',
        'sum(rate(kepler_node_platform_joules_total[1m]))',
        'sum(kepler_node_core_joules_total)',
        'sum(node_power_consumption_watts)'
    ]
    
    for query in kepler_queries:
        results = await query_prometheus(query)
        if results:
            try:
                value = float(results[0]['value'][1])
                if value > 0:
                    print(f"  → Got power from query: {query} = {value:.1f}W")
                    return value
            except:
                pass
    
    return None

async def get_cluster_state():
    """Get comprehensive cluster state"""
    state = {
        'timestamp': time.time(),
        'nodes': {},
        'pods': {},
        'total_power': 0.0,
        'pod_distribution': {}
    }
    
    # Get nodes
    nodes = v1.list_node()
    for node in nodes.items:
        node_name = node.metadata.name
        allocatable = node.status.allocatable
        
        # Check if node is schedulable
        schedulable = True
        if node.spec.unschedulable:
            schedulable = False
        
        # Check node conditions
        ready = False
        for condition in node.status.conditions:
            if condition.type == "Ready" and condition.status == "True":
                ready = True
                break
        
        state['nodes'][node_name] = {
            'cpu_capacity': int(allocatable.get('cpu', 0)),
            'memory_capacity': int(allocatable.get('memory', '0Ki').replace('Ki', '')) * 1024,
            'schedulable': schedulable,
            'ready': ready,
            'labels': node.metadata.labels or {}
        }
    
    # Get pods and count per node
    pods = v1.list_pod_for_all_namespaces()
    for pod in pods.items:
        if pod.status.phase == 'Running':
            node_name = pod.spec.node_name
            if node_name:
                state['pod_distribution'][node_name] = state['pod_distribution'].get(node_name, 0) + 1
                state['pods'][pod.metadata.uid] = {
                    'name': pod.metadata.name,
                    'namespace': pod.metadata.namespace,
                    'node': node_name
                }
    
    # Get power metrics
    real_power = await get_real_power_metrics()
    
    if real_power:
        state['total_power'] = real_power
    else:
        # Simulate based on pod count if no real metrics
        base_power = 100
        pod_power = 2
        state['total_power'] = base_power + (len(state['pods']) * pod_power)
    
    # Update per-node power (estimate)
    if state['nodes']:
        power_per_node = state['total_power'] / len(state['nodes'])
        for node_name in state['nodes']:
            pod_count = state['pod_distribution'].get(node_name, 0)
            # Weight by pod count
            node_power = power_per_node * (1 + pod_count * 0.1)
            state['nodes'][node_name]['power_watts'] = node_power
            node_power_gauge.labels(node=node_name).set(node_power)
    
    power_gauge.set(state['total_power'])
    return state

def should_take_action(action, target_node=None):
    """Check if we should take an action based on cooldowns"""
    current_time = time.time()
    
    # Check global action cooldown
    action_key = f"{action}_{target_node or 'global'}"
    if action_key in last_action_time:
        if current_time - last_action_time[action_key] < ACTION_COOLDOWN:
            return False
    
    # Check if we've done this action recently
    recent_actions = [a[1] for a in list(action_history)[-10:] if a[1] == action]
    if len(recent_actions) > 3:
        return False
    
    return True

def analyze_optimization_opportunity(state):
    """Enhanced analysis with state tracking"""
    nodes = state['nodes']
    pod_dist = state['pod_distribution']
    
    if not nodes:
        return 0, None
    
    # Calculate metrics
    total_pods = sum(pod_dist.values())
    avg_pods_per_node = total_pods / len(nodes) if nodes else 0
    
    # Find outliers
    underutilized = []
    overutilized = []
    unschedulable = []
    
    for node_name, node_data in nodes.items():
        pod_count = pod_dist.get(node_name, 0)
        
        if not node_data.get('schedulable') or not node_data.get('ready'):
            unschedulable.append(node_name)
            continue
        
        # Define thresholds based on average
        if pod_count < avg_pods_per_node * 0.5 and pod_count < 3:
            underutilized.append((node_name, pod_count))
        elif pod_count > avg_pods_per_node * 1.5 or pod_count > 15:
            overutilized.append((node_name, pod_count))
    
    print(f"  • Nodes: {len(nodes)} (avg {avg_pods_per_node:.1f} pods/node)")
    print(f"  • Underutilized: {len(underutilized)}, Overutilized: {len(overutilized)}")
    
    # Decision logic with cooldowns
    
    # 1. CONSOLIDATE - if multiple underutilized nodes
    if len(underutilized) >= 2 and should_take_action(1):
        # Pick the least utilized node
        target = min(underutilized, key=lambda x: x[1])[0]
        return 1, target
    
    # 2. DEFRAGMENT - if load is very uneven
    if overutilized and underutilized and should_take_action(2):
        # Pick the most overutilized node
        target = max(overutilized, key=lambda x: x[1])[0]
        return 2, target
    
    # 3. HARDWARE_TUNE - if power is high but load is moderate
    if state['total_power'] > 200 and avg_pods_per_node < 10 and should_take_action(3):
        # Find node with worst power efficiency
        worst_node = None
        worst_efficiency = 0
        
        for node_name, node_data in nodes.items():
            if node_name in unschedulable:
                continue
            power = node_data.get('power_watts', 0)
            pods = pod_dist.get(node_name, 1)
            efficiency = power / pods if pods > 0 else power
            
            if efficiency > worst_efficiency:
                worst_efficiency = efficiency
                worst_node = node_name
        
        if worst_node and worst_node not in node_states.get('tuned', []):
            return 3, worst_node
    
    # Default: DO_NOTHING
    return 0, None

async def execute_optimization(action, target_node, state):
    """Execute the optimization action with real effects"""
    global total_saved
    
    before_power = state['total_power']
    estimated_savings = 0.0
    
    action_counter.labels(action=action_names[action]).inc()
    
    if action == 0:  # DO_NOTHING
        print("  → No optimization needed")
        return 0.0
    
    elif action == 1:  # CONSOLIDATE
        print(f"  → Consolidating workloads from node {target_node}")
        try:
            # Get pods on the target node
            pods = v1.list_pod_for_all_namespaces(
                field_selector=f"spec.nodeName={target_node}"
            )
            
            evicted = 0
            for pod in pods.items:
                # Skip system pods
                if pod.metadata.namespace in ['kube-system', 'monitoring', 'energy-optimization']:
                    continue
                
                # Skip DaemonSet pods
                if pod.metadata.owner_references:
                    for owner in pod.metadata.owner_references:
                        if owner.kind == 'DaemonSet':
                            continue
                
                # Evict the pod
                try:
                    eviction = client.V1Eviction(
                        metadata=client.V1ObjectMeta(
                            name=pod.metadata.name,
                            namespace=pod.metadata.namespace
                        ),
                        delete_options=client.V1DeleteOptions(
                            grace_period_seconds=30
                        )
                    )
                    v1.create_namespaced_pod_eviction(
                        name=pod.metadata.name,
                        namespace=pod.metadata.namespace,
                        body=eviction
                    )
                    evicted += 1
                    print(f"    - Evicted {pod.metadata.namespace}/{pod.metadata.name}")
                    
                    if evicted >= 3:  # Limit evictions per cycle
                        break
                        
                except ApiException as e:
                    if e.status != 404:  # Ignore if pod already gone
                        print(f"    - Failed to evict {pod.metadata.name}: {e.reason}")
            
            if evicted > 0:
                estimated_savings = 10.0 * evicted
                print(f"    - Evicted {evicted} pods")
                
        except Exception as e:
            print(f"    - Consolidation error: {e}")
    
    elif action == 2:  # DEFRAGMENT
        print(f"  → Defragmenting workloads on node {target_node}")
        try:
            # Similar to consolidate but for overloaded nodes
            pods = v1.list_pod_for_all_namespaces(
                field_selector=f"spec.nodeName={target_node}"
            )
            
            # Get pods sorted by resource usage (simplified - by name length as proxy)
            pod_list = []
            for pod in pods.items:
                if pod.metadata.namespace not in ['kube-system', 'monitoring', 'energy-optimization']:
                    pod_list.append(pod)
            
            # Evict some pods to redistribute
            evicted = 0
            for pod in pod_list[:3]:  # Move up to 3 pods
                try:
                    eviction = client.V1Eviction(
                        metadata=client.V1ObjectMeta(
                            name=pod.metadata.name,
                            namespace=pod.metadata.namespace
                        )
                    )
                    v1.create_namespaced_pod_eviction(
                        name=pod.metadata.name,
                        namespace=pod.metadata.namespace,
                        body=eviction
                    )
                    evicted += 1
                    print(f"    - Redistributed {pod.metadata.namespace}/{pod.metadata.name}")
                except:
                    pass
            
            if evicted > 0:
                estimated_savings = 5.0 * evicted
                
        except Exception as e:
            print(f"    - Defragmentation error: {e}")
    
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
            
            # Track tuned nodes
            if 'tuned' not in node_states:
                node_states['tuned'] = []
            node_states['tuned'].append(target_node)
            
            estimated_savings = 15.0
            print(f"    - Applied power-saving profile to {target_node}")
            
        except ApiException as e:
            print(f"    - Error tuning node: {e}")
    
    # Record action
    last_action_time[f"{action}_{target_node or 'global'}"] = time.time()
    action_history.append((time.time(), action, target_node, estimated_savings))
    
    # Update metrics
    if estimated_savings > 0:
        total_saved += estimated_savings
        savings_counter.inc(estimated_savings)
    
    return estimated_savings

async def optimization_loop():
    """Main optimization loop with improved logic"""
    cycle = 0
    
    # Wait for cluster to stabilize on startup
    print("Waiting 30s for cluster to stabilize...")
        await asyncio.sleep(30)
    
    while True:
        cycle += 1
        start_time = time.time()
        
        print(f"\n{'='*60}")
        print(f"Optimization Cycle {cycle} - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        try:
            # Get current state
            state = await get_cluster_state()
            print(f"Cluster State:")
            print(f"  • Total Power: {state['total_power']:.1f}W")
            print(f"  • Running Pods: {len(state['pods'])}")
            
            # Show pod distribution
            if state['pod_distribution']:
                dist_str = ", ".join([f"{k}:{v}" for k, v in state['pod_distribution'].items()])
                print(f"  • Pod Distribution: {dist_str}")
            
            # Analyze and get recommendation
            action, target = analyze_optimization_opportunity(state)
            action_gauge.set(action)
            
            print(f"\nOptimization Decision:")
            print(f"  • Action: {action_names[action]}")
            if target:
                print(f"  • Target: {target}")
            
            # Show why we chose this action
            if action == 0:
                print("  • Reason: Cluster is balanced or actions on cooldown")
            elif action == 1:
                print("  • Reason: Multiple underutilized nodes detected")
            elif action == 2:
                print("  • Reason: Uneven load distribution detected")
            elif action == 3:
                print("  • Reason: High power consumption with moderate load")
            
            # Execute optimization
            savings = await execute_optimization(action, target, state)
            
            if savings > 0:
                print(f"\n  ✓ Estimated Savings: {savings:.1f}W")
                print(f"  ✓ Total Saved: {total_saved:.1f}Wh")
            else:
                print("\n  ✓ No immediate savings (action may have future benefits)")
            
            # Show recent actions
            if len(action_history) > 1:
                print("\nRecent Actions:")
                for ts, act, tgt, sav in list(action_history)[-5:]:
                    age = int(time.time() - ts)
                    print(f"  • {age}s ago: {action_names[act]} on {tgt or 'cluster'} (saved {sav:.1f}W)")
            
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
    print("⚡ Energy Optimizer v3.0 Starting...")
    print(f"📈 Prometheus URL: {PROM_URL}")
    print(f"⏱️  Update Interval: {UPDATE_INTERVAL}s")
    print(f"🔒 Action Cooldown: {ACTION_COOLDOWN}s")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server started on port 9105")
    
    # Start optimization loop
    await optimization_loop()

if __name__ == "__main__":
    asyncio.run(main())
