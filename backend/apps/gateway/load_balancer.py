# -*- coding: utf-8 -*-
# @时间: 2026-03-07
# @开发者: yangshuer
# @文件说明:
"""
负载均衡器

支持策略:
1. 轮询 (Round Robin)
2. 加权轮询 (Weighted Round Robin)
3. 随机 (Random)
4. 最少连接 (Least Connections)
"""
import random
import threading
from typing import List, Dict, Any, Optional
from collections import defaultdict
import logging

logger = logging.getLogger(__name__)

# 权重乘数：将浮点权重转换为整数索引（如 weight=0.5 → 5 个槽位）
WEIGHT_MULTIPLIER = 10


class LoadBalancer:
    """
    负载均衡器

    负责从多个服务实例中选择一个进行调用

    线程安全：使用 threading.Lock 保护共享计数器
    """

    def __init__(self, strategy: str = "round_robin"):
        """
        初始化负载均衡器

        Args:
            strategy: 负载均衡策略
                - round_robin: 轮询
                - weighted_round_robin: 加权轮询
                - random: 随机
                - least_connections: 最少连接
        """
        self.strategy = strategy

        # 轮询计数器（记录每个服务当前轮询到哪个实例）
        self._round_robin_counters: Dict[str, int] = defaultdict(int)

        # 连接数统计（用于最少连接策略）
        self._connection_counts: Dict[str, int] = defaultdict(int)

        # 线程锁，保护共享计数器
        self._lock = threading.Lock()

        logger.info(f"负载均衡器初始化，策略: {strategy}")
    
    def select_instance(
        self, 
        service_name: str, 
        instances: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """
        选择一个服务实例
        
        Args:
            service_name: 服务名称
            instances: 实例列表，格式:
                [
                    {
                        "ip": "192.168.1.101",
                        "port": 8081,
                        "weight": 1.0,  # 权重（可选）
                        "metadata": {}  # 元数据（可选）
                    },
                    ...
                ]
            
        Returns:
            选中的实例，如果无可用实例则返回 None
        """
        # 检查实例列表是否为空
        if not instances:
            logger.warning(f"服务 {service_name} 无可用实例")
            return None
        
        # 根据策略选择实例
        if self.strategy == "round_robin":
            return self._round_robin(service_name, instances)
        elif self.strategy == "weighted_round_robin":
            return self._weighted_round_robin(service_name, instances)
        elif self.strategy == "random":
            return self._random_select(instances)
        elif self.strategy == "least_connections":
            return self._least_connections(service_name, instances)
        else:
            logger.warning(f"未知策略 {self.strategy}，使用默认轮询")
            return self._round_robin(service_name, instances)
    
    # ==================== 轮询策略 ====================
    
    def _round_robin(
        self,
        service_name: str,
        instances: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        轮询策略

        按顺序依次选择实例

        示例:
            实例: [A, B, C]
            请求1 → A
            请求2 → B
            请求3 → C
            请求4 → A (循环)
        """
        with self._lock:
            # 获取当前计数器
            counter = self._round_robin_counters[service_name]

            # 选择实例（取模运算实现循环）
            selected_index = counter % len(instances)
            selected_instance = instances[selected_index]

            # 更新计数器
            self._round_robin_counters[service_name] = counter + 1

        logger.debug(
            f"轮询选择: service={service_name}, "
            f"index={selected_index}, "
            f"instance={selected_instance['ip']}:{selected_instance['port']}"
        )

        return selected_instance
    
    # ==================== 加权轮询策略 ====================
    
    def _weighted_round_robin(
        self,
        service_name: str,
        instances: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        加权轮询策略

        根据权重分配请求，权重越高的实例被选中的概率越大

        示例:
            实例A: weight=5
            实例B: weight=3
            实例C: weight=2

            10次请求分布: A(5次), B(3次), C(2次)
        """
        # 提取权重（默认为1.0）
        weights = []
        for instance in instances:
            weight = instance.get("weight", 1.0)
            weights.append(weight)

        with self._lock:
            # 获取当前计数器
            counter = self._round_robin_counters[service_name]

            # 计算加权选择
            # 算法: 将权重展开成列表，然后轮询
            # 例如: weights=[5,3,2] → expanded=[0,0,0,0,0,1,1,1,2,2]
            expanded_indices = []
            for idx, weight in enumerate(weights):
                # 权重转换为整数（乘以 WEIGHT_MULTIPLIER 避免浮点数问题）
                count = int(weight * WEIGHT_MULTIPLIER)
                expanded_indices.extend([idx] * count)

            # 如果所有权重都为0，退化为普通轮询
            if not expanded_indices:
                # 注意：这里已经在锁内，直接调用 _round_robin 会尝试获取锁
                # 需要手动实现避免死锁
                selected_index = counter % len(instances)
                selected_instance = instances[selected_index]
                self._round_robin_counters[service_name] = counter + 1
            else:
                # 选择实例
                selected_index = expanded_indices[counter % len(expanded_indices)]
                selected_instance = instances[selected_index]

                # 更新计数器
                self._round_robin_counters[service_name] = counter + 1

        logger.debug(
            f"加权轮询选择: service={service_name}, "
            f"weights={weights}, "
            f"instance={selected_instance['ip']}:{selected_instance['port']}"
        )

        return selected_instance
    
    # ==================== 随机策略 ====================
    
    def _random_select(self, instances: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        随机策略
        
        随机选择一个实例
        """
        selected_instance = random.choice(instances)
        
        logger.debug(
            f"随机选择: instance={selected_instance['ip']}:{selected_instance['port']}"
        )
        
        return selected_instance
    
    # ==================== 最少连接策略 ====================
    
    def _least_connections(
        self, 
        service_name: str, 
        instances: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        最少连接策略
        
        选择当前连接数最少的实例
        
        适用场景:
            - 实例处理能力不同
            - 请求处理时间差异大
        """
        # 找到连接数最少的实例
        min_connections = float('inf')
        selected_instance = instances[0]
        
        for instance in instances:
            # 构建实例唯一标识
            instance_key = f"{service_name}:{instance['ip']}:{instance['port']}"
            
            # 获取当前连接数
            connections = self._connection_counts[instance_key]
            
            if connections < min_connections:
                min_connections = connections
                selected_instance = instance
        
        logger.debug(
            f"最少连接选择: service={service_name}, "
            f"min_connections={min_connections}, "
            f"instance={selected_instance['ip']}:{selected_instance['port']}"
        )
        
        return selected_instance
    
    # ==================== 连接数管理 ====================

    def increment_connection(self, service_name: str, instance: Dict[str, Any]) -> None:
        """
        增加连接数（调用前）

        Args:
            service_name: 服务名称
            instance: 实例信息
        """
        instance_key = f"{service_name}:{instance['ip']}:{instance['port']}"
        with self._lock:
            self._connection_counts[instance_key] += 1
            count = self._connection_counts[instance_key]
        logger.debug(f"增加连接: {instance_key}, 当前连接数: {count}")

    def decrement_connection(self, service_name: str, instance: Dict[str, Any]) -> None:
        """
        减少连接数（调用后）

        Args:
            service_name: 服务名称
            instance: 实例信息
        """
        instance_key = f"{service_name}:{instance['ip']}:{instance['port']}"
        with self._lock:
            if self._connection_counts[instance_key] > 0:
                self._connection_counts[instance_key] -= 1
            count = self._connection_counts[instance_key]
        logger.debug(f"减少连接: {instance_key}, 当前连接数: {count}")


# ==================== 全局单例 ====================

_load_balancer: Optional[LoadBalancer] = None
_singleton_lock = threading.Lock()


def get_load_balancer(strategy: str = "round_robin") -> LoadBalancer:
    """
    获取负载均衡器单例（线程安全）

    Args:
        strategy: 负载均衡策略

    Returns:
        LoadBalancer 实例
    """
    global _load_balancer
    if _load_balancer is None:
        with _singleton_lock:
            # 双重检查，避免重复创建
            if _load_balancer is None:
                _load_balancer = LoadBalancer(strategy)
    elif _load_balancer.strategy != strategy:
        logger.warning(
            f"负载均衡器已初始化为 {_load_balancer.strategy} 策略，"
            f"忽略新的策略参数: {strategy}"
        )
    return _load_balancer
