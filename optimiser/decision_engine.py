# optimisation/decision_engine.py
import os
import json
from pathlib import Path
from typing import Tuple, Dict, Optional
import numpy as np
import torch
from dataclasses import dataclass
from .advanced_optimization import PPOAgent, Memory, EnergyRewardShaper

@dataclass
class ActionConfig:
    """Configuration for action selection"""
    DO_NOTHING: int = 0
    CONSOLIDATE: int = 1
    DEFRAGMENT: int = 2
    HARDWARE_TUNE: int = 3
    RIGHT_SIZE_WORKLOADS: int = 4
    
    # Action costs (energy overhead)
    costs: Dict[int, float] = None
    
    def __post_init__(self):
        if self.costs is None:
            self.costs = {
                                self.DO_NOTHING: 0.0,
                self.CONSOLIDATE: 5.0,     # Migration cost
                self.DEFRAGMENT: 10.0,     # Higher migration cost
                self.HARDWARE_TUNE: 2.0    # Minimal cost
                self.RIGHT_SIZE_WORKLOADS: 4.0
            }

# ───────── Hierarchical Memory with Experience Replay ─────────
class HierMem:
    def __init__(self, capacity: int = 5000):
        self.high = Memory(capacity)
        self.low = Memory(capacity)
        
        # Experience replay buffer for important transitions
        self.replay_buffer = deque(maxlen=1000)
        self.success_buffer = deque(maxlen=100)  # Store successful actions
    
    def clear(self):
        self.high.clear()
        self.low.clear()
    
    def add_experience(self, state, action, reward, next_state, done):
        """Add to replay buffer for offline learning"""
        self.replay_buffer.append((state, action, reward, next_state, done))
        
        # Store successful actions separately
        if reward > 0.5:
            self.success_buffer.append((state, action, reward))

