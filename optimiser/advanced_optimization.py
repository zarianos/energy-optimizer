# optimisation/advanced_optimization.py
import os
from typing import List, Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.distributions import Categorical
from collections import deque
import numpy as np

# ───────── Enhanced Tunables ─────────
H1 = int(os.getenv("PPO_HIDDEN_1", 64))
H2 = int(os.getenv("PPO_HIDDEN_2", 32))
LR_ACTOR = float(os.getenv("PPO_LR_ACTOR", 1e-4))
LR_CRITIC = float(os.getenv("PPO_LR_CRITIC", 3e-4))
K_EPOCHS = int(os.getenv("PPO_K_EPOCHS", 10))  # Reduced from 40
EPS_CLIP = float(os.getenv("PPO_EPS_CLIP", 0.2))
GAMMA = float(os.getenv("PPO_GAMMA", 0.99))
GAE_LAMBDA = float(os.getenv("PPO_GAE_LAMBDA", 0.95))
BATCH_SIZE = int(os.getenv("PPO_BATCH_SIZE", 64))
GRAD_CLIP = float(os.getenv("PPO_GRAD_CLIP", 0.5))
ENTROPY_COEF = float(os.getenv("PPO_ENTROPY_COEF", 0.01))
USE_ORTHOGONAL = os.getenv("PPO_ORTHOGONAL_INIT", "1") == "1"

# Energy-aware settings
ENERGY_REWARD_SCALE = float(os.getenv("ENERGY_REWARD_SCALE", 0.01))
IDLE_PENALTY = float(os.getenv("IDLE_PENALTY", 0.1))

# Determine optimal device and precision
if torch.cuda.is_available():
    device = torch.device("cuda")
    dtype = torch.float16 if torch.cuda.get_device_capability()[0] >= 7 else torch.float32
else:
    device = torch.device("cpu")
    dtype = torch.float32

