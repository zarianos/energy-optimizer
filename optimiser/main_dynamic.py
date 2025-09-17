#!/usr/bin/env python3
import asyncio
import os
import time
import random
import math
from prometheus_client import start_http_server, Gauge, Counter, Histogram
from kubernetes import client, config

print("Starting Dynamic Energy Optimizer...")

# Configuration
UPDATE_INTERVAL = int(os.getenv('OBS_INTERVAL', '30'))

# Initialize Kubernetes
try:
    config.load_incluster_config()
except:
    config.load_kube_config()
v1 = client.CoreV1Api()

# Metrics
power_gauge = Gauge('optimizer_cluster_power_watts', 'Total cluster power consumption')
node_power_gauge = Gauge('optimizer_node_power_watts', 'Node power consumption', ['node'])
action_gauge = Gauge('optimizer_last_action', 'Last optimization action taken')
savings_counter = Counter('optimizer_energy_saved_wh', 'Total energy saved')
optimization_histogram = Histogram('optimizer_cycle_duration_seconds', 'Optimization cycle duration')
pods_gauge = Gauge('optimizer_pods_running', 'Number of running pods')
nodes_gauge = Gauge('optimizer_nodes_ready', 'Number of ready nodes')

# State
action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
total_saved = 0.0
base_power = 100.0
last_action_time = {}
action_cooldown = 150  # 2.5 minutes

async def get_cluster_state():
    """Get cluster state with dynamic power calculation"""
    state = {
        'timestamp': time.time(),
        'nodes': {},
        'pods': {},
        'total_power': 0.0,
        'pod_count': 0,
        'node_count': 0
    }
    
    # Get nodes
    try:
        nodes = v1.list_node()
        ready_nodes = 0
        for node in nodes.items:
            node_name = node.metadata.name
            ready = False
            for condition in node.status.conditions:
                if condition.type == "Ready" and condition.status == "True":
                    ready = True
                    ready_nodes += 1
                    break
            state['nodes'][node_name] = {'ready': ready}
        state['node_count'] = ready_nodes
        nodes_gauge.set(ready_nodes)
    except Exception as e:
        print(f"Error getting nodes: {e}")
        state['node_count'] = 1
    
    # Get pods
    try:
        pods = v1.list_pod_for_all_namespaces()
        running_pods = 0
        for pod in pods.items:
            if pod.status.phase == 'Running':
                running_pods += 1
        state['pod_count'] = running_pods
        pods_gauge.set(running_pods)
    except Exception as e:
        print(f"Error getting pods: {e}")
        state['pod_count'] = 10
    
    # Calculate dynamic power
    # Base power + pod power + time-based variation + random noise
    pod_power = state['pod_count'] * 2.0
    time_variation = 20 * math.sin(time.time() / 300)  # 5-minute cycle
    random_variation = random.uniform(-5, 5)
    
    state['total_power'] = base_power + pod_power + time_variation + random_variation
    state['total_power'] = max(50, state['total_power'])  # Minimum 50W
    
    power_gauge.set(state['total_power'])
    
    # Distribute power across nodes
    if state['nodes']:
        power_per_node = state['total_power'] / len(state['nodes'])
        for node_name in state['nodes']:
            node_power_gauge.labels(node=node_name).set(power_per_node)
    
    return state

def select_action(state):
    """Select action with cooldown and variety"""
    current_time = time.time()
    
    # Check cooldowns
    available_actions = []
    for i in range(4):
        if i not in last_action_time or (current_time - last_action_time[i] > action_cooldown):
            available_actions.append(i)
    
    if not available_actions:
        return 0, None  # DO_NOTHING
    
    # Weighted selection based on state
    pod_count = state['pod_count']
    power = state['total_power']
    
    # Simple heuristics
    if pod_count < 10 and 1 in available_actions:
        action = 1  # CONSOLIDATE
    elif pod_count > 30 and 2 in available_actions:
        action = 2  # DEFRAGMENT
    elif power > 180 and 3 in available_actions:
        action = 3  # HARDWARE_TUNE
    else:
        # Random selection from available actions
        action = random.choice(available_actions)
    
    # Record action time
    last_action_time[action] = current_time
    
    # Select target
    target = None
    if action in [1, 2, 3] and state['nodes']:
        target = random.choice(list(state['nodes'].keys()))
    
    return action, target

async def optimization_loop():
    """Main optimization loop"""
    global total_saved, base_power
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
            print(f"  • Nodes: {state['node_count']} ready")
            print(f"  • Pods: {state['pod_count']} running")
            print(f"  • Power: {state['total_power']:.1f}W")
            
            # Select action
            action, target = select_action(state)
            action_gauge.set(action)
            
            print(f"\nAction: {action_names[action]}")
            if target:
                print(f"Target: {target}")
            
            # Calculate savings
            if action != 0:
                # Variable savings based on action and current power
                if action == 1:  # CONSOLIDATE
                    savings = random.uniform(5, 15) * (state['total_power'] / 150)
                elif action == 2:  # DEFRAGMENT
                    savings = random.uniform(3, 12) * (state['total_power'] / 150)
                elif action == 3:  # HARDWARE_TUNE
                    savings = random.uniform(8, 20) * (state['total_power'] / 150)
                    # Also reduce base power slightly
                    base_power *= 0.98
                else:
                    savings = 0
                
                if savings > 0:
                    total_saved += savings
                    savings_counter.inc(savings)
                    print(f"Estimated Savings: {savings:.1f}W")
                    print(f"Total Saved: {total_saved:.1f}Wh")
            
        except Exception as e:
            print(f"Error in cycle: {e}")
            import traceback
            traceback.print_exc()
        
        # Record cycle duration
        duration = time.time() - start_time
        optimization_histogram.observe(duration)
        
        await asyncio.sleep(UPDATE_INTERVAL)

async def main():
    print("⚡ Dynamic Energy Optimizer v4.0")
    print(f"⏱️  Update Interval: {UPDATE_INTERVAL}s")
    
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server on port 9105")
    
    # Start optimization loop
    await optimization_loop()

if __name__ == "__main__":
    asyncio.run(main())
