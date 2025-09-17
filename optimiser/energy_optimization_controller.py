# optimisation/energy_optimization_controller.py
import os
import json
import time
import asyncio
from pathlib import Path
from typing import Dict, Any, Tuple, Optional
import numpy as np
from dataclasses import dataclass, field
from collections import deque
from kubernetes import client
from optimiser.software_actuator import SoftwareActuator
from optimiser.decision_engine import HierarchicalAgent, HierMem, ActionConfig
from optimiser.exporter import Exporter

# Action configuration
ACTION_NAMES = ("DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE", "RIGHT_SIZE_WORKLOADS")
SUGGESTION_DIR = Path("/tmp/k8s_optimizer_suggestions")

# Enhanced logging with structured output
@dataclass
class ActionResult:
    """Structured result from action execution"""
    action: int
    target: Optional[str]
    before_power: float
    after_power: float
    delta_power: float
    execution_time: float
    success: bool
    error: Optional[str] = None
    
    @property
    def saved_energy(self) -> float:
        return max(0, self.delta_power)

class OptimizationController:
    """Energy-aware optimization controller with advanced features"""
    
    def __init__(self, 
                 agent: HierarchicalAgent,
                 data_collector,
                 memory: HierMem,
                 exporter: Exporter,
                 update_timestep: int = 400):
        
        self.agent = agent
        self.sb = data_collector
        self.memory = memory
        self.exp = exporter
        self.update_ts = update_timestep
        
        # Execution state
        self.t = 0
        self.saved_w = 0.0
        self.total_actions = 0
        self.successful_actions = 0
        
        # Action cooldowns to prevent thrashing
        self.action_cooldowns = {i: 0.0 for i in range(4)}
        self.cooldown_period = float(os.getenv("ACTION_COOLDOWN", "300"))  # 5 minutes
        
        # Performance tracking
        self.action_history = deque(maxlen=100)
        self.power_history = deque(maxlen=200)
        self.efficiency_metrics = {
            'power_per_pod': deque(maxlen=50),
            'power_per_cpu': deque(maxlen=50),
            'action_efficiency': {i: deque(maxlen=20) for i in range(4)}
        }
        
                # Kubernetes clients
        self.v1 = client.CoreV1Api()
        self.sw_act = SoftwareActuator(self.v1)
        
        # Action execution strategies
        self.execution_strategies = {
            ActionConfig.CONSOLIDATE: self._execute_consolidation,
            ActionConfig.DEFRAGMENT: self._execute_defragmentation,
            ActionConfig.HARDWARE_TUNE: self._execute_hardware_tuning,
            ActionConfig.DO_NOTHING: self._execute_nothing,
            ActionConfig.RIGHT_SIZE_WORKLOADS: self._execute_right_sizing
        }
        
        # Create suggestion directory
        SUGGESTION_DIR.mkdir(parents=True, exist_ok=True)
        
        # Load configuration
        self.config = self._load_config()
    
    def _load_config(self) -> Dict[str, Any]:
        """Load controller configuration"""
        return {
            'min_power_delta': float(os.getenv('MIN_POWER_DELTA', '10')),  # Watts
            'max_migrations_per_cycle': int(os.getenv('MAX_MIGRATIONS', '3')),
            'consolidation_threshold': float(os.getenv('CONSOLIDATION_THRESHOLD', '0.3')),
            'defrag_threshold': float(os.getenv('DEFRAG_THRESHOLD', '0.7')),
            'energy_weight': float(os.getenv('ENERGY_WEIGHT', '0.8')),
            'stability_weight': float(os.getenv('STABILITY_WEIGHT', '0.2'))
        }
    
    def state_vector(self, state: Dict[str, Any]) -> np.ndarray:
        """Enhanced state vector with energy-specific features"""
        base_vector = self.sb.to_vector(state)
        
        # Add controller-specific features
        additional_features = [
            # Recent action effectiveness
            self._compute_recent_effectiveness(),
            
            # Time since last action of each type
            *[time.time() - self.action_cooldowns[i] for i in range(4)],
            
            # Current efficiency metrics
            self._compute_current_efficiency(state),
            
            # Action diversity score
            self._compute_action_diversity()
        ]
        
        return np.concatenate([base_vector, additional_features])
    
    def _compute_recent_effectiveness(self) -> float:
        """Compute effectiveness of recent actions"""
        if len(self.action_history) < 5:
            return 0.5
        
        recent = list(self.action_history)[-10:]
        successful = sum(1 for a in recent if a.saved_energy > 0)
        return successful / len(recent)
    
    def _compute_current_efficiency(self, state: Dict[str, Any]) -> float:
        """Compute current cluster energy efficiency"""
        total_power = state['cluster_wide']['total_power']
        total_cpu = sum(n['cpu_util'] for n in state['nodes'].values())
        
        if total_cpu < 0.1:
            return 0.0
        
        efficiency = total_power / total_cpu
        self.efficiency_metrics['power_per_cpu'].append(efficiency)
        
        # Normalize against historical efficiency
        if len(self.efficiency_metrics['power_per_cpu']) > 10:
            avg_efficiency = np.mean(self.efficiency_metrics['power_per_cpu'])
            return efficiency / (avg_efficiency + 1e-6)
        
        return 1.0
    
    def _compute_action_diversity(self) -> float:
        """Compute diversity of recent actions"""
        if len(self.action_history) < 10:
            return 0.5
        
        recent_actions = [a.action for a in list(self.action_history)[-20:]]
        unique_actions = len(set(recent_actions))
        return unique_actions / 4.0
    
    def _check_action_feasibility(self, action: int, state: Dict[str, Any]) -> bool:
        """Check if an action is feasible given current state"""
                # Check cooldown
        if time.time() - self.action_cooldowns[action] < self.cooldown_period:
            return False
        
        # Action-specific feasibility checks
        if action == ActionConfig.CONSOLIDATE:
            # Need underutilized nodes
            underutilized = sum(1 for n in state['nodes'].values() 
                               if n['cpu_util'] < self.config['consolidation_threshold'])
            return underutilized >= 2
        
        elif action == ActionConfig.DEFRAGMENT:
            # Need highly utilized nodes
            overutilized = sum(1 for n in state['nodes'].values() 
                              if n['cpu_util'] > self.config['defrag_threshold'])
            return overutilized >= 1
        
        elif action == ActionConfig.HARDWARE_TUNE:
            # Can always tune hardware
            return True
        
        return True  # DO_NOTHING is always feasible
    
    def _suggest(self, fam: int, tgt_idx: int, state: Dict[str, Any]) -> Dict[str, Any]:
        """Create optimized action suggestion"""
        sug = {"action": fam, "target": None, "metadata": {}}
        
        if fam == ActionConfig.DO_NOTHING or not state["nodes"]:
            return sug
        
        # Smart target selection based on action type
        if fam == ActionConfig.CONSOLIDATE:
            # Target the least utilized node with movable pods
            candidates = [
                (name, data) for name, data in state["nodes"].items()
                if data["cpu_util"] < self.config['consolidation_threshold']
                and self._count_movable_pods(name, state) > 0
            ]
            if candidates:
                # Sort by utilization (ascending)
                candidates.sort(key=lambda x: x[1]["cpu_util"])
                sug["target"] = candidates[0][0]
                sug["metadata"]["cpu_util"] = candidates[0][1]["cpu_util"]
        
        elif fam == ActionConfig.DEFRAGMENT:
            # Target the most utilized node
            candidates = [
                (name, data) for name, data in state["nodes"].items()
                if data["cpu_util"] > self.config['defrag_threshold']
            ]
            if candidates:
                # Sort by utilization (descending)
                candidates.sort(key=lambda x: x[1]["cpu_util"], reverse=True)
                sug["target"] = candidates[0][0]
                sug["metadata"]["cpu_util"] = candidates[0][1]["cpu_util"]
        
        elif fam == ActionConfig.HARDWARE_TUNE:
            # Target nodes with high power consumption relative to utilization
            candidates = []
            for name, data in state["nodes"].items():
                if data["cpu_util"] > 0.1:
                    efficiency = data["cpu_power_watts"] / data["cpu_util"]
                    candidates.append((name, efficiency, data))
            
            if candidates:
                # Sort by efficiency (worst first)
                candidates.sort(key=lambda x: x[1], reverse=True)
                sug["target"] = candidates[0][0]
                sug["metadata"]["efficiency"] = candidates[0][1]
        
        # Fallback to round-robin if no smart selection
        if not sug["target"]:
            node_names = list(state["nodes"].keys())
            sug["target"] = node_names[tgt_idx % len(node_names)]
        
        return sug
    
    def _count_movable_pods(self, node: str, state: Dict[str, Any]) -> int:
        """Count pods that can be safely moved from a node"""
        movable = 0
        for pod in state["pods"].values():
            if (pod.get("node") == node and 
                pod.get("namespace") != "kube-system" and
                "DaemonSet" not in str(pod.get("owner", ""))):
                movable += 1
        return movable
    
    async def _execute_nothing(self, sug: Dict[str, Any], state: Dict[str, Any]) -> ActionResult:
        """Execute DO_NOTHING action"""
        power = sum(n["total_power_watts"] for n in state["nodes"].values())
        return ActionResult(
            action=ActionConfig.DO_NOTHING,
            target=None,
            before_power=power,
            after_power=power,
            delta_power=0.0,
            execution_time=0.0,
            success=True
        )
    
    async def _execute_right_sizing(self, sug: dict, state: dict) -> ActionResult:
        """
        Executes the workload right-sizing action by identifying the most
        energy-inefficient pod and annotating its owner Deployment.
        """
        start_time = time.time()
        before_power = sum(n["total_power_watts"] for n in state["nodes"].values())
    
        try:
            # 1. Identify the most inefficient pod to find a target deployment.
            #    Inefficiency is defined as energy consumed per unit of CPU work.
            inefficient_pods = sorted(
                [p for p in state["pods"].values() if p.get("owner", "").startswith("Deployment")],
                key=lambda p: p.get("energy_watts", 0) / (p.get("cpu_millicores", 0) + 1),
                reverse=True
            )
    
            if not inefficient_pods:
                return ActionResult(
                    action=ActionConfig.RIGHT_SIZE_WORKLOADS,
                    target=None,
                    before_power=before_power,
                    after_power=before_power,
                    delta_power=0,
                    execution_time=time.time() - start_time,
                    success=False,
                    error="No suitable deployment-owned pod found to right-size."
                )
    
            # 2. Extract the owner deployment and namespace from the most inefficient pod.
            top_pod = inefficient_pods[0]
            owner_ref = top_pod.get("owner", "Deployment/unknown")
            target_deployment = owner_ref.split('/')[1]
            namespace = top_pod.get("namespace")
            target_id = f"Deployment/{namespace}/{target_deployment}"
    
            # 3. Call the software actuator to perform the action.
            success = self.sw_act.right_size_workload(target_deployment, namespace)
            if not success:
                raise RuntimeError(f"Software actuator failed to annotate {target_id}")
    
            # 4. Wait for the action to potentially take effect (e.g., pod restart).
            await asyncio.sleep(60)
    
            # 5. Get the new state and measure the power after the action.
            new_state = await self.sb.get_cluster_state()
            after_power = sum(n["total_power_watts"] for n in new_state["nodes"].values())
    
            return ActionResult(
                action=ActionConfig.RIGHT_SIZE_WORKLOADS,
                target=target_id,
                before_power=before_power,
                after_power=after_power,
                delta_power=before_power - after_power,
                execution_time=time.time() - start_time,
                success=True
            )

        except Exception as e:
            return ActionResult(
                action=ActionConfig.RIGHT_SIZE_WORKLOADS,
                target=sug.get("target"),
                before_power=before_power,
                after_power=before_power,
                delta_power=0,
                execution_time=time.time() - start_time,
                success=False,
                error=str(e)
            )
        
    async def _execute_consolidation(self, sug: Dict[str, Any], state: Dict[str, Any]) -> ActionResult:
        """Execute pod consolidation"""
                start_time = time.time()
        node = sug.get("target")
        
        if not node:
            return ActionResult(
                action=ActionConfig.CONSOLIDATE,
                target=None,
                before_power=0,
                after_power=0,
                delta_power=0,
                execution_time=0,
                success=False,
                error="No target node"
            )
        
        before_power = sum(n["total_power_watts"] for n in state["nodes"].values())
        
        try:
            # Get pods on target node
            pods = [p for p in state["pods"].values() 
                   if p.get("node") == node and p.get("namespace") != "kube-system"]
            
            # Sort by CPU usage (consolidate smallest first)
            pods.sort(key=lambda p: p.get("cpu_millicores", 0))
            
            # Evict up to max_migrations pods
            evicted = 0
            for pod in pods[:self.config['max_migrations_per_cycle']]:
                if "DaemonSet" not in str(pod.get("owner", "")):
                    self.sw_act.evict_pod(pod["name"], pod["namespace"])
                    evicted += 1
            
            # Wait for migrations to complete
            await asyncio.sleep(30)
            
            # Get new state
            new_state = await self.sb.get_cluster_state()
            after_power = sum(n["total_power_watts"] for n in new_state["nodes"].values())
            
            return ActionResult(
                action=ActionConfig.CONSOLIDATE,
                target=node,
                before_power=before_power,
                after_power=after_power,
                delta_power=before_power - after_power,
                execution_time=time.time() - start_time,
                success=True
            )
            
        except Exception as e:
            return ActionResult(
                action=ActionConfig.CONSOLIDATE,
                target=node,
                before_power=before_power,
                after_power=before_power,
                delta_power=0,
                execution_time=time.time() - start_time,
                success=False,
                error=str(e)
            )
    
    async def _execute_defragmentation(self, sug: Dict[str, Any], state: Dict[str, Any]) -> ActionResult:
        """Execute workload defragmentation"""
        start_time = time.time()
        node = sug.get("target")
        
        if not node:
            return ActionResult(
                action=ActionConfig.DEFRAGMENT,
                target=None,
                before_power=0,
                after_power=0,
                delta_power=0,
                execution_time=0,
                success=False,
                error="No target node"
            )
        
        before_power = sum(n["total_power_watts"] for n in state["nodes"].values())
        
        try:
            # Get pods on overloaded node
            pods = [p for p in state["pods"].values() 
                   if p.get("node") == node and p.get("namespace") != "kube-system"]
            
            # Sort by CPU usage (move largest first for defragmentation)
            pods.sort(key=lambda p: p.get("cpu_millicores", 0), reverse=True)
            
            # Evict high-CPU pods to spread load
            evicted = 0
            for pod in pods[:self.config['max_migrations_per_cycle']]:
                if "DaemonSet" not in str(pod.get("owner", "")):
                    self.sw_act.evict_pod(pod["name"], pod["namespace"])
                    evicted += 1
            
            # Wait for redistribution
            await asyncio.sleep(45)
            
            # Get new state
            new_state = await self.sb.get_cluster_state()
            after_power = sum(n["total_power_watts"] for n in new_state["nodes"].values())
            
            return ActionResult(
                action=ActionConfig.DEFRAGMENT,
                target=node,
                before_power=before_power,
                after_power=after_power,
                                delta_power=before_power - after_power,
                execution_time=time.time() - start_time,
                success=True
            )
            
        except Exception as e:
            return ActionResult(
                action=ActionConfig.DEFRAGMENT,
                target=node,
                before_power=before_power,
                after_power=before_power,
                delta_power=0,
                execution_time=time.time() - start_time,
                success=False,
                error=str(e)
            )
    
    async def _execute_hardware_tuning(self, sug: Dict[str, Any], state: Dict[str, Any]) -> ActionResult:
        """Execute hardware tuning action"""
        start_time = time.time()
        node = sug.get("target")
        
        if not node:
            return ActionResult(
                action=ActionConfig.HARDWARE_TUNE,
                target=None,
                before_power=0,
                after_power=0,
                delta_power=0,
                execution_time=0,
                success=False,
                error="No target node"
            )
        
        before_power = sum(n["total_power_watts"] for n in state["nodes"].values())
        
        try:
            # Apply power-saving label
            patch = {"metadata": {"labels": {"optimiser/tune": "cpusave"}}}
            self.v1.patch_node(node, patch)
            
            # Wait for tuning to take effect
            await asyncio.sleep(20)
            
            # Get new state
            new_state = await self.sb.get_cluster_state()
            after_power = sum(n["total_power_watts"] for n in new_state["nodes"].values())
            
            return ActionResult(
                action=ActionConfig.HARDWARE_TUNE,
                target=node,
                before_power=before_power,
                after_power=after_power,
                delta_power=before_power - after_power,
                execution_time=time.time() - start_time,
                success=True
            )
            
        except Exception as e:
            return ActionResult(
                action=ActionConfig.HARDWARE_TUNE,
                target=node,
                before_power=before_power,
                after_power=before_power,
                delta_power=0,
                execution_time=time.time() - start_time,
                success=False,
                error=str(e)
            )
    
    async def _execute(self, sug: Dict[str, Any], state: Dict[str, Any]) -> ActionResult:
        """Execute action with appropriate strategy"""
        action = sug["action"]
        
        # Check feasibility
        if not self._check_action_feasibility(action, state):
            return ActionResult(
                action=action,
                target=sug.get("target"),
                before_power=sum(n["total_power_watts"] for n in state["nodes"].values()),
                after_power=sum(n["total_power_watts"] for n in state["nodes"].values()),
                delta_power=0,
                execution_time=0,
                success=False,
                error="Action not feasible due to cooldown or state constraints"
            )
        
        # Execute action
        strategy = self.execution_strategies.get(action)
        if strategy:
            result = await strategy(sug, state)
        else:
            result = await self._execute_nothing(sug, state)
        
        # Update cooldown
        if result.success:
            self.action_cooldowns[action] = time.time()
        
        # Record result
        self.action_history.append(result)
        self.total_actions += 1
        if result.success and result.saved_energy > 0:
            self.successful_actions += 1
        
        # Update efficiency metrics
        if action in self.efficiency_metrics['action_efficiency']:
            efficiency = result.saved_energy / (result.execution_time + 1)
            self.efficiency_metrics['action_efficiency'][action].append(efficiency)
        
        return result
    
        def _compute_reward(self, result: ActionResult, state_after: dict) -> float:
        """
        Calculates a reward based on the efficiency context of the action.
        """
        power_before = result.before_power
        power_after = result.after_power
        power_saved = power_before - power_after

        if power_before == 0 or power_saved < 1.0: # Ignore trivial changes
            return -0.01 # Small penalty for taking a useless action

        # Factor 1: Percentage of power saved (more significant savings are better)
        relative_saving = power_saved / power_before

        # Factor 2: Cluster state after action (lower utilization is better)
        # We reward actions that save power while leaving the cluster in a less stressed state.
        cpu_utils_after = [n.get('cpu_util', 0) for n in state_after['nodes'].values()]
        avg_cpu_after = np.mean(cpu_utils_after) if cpu_utils_after else 0
        
        # The reward is the relative saving, scaled down by how busy the cluster is.
        # An action that saves 10% power on an idle cluster is better than one that saves 10% on a busy one.
        reward = relative_saving / (avg_cpu_after + 0.1) # Add 0.1 to avoid division by zero

        # Apply penalty for action costs
        reward -= self.agent.action_config.costs.get(result.action, 0) * 0.01

        return reward
    
    async def run_loop_async(self, observation_interval: int = 30, action_settle_time: int = 90):
        """Main optimization loop with enhanced monitoring"""
        
        print("⚡ Energy Optimizer Started")
        print(f"📊 Configuration: {json.dumps(self.config, indent=2)}")
        
        while True:
            try:
                self.t += 1
                loop_start = time.time()
                
                # Get current state
                st = await self.sb.get_cluster_state()
                vec = self.state_vector(st)
                
                # Record current power
                current_power = st['cluster_wide']['total_power']
                self.power_history.append((time.time(), current_power))
                
                # Agent decision
                fam, tgt = self.agent.select(vec, self.memory)
                sug = self._suggest(fam, tgt, st)
                
                # Enhanced logging
                self._log_cycle_start(self.t, sug, st)
                
                # Execute action
                result = await self._execute(sug, st)
                
                # Get post-action state
                st_after = await self.sb.get_cluster_state()
                
                # Compute reward
                reward = self._compute_reward(result, st_after)
                
                # Update memory
                self.memory.high.rewards.append(reward)
                self.memory.low.rewards.append(reward)
                self.memory.high.is_terminals.append(False)
                self.memory.low.is_terminals.append(False)
                
                # Update cumulative savings
                if result.saved_energy > 0:
                    self.saved_w += result.saved_energy
                
                # Log results
                self._log_cycle_results(result, reward, st_after)
                
                # Export metrics
                self._export_metrics(result, st_after)
                
                # Periodic model update
                if self.t % self.update_ts == 0:
                    print(f"\n🔄 Updating model (cycle {self.t})...")
                    await asyncio.to_thread(self.agent.update, self.memory)
                    self._log_performance_summary()
                
                # Sleep until next observation
                loop_duration = time.time() - loop_start
                sleep_time = max(0, observation_interval - loop_duration)
                await asyncio.sleep(sleep_time)
                
            except Exception as e:
                print(f"❌ Error in optimization loop: {e}")
                await asyncio.sleep(observation_interval)
    
    def _log_cycle_start(self, cycle: int, suggestion: Dict[str, Any], state: Dict[str, Any]):
        """Log cycle start information"""
        print(f"\n{'='*60}")
        print(f"🔄 Cycle {cycle} - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"📊 Cluster State:")
                print(f"   • Nodes: {state['cluster_wide']['total_nodes']} (Ready: {state['cluster_wide']['ready_nodes']})")
        print(f"   • Pods: {state['cluster_wide']['total_pods']}")
        print(f"   • Total Power: {state['cluster_wide']['total_power']:.1f}W")
        print(f"   • Avg CPU Util: {np.mean([n['cpu_util'] for n in state['nodes'].values()]):.1%}")
        print(f"   • Energy Efficiency: {state['cluster_wide'].get('avg_efficiency', 0):.2f} W/CPU%")
        
        action_name = ACTION_NAMES[suggestion['action']]
        print(f"\n🎯 Action: {action_name}")
        if suggestion.get('target'):
            print(f"   • Target: {suggestion['target']}")
            for key, value in suggestion.get('metadata', {}).items():
                print(f"   • {key}: {value:.2f}")
    
    def _log_cycle_results(self, result: ActionResult, reward: float, state_after: Dict[str, Any]):
        """Log cycle results with color coding"""
        print(f"\n📈 Results:")
        print(f"   • Execution Time: {result.execution_time:.1f}s")
        print(f"   • Power Before: {result.before_power:.1f}W")
        print(f"   • Power After: {result.after_power:.1f}W")
        
        if result.saved_energy > 0:
            print(f"   • ✅ Energy Saved: {result.saved_energy:.1f}W")
            print(f"   • 💰 Cumulative Savings: {self.saved_w:.1f}Wh")
        elif result.saved_energy < 0:
            print(f"   • ⚠️  Energy Increased: {abs(result.saved_energy):.1f}W")
        else:
            print(f"   • ➖ No Energy Change")
        
        print(f"   • 🎲 Reward: {reward:.3f}")
        
        if not result.success:
            print(f"   • ❌ Error: {result.error}")
    
    def _log_performance_summary(self):
        """Log comprehensive performance summary"""
        print(f"\n{'='*60}")
        print(f"📊 PERFORMANCE SUMMARY (Last {self.update_ts} cycles)")
        print(f"{'='*60}")
        
        # Overall metrics
        success_rate = self.successful_actions / max(1, self.total_actions)
        print(f"✅ Success Rate: {success_rate:.1%} ({self.successful_actions}/{self.total_actions})")
        print(f"💰 Total Energy Saved: {self.saved_w:.1f} Wh")
        
        # Action distribution
        print(f"\n📈 Action Distribution:")
        total_actions = sum(self.agent.performance_stats['action_distribution'].values())
        for action_id, count in self.agent.performance_stats['action_distribution'].items():
            pct = count / max(1, total_actions) * 100
            print(f"   • {ACTION_NAMES[action_id]}: {count} ({pct:.1f}%)")
        
        # Efficiency trends
        if self.efficiency_metrics['power_per_cpu']:
            recent_eff = list(self.efficiency_metrics['power_per_cpu'])[-20:]
            print(f"\n⚡ Efficiency Metrics:")
            print(f"   • Current: {recent_eff[-1]:.2f} W/CPU%")
            print(f"   • Average: {np.mean(recent_eff):.2f} W/CPU%")
            print(f"   • Best: {min(recent_eff):.2f} W/CPU%")
        
        # Cache performance
        cache_stats = self.sb.get_cache_stats()
        print(f"\n💾 Cache Performance:")
        print(f"   • Hit Rate: {cache_stats['hit_rate']:.1%}")
        print(f"   • Cache Size: {cache_stats['cache_size']}")
    
    def _export_metrics(self, result: ActionResult, state: Dict[str, Any]):
        """Export metrics to Prometheus"""
        # Basic metrics
        self.exp.record(
            before=result.before_power,
            after=result.after_power,
            action_id=result.action
        )
        
        # Extended metrics
        self.exp.record_efficiency(
            state['cluster_wide'].get('avg_efficiency', 0)
        )
        
        self.exp.record_action_stats(
            success_rate=self.successful_actions / max(1, self.total_actions),
            total_actions=self.total_actions,
            cumulative_savings=self.saved_w
        )
        
        # Per-action efficiency metrics
        for action_id, efficiencies in self.efficiency_metrics['action_efficiency'].items():
            if efficiencies:
                self.exp.record_action_efficiency(
                    action_id=action_id,
                    efficiency=np.mean(list(efficiencies))
                )