# ───────── Optimized Hierarchical Agent ─────────
class HierarchicalAgent:
    """Energy-optimized hierarchical RL agent"""
    
    def __init__(self,
                 state_dim: int,
                 max_nodes: int,
                 max_pods: int,
                 enable_model_ensemble: bool = True):
        
        self.state_dim = state_dim
        self.max_nodes = max_nodes
        self.max_pods = max_pods
        self.action_config = ActionConfig()
        
        # High-level policy
        self.high = PPOAgent(state_dim, 5)
        
        # Low-level policy with context
        self.target_bits = int(np.ceil(np.log2(max(max_nodes, max_pods))))
        low_action_dim = min(2 ** self.target_bits, max(max_nodes, max_pods))
        
        # Extended state for low-level (state + family + context)
        low_state_dim = state_dim + 1 + 4  # +1 family, +4 context features
        self.low = PPOAgent(low_state_dim, low_action_dim)
        
        # Reward shaper
        self.reward_shaper = EnergyRewardShaper()
        
        # Model ensemble for uncertainty estimation
        self.enable_ensemble = enable_model_ensemble
        if self.enable_ensemble:
            self.ensemble_high = [PPOAgent(state_dim, 4) for _ in range(3)]
            self.ensemble_low = [PPOAgent(low_state_dim, low_action_dim) for _ in range(3)]
        
        # Action history for diversity
        self.action_history = deque(maxlen=50)
        self.last_action_time = {}
        
        # Checkpoint management
        self._ckpt_file = Path(os.getenv("OPTIMIZER_CKPT", "/data/optimizer_ckpt.pt"))
        self._ckpt_file.parent.mkdir(parents=True, exist_ok=True)
        self._load_checkpoint()
        
        # Performance monitoring
        self.performance_stats = {
            'energy_saved_total': 0.0,
            'successful_actions': 0,
            'failed_actions': 0,
            'action_distribution': {i: 0 for i in range(4)}
        }
    
    def compute_context_features(self, state_vec: np.ndarray) -> np.ndarray:
        """Extract context features for better decision making"""
                # Time-based features
        hour = int(time.time() / 3600) % 24
        is_peak_hours = 1.0 if 9 <= hour <= 17 else 0.0
        
        # Workload intensity
        cpu_mean = state_vec[2] if len(state_vec) > 2 else 0.0
        is_high_load = 1.0 if cpu_mean > 0.7 else 0.0
        
        # Recent action diversity
        recent_actions = list(self.action_history)[-10:] if self.action_history else []
        diversity_score = len(set(recent_actions)) / 4.0 if recent_actions else 0.5
        
        # Energy efficiency trend
        efficiency_trend = self.reward_shaper.efficiency_bonus
        
        return np.array([is_peak_hours, is_high_load, diversity_score, efficiency_trend])
    
    def select(self, state_vec: np.ndarray, memory: HierMem) -> Tuple[int, int]:
        """Select action with uncertainty-aware exploration"""
        
        # High-level action selection
        if self.enable_ensemble and np.random.random() < 0.1:  # 10% ensemble exploration
            # Use ensemble for exploration
            ensemble_actions = []
            for agent in self.ensemble_high:
                with torch.no_grad():
                    action = agent.select_action(state_vec, Memory())
                    ensemble_actions.append(action)
            
            # Choose action with highest uncertainty (disagreement)
            action_counts = np.bincount(ensemble_actions, minlength=4)
            uncertainty = 1.0 - (np.max(action_counts) / len(ensemble_actions))
            
            if uncertainty > 0.3:  # High uncertainty - explore
                fam = np.random.choice(4)
            else:
                fam = np.argmax(action_counts)
        else:
            fam = self.high.select_action(state_vec, memory.high)
        
        # Context-aware low-level selection
        context = self.compute_context_features(state_vec)
        low_state = np.concatenate([state_vec, [fam], context])
        tgt = self.low.select_action(low_state, memory.low)
        
        # Track action history
        self.action_history.append(fam)
        self.last_action_time[fam] = time.time()
        self.performance_stats['action_distribution'][fam] += 1
        
        return fam, tgt
    
    def update(self, memory: HierMem) -> None:
        """Update policies with experience replay"""
        # Standard PPO updates
        self.high.update(memory.high)
        self.low.update(memory.low)
        
        # Update ensemble models
        if self.enable_ensemble and len(memory.replay_buffer) > 100:
            # Sample successful experiences for ensemble training
            if memory.success_buffer:
                success_samples = random.sample(
                    memory.success_buffer, 
                    min(32, len(memory.success_buffer))
                )
                # Train ensemble on successful actions
                for agent in self.ensemble_high + self.ensemble_low:
                    # Simplified update - in practice, you'd properly format the data
                    pass
        
        # Save checkpoint
        self._save_checkpoint()
        
        # Log performance metrics
        self._log_performance()
    
    def _save_checkpoint(self) -> None:
        """Save model checkpoint with metadata"""
        try:
                        checkpoint = {
                'high': self.high.policy.state_dict(),
                'low': self.low.policy.state_dict(),
                'high_optimizer': self.high.optimizer.state_dict(),
                'low_optimizer': self.low.optimizer.state_dict(),
                'bits': self.target_bits,
                'performance_stats': self.performance_stats,
                'reward_shaper': {
                    'baseline_power': self.reward_shaper.baseline_power,
                    'power_history': list(self.reward_shaper.power_history)
                },
                'timestamp': time.time()
            }
            
            # Save ensemble if enabled
            if self.enable_ensemble:
                checkpoint['ensemble_high'] = [a.policy.state_dict() for a in self.ensemble_high]
                checkpoint['ensemble_low'] = [a.policy.state_dict() for a in self.ensemble_low]
            
            torch.save(checkpoint, self._ckpt_file)
            
            # Also save a backup every 1000 updates
            if self.performance_stats['successful_actions'] % 1000 == 0:
                backup_path = self._ckpt_file.with_suffix(f'.backup_{int(time.time())}.pt')
                torch.save(checkpoint, backup_path)
                
        except Exception as exc:
            print(f"[ckpt] ERROR saving: {exc}", flush=True)
    
    def _load_checkpoint(self) -> None:
        """Load checkpoint with backward compatibility"""
        if not self._ckpt_file.exists():
            print("[ckpt] No checkpoint found - starting fresh", flush=True)
            return
            
        try:
            checkpoint = torch.load(self._ckpt_file, map_location=device)
            
            # Load main models
            self.high.policy.load_state_dict(checkpoint['high'])
            self.low.policy.load_state_dict(checkpoint['low'])
            
            # Load optimizers if available
            if 'high_optimizer' in checkpoint:
                self.high.optimizer.load_state_dict(checkpoint['high_optimizer'])
            if 'low_optimizer' in checkpoint:
                self.low.optimizer.load_state_dict(checkpoint['low_optimizer'])
            
            # Load metadata
            self.target_bits = checkpoint.get('bits', self.target_bits)
            self.performance_stats.update(checkpoint.get('performance_stats', {}))
            
            # Load reward shaper state
            if 'reward_shaper' in checkpoint:
                rs_data = checkpoint['reward_shaper']
                self.reward_shaper.baseline_power = rs_data.get('baseline_power', 1000.0)
                if 'power_history' in rs_data:
                    self.reward_shaper.power_history.extend(rs_data['power_history'])
            
            # Load ensemble if available
            if self.enable_ensemble and 'ensemble_high' in checkpoint:
                for i, state_dict in enumerate(checkpoint['ensemble_high']):
                    self.ensemble_high[i].policy.load_state_dict(state_dict)
                for i, state_dict in enumerate(checkpoint['ensemble_low']):
                    self.ensemble_low[i].policy.load_state_dict(state_dict)
            
            # Sync old policies
            self.high.policy_old.load_state_dict(self.high.policy.state_dict())
            self.low.policy_old.load_state_dict(self.low.policy.state_dict())
            
            print(f"[ckpt] Restored from {self._ckpt_file}", flush=True)
            print(f"[ckpt] Stats: {self.performance_stats['successful_actions']} successful actions", flush=True)
            
        except Exception as exc:
            print(f"[ckpt] Failed to load ({exc}) - starting fresh", flush=True)