torch.set_num_threads(min(4, os.cpu_count() // 2))  # Don't use all cores

# ───────── Orthogonal initialization helper ─────────
def orthogonal_init(layer, gain=1.0):
    if isinstance(layer, nn.Linear):
        nn.init.orthogonal_(layer.weight, gain=gain)
        nn.init.constant_(layer.bias, 0)

# ───────── Optimized Actor-Critic Network ─────────
class ActorCritic(nn.Module):
    def __init__(self, state_dim: int, action_dim: int):
        super().__init__()
        
        # Shared feature extractor (more efficient)
        self.shared = nn.Sequential(
            nn.Linear(state_dim, H1),
            nn.LayerNorm(H1),  # More stable than BatchNorm for RL
            nn.ReLU(inplace=True),
            nn.Linear(H1, H2),
            nn.LayerNorm(H2),
            nn.ReLU(inplace=True)
        )
        
        # Separate heads
        self.actor_head = nn.Linear(H2, action_dim)
        self.critic_head = nn.Linear(H2, 1)
        
        # Initialize weights
        if USE_ORTHOGONAL:
            self.apply(lambda m: orthogonal_init(m, gain=1.0))
            orthogonal_init(self.actor_head, gain=0.01)
            orthogonal_init(self.critic_head, gain=1.0)
    
    def forward(self, state: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        features = self.shared(state)
        return self.actor_head(features), self.critic_head(features)
    
    def act(self, state: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        logits, value = self.forward(state)
        probs = F.softmax(logits, dim=-1)
        dist = Categorical(probs)
        action = dist.sample()
        return action, dist.log_prob(action), value
    
    def evaluate(self, states: torch.Tensor, actions: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        logits, values = self.forward(states)
        probs = F.softmax(logits, dim=-1)
        dist = Categorical(probs)
        log_probs = dist.log_prob(actions)
        entropy = dist.entropy()
        return log_probs, values.squeeze(-1), entropy

# ───────── Enhanced Memory with Priority Sampling ─────────
class Memory:
    def __init__(self, capacity: int = 10000):
        self.states = deque(maxlen=capacity)
        self.actions = deque(maxlen=capacity)
        self.logprobs = deque(maxlen=capacity)
        self.rewards = deque(maxlen=capacity)
        self.is_terminals = deque(maxlen=capacity)
        self.values = deque(maxlen=capacity)
        self.advantages = deque(maxlen=capacity)
    
    def clear(self):
        self.states.clear()
        self.actions.clear()
        self.logprobs.clear()
        self.rewards.clear()
        self.is_terminals.clear()
        self.values.clear()
        self.advantages.clear()
    
    def __len__(self):
        return len(self.states)

# ───────── Energy-Aware PPO Agent ─────────
class PPOAgent:
    def __init__(self,
                 state_dim: int,
                 action_dim: int,
                 lr_actor: float = LR_ACTOR,
                 lr_critic: float = LR_CRITIC,
                 gamma: float = GAMMA,
                 K_epochs: int = K_EPOCHS,
                 eps_clip: float = EPS_CLIP):
        
        self.gamma = gamma
        self.K_epochs = K_epochs
        self.eps_clip = eps_clip
        self.gae_lambda = GAE_LAMBDA
        
        # Networks
        self.policy = ActorCritic(state_dim, action_dim).to(device, dtype)
        self.policy_old = ActorCritic(state_dim, action_dim).to(device, dtype)
        self.policy_old.load_state_dict(self.policy.state_dict())
        
                # Optimizer with different learning rates
        self.optimizer = torch.optim.AdamW([
            {'params': self.policy.shared.parameters(), 'lr': lr_critic},
            {'params': self.policy.actor_head.parameters(), 'lr': lr_actor},
            {'params': self.policy.critic_head.parameters(), 'lr': lr_critic}
        ], eps=1e-5, weight_decay=1e-4)
        
        # Learning rate scheduler
        self.scheduler = torch.optim.lr_scheduler.CosineAnnealingWarmRestarts(
            self.optimizer, T_0=100, T_mult=2
        )
        
        # Compile model for faster inference
        if hasattr(torch, 'compile'):
            self.policy = torch.compile(self.policy, mode='reduce-overhead')
            self.policy_old = torch.compile(self.policy_old, mode='reduce-overhead')
        
        # Metrics tracking
        self.metrics = {
            'policy_loss': deque(maxlen=100),
            'value_loss': deque(maxlen=100),
            'entropy': deque(maxlen=100),
            'energy_saved': deque(maxlen=100)
        }
    
    @torch.no_grad()
    def select_action(self, state, memory):
        state_tensor = torch.as_tensor(state, dtype=dtype, device=device)
        
        # Use half precision for inference
        with torch.autocast(device.type, dtype=dtype):
            action, log_prob, value = self.policy_old.act(state_tensor.unsqueeze(0))
        
        memory.states.append(state_tensor)
        memory.actions.append(action.squeeze())
        memory.logprobs.append(log_prob.squeeze())
        memory.values.append(value.squeeze())
        
        return int(action.item())
    
    def compute_gae(self, rewards, values, is_terminals):
        """Generalized Advantage Estimation for lower variance"""
        advantages = torch.zeros_like(rewards)
        last_advantage = 0
        
        for t in reversed(range(len(rewards))):
            if t == len(rewards) - 1:
                next_value = 0
            else:
                next_value = values[t + 1]
            
            delta = rewards[t] + self.gamma * next_value * (1 - is_terminals[t]) - values[t]
            advantages[t] = last_advantage = delta + self.gamma * self.gae_lambda * (1 - is_terminals[t]) * last_advantage
        
        returns = advantages + values
        advantages = (advantages - advantages.mean()) / (advantages.std() + 1e-8)
        
        return returns, advantages
    
    def update(self, memory):
        if len(memory) < BATCH_SIZE:
            return
        
        # Convert memory to tensors
        states = torch.stack(list(memory.states)).to(device, dtype)
        actions = torch.stack(list(memory.actions)).to(device)
        old_logprobs = torch.stack(list(memory.logprobs)).to(device, dtype)
        rewards = torch.tensor(list(memory.rewards), dtype=dtype, device=device)
        is_terminals = torch.tensor(list(memory.is_terminals), dtype=dtype, device=device)
        old_values = torch.stack(list(memory.values)).to(device, dtype)
        
        # Compute advantages
        returns, advantages = self.compute_gae(rewards, old_values, is_terminals)
        
        # Mini-batch updates
        dataset_size = len(memory)
        for _ in range(self.K_epochs):
            # Shuffle indices for mini-batch sampling
            indices = torch.randperm(dataset_size)
            
            for start in range(0, dataset_size, BATCH_SIZE):
                end = min(start + BATCH_SIZE, dataset_size)
                batch_indices = indices[start:end]
                
                batch_states = states[batch_indices]
                batch_actions = actions[batch_indices]
                batch_old_logprobs = old_logprobs[batch_indices]
                batch_returns = returns[batch_indices]
                batch_advantages = advantages[batch_indices]
                
                                # Forward pass
                with torch.autocast(device.type, dtype=dtype):
                    log_probs, values, entropy = self.policy.evaluate(batch_states, batch_actions)
                    
                    # PPO loss
                    ratios = torch.exp(log_probs - batch_old_logprobs)
                    surr1 = ratios * batch_advantages
                    surr2 = torch.clamp(ratios, 1 - self.eps_clip, 1 + self.eps_clip) * batch_advantages
                    policy_loss = -torch.min(surr1, surr2).mean()
                    
                    # Value loss with clipping
                    value_loss = F.smooth_l1_loss(values, batch_returns)
                    
                    # Total loss
                    loss = policy_loss + 0.5 * value_loss - ENTROPY_COEF * entropy.mean()
                
                # Backprop
                self.optimizer.zero_grad(set_to_none=True)
                loss.backward()
                
                # Gradient clipping
                torch.nn.utils.clip_grad_norm_(self.policy.parameters(), GRAD_CLIP)
                
                self.optimizer.step()
                
                # Track metrics
                self.metrics['policy_loss'].append(policy_loss.item())
                self.metrics['value_loss'].append(value_loss.item())
                self.metrics['entropy'].append(entropy.mean().item())
        
        # Update old policy
        self.policy_old.load_state_dict(self.policy.state_dict())
        self.scheduler.step()
        memory.clear()

# ───────── Energy-Aware Reward Shaping ─────────
class EnergyRewardShaper:
    """Shapes rewards to encourage energy-efficient actions"""
    
    def __init__(self, baseline_power: float = 1000.0):
        self.baseline_power = baseline_power
        self.power_history = deque(maxlen=100)
        self.efficiency_bonus = 0.0
    
    def shape_reward(self, 
                    power_before: float, 
                    power_after: float, 
                    action: int,
                    cpu_util: float) -> float:
        """
        Enhanced reward function considering:
        - Energy saved
        - Efficiency improvements
        - Idle resource penalties
        - Action diversity
        """
        # Basic energy reward
        energy_saved = power_before - power_after
        reward = energy_saved * ENERGY_REWARD_SCALE
        
        # Efficiency bonus (power per CPU utilization)
        if cpu_util > 0.1:  # Avoid division by zero
            efficiency_before = power_before / cpu_util
            efficiency_after = power_after / cpu_util
            efficiency_improvement = (efficiency_before - efficiency_after) / efficiency_before
            reward += efficiency_improvement * 0.5
        
        # Penalize idle resources
        if cpu_util < 0.3 and power_after > 100:
            reward -= IDLE_PENALTY
        
        # Bonus for significant improvements
        if energy_saved > 50:  # Watts
            reward += 1.0
        
        # Track power history
        self.power_history.append(power_after)
        
        # Long-term efficiency tracking
        if len(self.power_history) >= 10:
            recent_avg = np.mean(list(self.power_history)[-10:])
            if recent_avg < self.baseline_power * 0.8:
                reward += 0.5  # Sustained efficiency bonus
        
        return reward
