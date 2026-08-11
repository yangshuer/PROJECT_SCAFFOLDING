# -*- coding: utf-8 -*-
# @时间: 2026-03-06
# @开发者: yangshuer
# @文件说明:
"""
Nacos HTTP API 客户端（临时方案）

由于 nacos-sdk-python 的 gRPC 连接存在认证问题，
暂时使用 HTTP API 实现核心功能。

功能:
1. 配置中心: 获取/发布/删除配置
2. 服务注册: 注册/注销服务实例
3. 服务发现: 查询服务列表/实例列表
"""
import asyncio
import json
import logging
import random
import time as _time
from typing import Optional, Dict, List, Any
import aiohttp

from backend.config.config import Config

# 配置日志
logger = logging.getLogger(__name__)


class NacosHttpClient:
    """
    Nacos HTTP API 客户端
    
    基于 HTTP API 实现
    """
    
    def __init__(self) -> None:
        """初始化 HTTP 客户端"""
        # 构建基础 URL
        server = Config.nacos_http.server
        if server.startswith('http://'):
            self.base_url = server.rstrip('/')
        else:
            self.base_url = f"http://{server}"

        self.namespace = Config.nacos_http.namespace
        self.group = Config.nacos_http.group
        self.username = Config.nacos_http.username
        self.password = Config.nacos_http.password
        
        # Token 缓存
        self._token: Optional[str] = None
        self._token_expire_time: float = 0
        self._token_lock = asyncio.Lock()
        self._session: Optional[aiohttp.ClientSession] = None
        self._token_refresh_task: Optional[asyncio.Task] = None

        # 心跳任务管理: {service_key: asyncio.Task}
        self._heartbeat_tasks: Dict[str, asyncio.Task] = {}
        # 注册守护任务: {service_key: asyncio.Task}
        # 后台持续重试注册直到成功（宿主机/Nacos 重启后首次注册常失败），成功后启心跳
        self._registration_tasks: Dict[str, asyncio.Task] = {}

        logger.info(f"NacosHttpClient 初始化: {self.base_url}")
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """获取 HTTP session（带 keep-alive 连接池）"""
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=30,
                limit_per_host=10,
                keepalive_timeout=30,
                force_close=False,
            )
            self._session = aiohttp.ClientSession(connector=connector)
        return self._session

    def _session_usable(self) -> bool:
        """检查 session 是否可用 (非 None、非 closed、connector 未关闭)"""
        if self._session is None or self._session.closed:
            return False
        connector = self._session.connector
        return connector is not None and not connector.closed
    
    async def _get_token(self) -> Optional[str]:
        """
        获取访问令牌

        如果用户名或密码为空，则跳过认证（适用于未开启鉴权的 Nacos）
        """
        if not self.username or not self.password:
            logger.info("未配置 Nacos 用户名或密码，跳过认证")
            return None

        import time
        if self._token and time.time() < self._token_expire_time - 60:
            return self._token

        async with self._token_lock:
            if self._token and time.time() < self._token_expire_time - 60:
                return self._token

            self._ensure_token_refresher()
            login_url = f"{self.base_url}/nacos/v1/auth/login"
            session = await self._get_session()

            for attempt in range(2):
                try:
                    async with session.post(
                        login_url,
                        data={
                            "username": self.username,
                            "password": self.password
                        },
                        timeout=aiohttp.ClientTimeout(total=5)
                    ) as resp:
                        if resp.status == 200:
                            result = await resp.json()
                            self._token = result.get("accessToken")
                            ttl = result.get("tokenTtl", 3600)
                            self._token_expire_time = time.time() + ttl
                            logger.info("Nacos token 刷新成功")
                            return self._token
                        else:
                            text = await resp.text()
                            logger.warning(f"Nacos 登录失败 [{resp.status}]: {text}")
                            if attempt == 0:
                                await asyncio.sleep(2)
                                continue
                            return None
                except Exception as e:
                    if attempt == 0:
                        logger.debug(f"获取 token 失败，即将重试: {type(e).__name__}: {repr(e)}")
                        await asyncio.sleep(2)
                        continue
                    logger.warning(f"获取 token 失败（重试耗尽）: {type(e).__name__}: {repr(e)}")
                    return None
            return None

    def _ensure_token_refresher(self) -> None:
        """确保 token 后台预刷新任务已启动"""
        if self._token_refresh_task is not None:
            return
        self._token_refresh_task = asyncio.create_task(self._token_refresher())

    async def _token_refresher(self) -> None:
        """后台每 50 分钟刷新 token，确保心跳不走 auth 流程"""
        try:
            while True:
                await asyncio.sleep(3000)
                try:
                    await self._get_token()
                except Exception as e:
                    logger.warning(f"后台 token 刷新失败: {type(e).__name__}: {repr(e)}")
        except asyncio.CancelledError:
            return
    
    async def close(self) -> None:
        """关闭客户端"""
        # 先停掉仍在重试的注册守护任务（它们依赖 session），再关 session
        await self.stop_all_registrations()
        if self._token_refresh_task and not self._token_refresh_task.done():
            self._token_refresh_task.cancel()
            try:
                await self._token_refresh_task
            except asyncio.CancelledError:
                pass
        if self._session and not self._session.closed:
            await self._session.close()
            logger.info("NacosHttpClient 连接已关闭")
    
    # ==================== 配置中心 API ====================
    
    async def get_config(
        self, 
        data_id: str, 
        group: Optional[str] = None
    ) -> str:
        """
        获取配置
        
        Args:
            data_id: 配置ID
            group: 配置分组，默认使用实例的分组
            
        Returns:
            配置内容字符串
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/cs/configs"
        session = await self._get_session()
        
        params = {
            "dataId": data_id,
            "group": group or self.group
        }
        
        # 如果有 token，添加到参数中
        if token:
            params["accessToken"] = token
        
        # 添加命名空间（public 空间不需要传递）
        if self.namespace and self.namespace != "public":
            params["tenant"] = self.namespace
        
        try:
            async with session.get(
                url, 
                params=params,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    content = await resp.text()
                    logger.info(f"获取配置成功: data_id={data_id}")
                    return content
                elif resp.status == 404:
                    raise Exception(f"配置不存在: data_id={data_id}")
                else:
                    text = await resp.text()
                    raise Exception(f"获取配置失败 [{resp.status}]: {text}")
        except Exception as e:
            logger.error(f"获取配置失败: data_id={data_id}, error={str(e)}")
            raise
    
    async def publish_config(
        self, 
        data_id: str, 
        content: str, 
        group: Optional[str] = None
    ) -> bool:
        """
        发布配置
        
        Args:
            data_id: 配置ID
            content: 配置内容
            group: 配置分组
            
        Returns:
            发布是否成功
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/cs/configs"
        session = await self._get_session()
        
        data = {
            "dataId": data_id,
            "group": group or self.group,
            "content": content
        }
        
        # 如果有 token，添加到参数中
        if token:
            data["accessToken"] = token
        
        # 添加命名空间
        if self.namespace and self.namespace != "public":
            data["tenant"] = self.namespace
        
        try:
            async with session.post(
                url,
                data=data,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    result = await resp.text()
                    if result == "true":
                        logger.info(f"发布配置成功: data_id={data_id}")
                        return True
                    else:
                        logger.warning(f"发布配置失败: {result}")
                        return False
                else:
                    text = await resp.text()
                    logger.error(f"发布配置失败 [{resp.status}]: {text}")
                    return False
        except Exception as e:
            logger.error(f"发布配置异常: data_id={data_id}, error={str(e)}")
            return False
    
    async def remove_config(
        self, 
        data_id: str, 
        group: Optional[str] = None
    ) -> bool:
        """
        删除配置
        
        Args:
            data_id: 配置ID
            group: 配置分组
            
        Returns:
            删除是否成功
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/cs/configs"
        session = await self._get_session()
        
        params = {
            "dataId": data_id,
            "group": group or self.group
        }
        
        # 如果有 token，添加到参数中
        if token:
            params["accessToken"] = token
        
        # 添加命名空间
        if self.namespace and self.namespace != "public":
            params["tenant"] = self.namespace
        
        try:
            async with session.delete(
                url,
                params=params,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    result = await resp.text()
                    if result == "true":
                        logger.info(f"删除配置成功: data_id={data_id}")
                        return True
                    else:
                        logger.warning(f"删除配置失败: {result}")
                        return False
                else:
                    text = await resp.text()
                    logger.error(f"删除配置失败 [{resp.status}]: {text}")
                    return False
        except Exception as e:
            logger.error(f"删除配置异常: data_id={data_id}, error={str(e)}")
            return False
    
    # ==================== 服务注册 API ====================
    
    async def register_service(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
        cluster_name: str = "DEFAULT",
        weight: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
        enabled: bool = True,
        ephemeral: bool = True,
    ) -> bool:
        """
        注册服务
        
        Args:
            service_name: 服务名称
            ip: 服务IP地址
            port: 服务端口号
            group_name: 分组名称
            cluster_name: 集群名称
            weight: 权重
            metadata: 元数据
            enabled: 是否启用
            ephemeral: 是否临时实例
            
        Returns:
            注册是否成功
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/ns/instance"
        session = await self._get_session()
        
        data = {
            "serviceName": service_name,
            "ip": ip,
            "port": port,
            "groupName": group_name or self.group,
            "clusterName": cluster_name,
            "weight": weight,
            "enabled": enabled,
            "ephemeral": ephemeral
        }
        
        # 如果有 token，添加到参数中
        if token:
            data["accessToken"] = token
        
        # 添加元数据
        if metadata:
            for key, value in metadata.items():
                data[f"metadata.{key}"] = str(value)
        
        # 添加命名空间
        if self.namespace and self.namespace != "public":
            data["namespaceId"] = self.namespace
        
        try:
            async with session.post(
                url,
                data=data,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    result = await resp.text()
                    if result == "ok":
                        logger.info(f"服务注册成功: {service_name}@{ip}:{port}")
                        return True
                    else:
                        logger.warning(f"服务注册失败: {result}")
                        return False
                else:
                    text = await resp.text()
                    logger.error(f"服务注册失败 [{resp.status}]: {text}")
                    return False
        except Exception as e:
            logger.error(f"服务注册异常: {service_name}, error={str(e)}")
            return False
    
    async def deregister_service(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
        cluster_name: str = "DEFAULT",
        ephemeral: bool = True,
    ) -> bool:
        """
        注销服务
        
        Args:
            service_name: 服务名称
            ip: 服务IP地址
            port: 服务端口号
            group_name: 分组名称
            cluster_name: 集群名称
            ephemeral: 是否临时实例
            
        Returns:
            注销是否成功
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/ns/instance"

        # 检查 session 是否可用 (shutdown 时 connector 可能已关闭)
        if not self._session_usable():
            logger.warning(f"跳过注销 {service_name}: HTTP session 已关闭 (服务正在关闭中)")
            return False

        session = await self._get_session()

        params = {
            "serviceName": service_name,
            "ip": ip,
            "port": port,
            "groupName": group_name or self.group,
            "clusterName": cluster_name,
            "ephemeral": str(ephemeral).lower()  # 转换为字符串
        }

        # 如果有 token，添加到参数中
        if token:
            params["accessToken"] = token

        # 添加命名空间
        if self.namespace and self.namespace != "public":
            params["namespaceId"] = self.namespace

        try:
            async with session.delete(
                url,
                params=params,
                timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    result = await resp.text()
                    if result == "ok":
                        logger.info(f"服务注销成功: {service_name}@{ip}:{port}")
                        return True
                    else:
                        logger.warning(f"服务注销失败: {result}")
                        return False
                else:
                    text = await resp.text()
                    logger.error(f"服务注销失败 [{resp.status}]: {text}")
                    return False
        except Exception as e:
            logger.error(f"服务注销异常: {service_name}, error={str(e)}")
            return False
    
    # ==================== 心跳 API ====================

    async def send_heartbeat(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
        cluster_name: str = "DEFAULT",
        weight: float = 1.0,
    ) -> bool:
        """
        发送心跳 (临时实例必须定期发送，否则 Nacos 会在 ~15s 后剔除)

        Nacos v1 beat API 接受 JSON beat 信息。
        """
        token = await self._get_token()
        if not token:
            logger.warning(f"心跳尝试无 token: service={service_name}")
            # 不阻止心跳，继续发送（不带 token）
        url = f"{self.base_url}/nacos/v1/ns/instance/beat"
        session = await self._get_session()

        beat_info = {
            "serviceName": service_name,
            "ip": ip,
            "port": port,
            "weight": weight,
            "cluster": cluster_name,
            "scheduled": True,
        }

        params: Dict[str, Any] = {
            "serviceName": service_name,
            "groupName": group_name or self.group,
            "beat": json.dumps(beat_info),
        }
        if token:
            params["accessToken"] = token
        if self.namespace and self.namespace != "public":
            params["namespaceId"] = self.namespace

        for attempt in range(2):
            try:
                async with session.put(
                    url,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status == 200:
                        return True
                    else:
                        text = await resp.text()
                        logger.warning(f"心跳失败 [{resp.status}]: {text}")
                        return False
            except Exception as e:
                if attempt == 0:
                    await asyncio.sleep(1)
                    continue
                logger.warning(f"心跳异常: {service_name}, error={type(e).__name__}: {repr(e)}")
                return False
        return False

    async def start_heartbeat(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
        cluster_name: str = "DEFAULT",
        weight: float = 1.0,
        interval: int = 5,
    ) -> None:
        """
        启动后台心跳任务 (每 interval 秒发送一次)

        Args:
            interval: 心跳间隔（秒），默认 5s（Nacos 默认剔除超时 ~15s）
        """
        cache_key = f"{group_name or self.group}:{service_name}:{ip}:{port}"
        if cache_key in self._heartbeat_tasks:
            return  # 已在运行

        async def _loop():
            consecutive_failures = 0
            while True:
                try:
                    await asyncio.sleep(interval + random.uniform(0, 2))
                    ok = await self.send_heartbeat(
                        service_name=service_name,
                        ip=ip,
                        port=port,
                        group_name=group_name,
                        cluster_name=cluster_name,
                        weight=weight,
                    )
                    if ok:
                        consecutive_failures = 0
                    else:
                        consecutive_failures += 1
                except asyncio.CancelledError:
                    logger.info(f"心跳任务已取消: {service_name}@{ip}:{port}")
                    return
                except Exception as e:
                    consecutive_failures += 1
                    logger.warning(
                        f"心跳循环异常: {service_name}@{ip}:{port}, "
                        f"{type(e).__name__}: {repr(e)}"
                    )

                # 连续失败达到阈值：Nacos 可能中途重启/抖动导致临时实例被剔除，
                # 仅发心跳无法自愈（Nacos 对未注册实例的心跳会丢弃），这里主动补注册。
                if consecutive_failures > 0 and consecutive_failures % 5 == 0:
                    logger.warning(
                        f"心跳连续失败 {consecutive_failures} 次，尝试补注册: "
                        f"{service_name}@{ip}:{port}"
                    )
                    try:
                        await self.register_service(
                            service_name=service_name,
                            ip=ip,
                            port=port,
                            group_name=group_name,
                            cluster_name=cluster_name,
                            weight=weight,
                        )
                    except Exception as e:
                        logger.warning(
                            f"补注册异常: {service_name}@{ip}:{port}, "
                            f"{type(e).__name__}: {repr(e)}"
                        )

        task = asyncio.create_task(_loop())
        self._heartbeat_tasks[cache_key] = task
        logger.info(f"心跳已启动: {service_name}@{ip}:{port}, interval={interval}s")

    async def stop_heartbeat(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
    ) -> None:
        """停止指定服务的心跳任务"""
        cache_key = f"{group_name or self.group}:{service_name}:{ip}:{port}"
        task = self._heartbeat_tasks.pop(cache_key, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            logger.info(f"心跳已停止: {service_name}@{ip}:{port}")

    async def stop_all_heartbeats(self) -> None:
        """停止所有心跳任务"""
        for key in list(self._heartbeat_tasks.keys()):
            task = self._heartbeat_tasks.pop(key)
            if task and not task.done():
                task.cancel()
        logger.info(f"已停止 {len(self._heartbeat_tasks)} 个心跳任务")

    # ==================== 注册自愈（ensure_registered） ====================

    async def ensure_registered(
        self,
        service_name: str,
        ip: str,
        port: int,
        group_name: Optional[str] = None,
        cluster_name: str = "DEFAULT",
        weight: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
        interval: int = 5,
    ) -> None:
        """
        启动后台守护任务：持续重试注册直到成功，成功后启动心跳。

        背景：宿主机重启 / Nacos 滚动重启后，Docker 的 restart 策略不评估
        depends_on 健康条件，app 可能抢在 Nacos 就绪前启动 → 首次注册失败。
        register_service 只试一次，失败即永久不可见。本方法把「注册」改为后台
        自愈：不阻塞 server 启动，失败按指数退避无限重试，Nacos 起来后自动补注册。
        幂等：同一服务已有守护任务在跑则直接返回。
        """
        cache_key = f"{group_name or self.group}:{service_name}:{ip}:{port}"
        if cache_key in self._registration_tasks:
            return  # 已有守护任务在跑

        async def _supervisor() -> None:
            delay = 2.0
            try:
                while True:
                    ok = False
                    try:
                        ok = await self.register_service(
                            service_name=service_name,
                            ip=ip,
                            port=port,
                            group_name=group_name,
                            cluster_name=cluster_name,
                            weight=weight,
                            metadata=metadata,
                        )
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.warning(
                            f"注册异常，{delay:.0f}s 后重试: {service_name}@{ip}:{port}, "
                            f"{type(e).__name__}: {repr(e)}"
                        )
                    if ok:
                        logger.info(f"注册成功（自愈守护）: {service_name}@{ip}:{port}")
                        await self.start_heartbeat(
                            service_name=service_name,
                            ip=ip,
                            port=port,
                            group_name=group_name,
                            cluster_name=cluster_name,
                            weight=weight,
                            interval=interval,
                        )
                        return  # 心跳循环自行常驻，守护任务完成退出
                    await asyncio.sleep(delay)
                    delay = min(delay * 1.5, 30.0)
            except asyncio.CancelledError:
                logger.info(f"注册守护任务已取消: {service_name}@{ip}:{port}")
                return
            finally:
                # 任务结束（成功退出 / 被取消）后从索引移除，避免占位阻碍后续重建
                self._registration_tasks.pop(cache_key, None)

        task = asyncio.create_task(_supervisor())
        self._registration_tasks[cache_key] = task
        logger.info(f"注册守护任务已启动: {service_name}@{ip}:{port}")

    async def stop_all_registrations(self) -> None:
        """停止所有注册守护任务（成功退出的已自行移除，这里只 cancel 仍在重试的）"""
        keys = list(self._registration_tasks.keys())
        for key in keys:
            task = self._registration_tasks.pop(key, None)
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        logger.info(f"已停止 {len(keys)} 个注册守护任务")

    # ==================== 服务发现 API ====================
    
    async def discover_service(
        self,
        service_name: str,
        group_name: Optional[str] = None,
        clusters: Optional[List[str]] = None,
        healthy_only: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        发现服务实例
        
        Args:
            service_name: 服务名称
            group_name: 分组名称
            clusters: 集群名称列表
            healthy_only: 是否只返回健康实例
            
        Returns:
            服务实例列表
        """
        token = await self._get_token()
        url = f"{self.base_url}/nacos/v1/ns/instance/list"
        session = await self._get_session()
        
        params = {
            "serviceName": service_name,
            "groupName": group_name or self.group,
            "healthyOnly": str(healthy_only).lower()
        }
        
        # 如果有 token，添加到参数中
        if token:
            params["accessToken"] = token
        
        # 添加集群
        if clusters:
            params["clusters"] = ",".join(clusters)
        
        # 添加命名空间
        if self.namespace and self.namespace != "public":
            params["namespaceId"] = self.namespace
        
        for attempt in range(2):
            try:
                async with session.get(
                    url,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=5)
                ) as resp:
                    if resp.status == 200:
                        result = await resp.json()
                        hosts = result.get("hosts", [])
                        logger.info(f"发现服务实例: service={service_name}, count={len(hosts)}")
                        return hosts
                    else:
                        text = await resp.text()
                        logger.error(f"服务发现失败 [{resp.status}]: {text}")
                        if attempt == 0:
                            await asyncio.sleep(1)
                            continue
                        return []
            except Exception as e:
                logger.error(f"服务发现异常: service_name={service_name}, error={type(e).__name__}: {repr(e)}")
                if attempt == 0:
                    await asyncio.sleep(1)
                    continue
                return []
        return []


# ==================== 全局单例 ====================

_nacos_http_client: Optional[NacosHttpClient] = None
_lock = asyncio.Lock()


async def get_nacos_http_client() -> NacosHttpClient:
    """
    获取 Nacos HTTP 客户端单例
    
    Returns:
        NacosHttpClient 实例
    """
    global _nacos_http_client
    if _nacos_http_client is None:
        async with _lock:
            if _nacos_http_client is None:
                _nacos_http_client = NacosHttpClient()
    return _nacos_http_client


async def close_nacos_http_client() -> None:
    """关闭 Nacos HTTP 客户端单例"""
    global _nacos_http_client
    if _nacos_http_client is not None:
        async with _lock:
            if _nacos_http_client is not None:
                await _nacos_http_client.close()
                _nacos_http_client = None
