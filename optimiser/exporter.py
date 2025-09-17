# optimisation/exporter.py
from prometheus_client import Gauge, Counter, Histogram, Info, start_http_server
import time

class Exporter:
    """Enhanced Prometheus exporter for energy optimization metrics"""
    
    def __init__(self, port=9105):
        # Power metrics
        self.power_before = Gauge("optimiser_power_before_watts", "Power before action")
        self.power_after = Gauge("optimiser_power_after_watts", "Power after action")
        self.power_delta = Gauge("optimiser_power_delta_watts", "Power change from action")
        
        # Cumulative metrics
        self.savings_total = Counter("optimiser_energy_saved_total_wh", "Total energy saved")
        self.actions_total = Counter("optimiser_actions_total", "Total actions", ["action_type", "success"])
        
        # Efficiency metrics
        self.cluster_efficiency = Gauge("optimiser_cluster_efficiency", "Watts per CPU percent")
        self.node_efficiency = Gauge("optimiser_node_efficiency", "Node power efficiency", ["node"])
        
        # Action performance
        self.action_duration = Histogram(
            "optimiser_action_duration_seconds",
            "Action execution duration",
            ["action_type"],
            buckets=[5, 10, 20, 30, 60, 90, 120, 180]
        )
        
        self.action_effectiveness = Gauge(
            "optimiser_action_effectiveness",
            "Energy saved per second of execution",
            ["action_type"]
        )
        
        # System metrics
        self.success_rate = Gauge("optimiser_success_rate", "Action success rate")
        self.last_action = Gauge("optimiser_last_action_id", "Last action type ID")
        self.last_action_time = Gauge("optimiser_last_action_timestamp", "Last action timestamp")
        
        # Model metrics
        self.model_updates = Counter("optimiser_model_updates_total", "Total model updates")
        self.model_performance = Gauge("optimiser_model_performance", "Model performance score")
        
        # Cache metrics
        self.cache_hit_rate = Gauge("optimiser_cache_hit_rate", "State cache hit rate")
        self.cache_size = Gauge("optimiser_cache_size_bytes", "State cache size")
        
        # Info metrics
        self.build_info = Info("optimiser_build", "Build information")
        self.build_info.info({
            'version': '2.0.0',
            'model': 'hierarchical_ppo',
            'features': 'energy_aware,caching,ensemble'
        })
        
        # Start HTTP server
        start_http_server(port)
        print(f"📊 Metrics exposed on port {port}")
    
    def record(self, before: float, after: float, action_id: int):
        """Record basic action metrics"""
        self.power_before.set(before)
        self.power_after.set(after)
        delta = before - after
        self.power_delta.set(delta)
        
        if delta > 0:
            self.savings_total.inc(delta)
        
        self.last_action.set(action_id)
        self.last_action_time.set(time.time())
    
    def record_action_stats(self, success_rate: float, total_actions: int, cumulative_savings: float):
        """Record action statistics"""
        self.success_rate.set(success_rate)
        
    def record_efficiency(self, cluster_efficiency: float):
        """Record efficiency metrics"""
        self.cluster_efficiency.set(cluster_efficiency)
    
    def record_action_efficiency(self, action_id: int, efficiency: float):
        """Record per-action efficiency"""
        action_names = ["do_nothing", "consolidate", "defragment", "hardware_tune"]
        if 0 <= action_id < len(action_names):
                    self.action_effectiveness.labels(action_type=action_names[action_id]).set(efficiency)
    
    def record_node_efficiency(self, node: str, efficiency: float):
        """Record per-node efficiency"""
        self.node_efficiency.labels(node=node).set(efficiency)
    
    def record_action_duration(self, action_id: int, duration: float):
        """Record action execution duration"""
        action_names = ["do_nothing", "consolidate", "defragment", "hardware_tune"]
        if 0 <= action_id < len(action_names):
            self.action_duration.labels(action_type=action_names[action_id]).observe(duration)
    
    def record_cache_metrics(self, hit_rate: float, size_bytes: int):
        """Record cache performance metrics"""
        self.cache_hit_rate.set(hit_rate)
        self.cache_size.set(size_bytes)
    
    def record_model_update(self, performance_score: float):
        """Record model update metrics"""
        self.model_updates.inc()
        self.model_performance.set(performance_score)
