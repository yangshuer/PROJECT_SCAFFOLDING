# -*- coding: utf-8 -*-
# @时间: 2026-03-07
# @开发者: yangshuer
# @文件说明:
"""
微服务调用客户端

功能:
1. 服务发现（从 Nacos 获取实例列表）
2. 负载均衡（选择合适的实例）
3. 服务调用（HTTP/RPC）
4. 故障重试（失败后尝试其他实例）
5. 服务实例缓存（减少 Nacos 调用）
"""
import asyncio
import logging
import time
from typing import Dict, Any, Optional, List, Tuple, AsyncIterator
import aiohttp
import json

# 使用 HTTP 客户端（稳定，避免 gRPC SIGSEGV）
from backend.general.nacos_client import get_nacos_http_client
from backend.apps.gateway.load_balancer import get_load_balancer

# 配置日志
logger = logging.getLogger(__name__)

# 默认配置
DEFAULT_TIMEOUT_SECONDS = 10
DEFAULT_MAX_RETRIES = 3
# 服务实例缓存 TTL（秒）
SERVICE_CACHE_TTL = 30
# 空结果缓存 TTL（防止惊群）
EMPTY_CACHE_TTL = 5
# 连接池配置
CONNECTOR_LIMIT = 100
CONNECTOR_LIMIT_PER_HOST = 20
CONNECTOR_KEEPALIVE_TIMEOUT = 30


class StreamConnection:
    """上游流式连接包装，允许调用方在提交响应前检查 status"""

    def __init__(self, status, headers, resp, cleanup):
        self.status = status
        self.headers = headers
        self._resp = resp
        self._cleanup = cleanup
        self._closed = False

    async def read_body(self) -> bytes:
        body = await self._resp.read()
        await self.close()
        return body

    async def iter_chunks(self):
        async for chunk in self._resp.content.iter_chunked(4096):
            yield chunk

    async def close(self):
        if self._closed:
            return
        self._closed = True
        await self._cleanup()


class ServiceClient:
    """
    微服务调用客户端

    改进:
    - 使用 HTTP 客户端与 Nacos 通信（稳定，避免 gRPC SIGSEGV）
    - 服务实例本地缓存（减少 Nacos 调用）
    - 连接池复用（提高 HTTP 性能）

    示例:
        client = ServiceClient()

        # GET 请求
        result = await client.get("demo-service", "/api/demo/todos")

        # POST 请求
        result = await client.post(
            "demo-service",
            "/api/demo/todos",
            data={"title": "示例"}
        )
    """

    def __init__(
        self,
        load_balance_strategy: str = "round_robin",
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        cache_ttl: int = SERVICE_CACHE_TTL
    ):
        """
        初始化服务客户端

        Args:
            load_balance_strategy: 负载均衡策略
                - round_robin: 轮询（默认）
                - weighted_round_robin: 加权轮询
                - random: 随机
                - least_connections: 最少连接

            timeout: 请求超时时间（秒）
            max_retries: 最大重试次数
            cache_ttl: 服务实例缓存 TTL（秒）
        """
        self.load_balancer = get_load_balancer(load_balance_strategy)
        self.timeout = timeout
        self.max_retries = max_retries
        self.cache_ttl = cache_ttl
        self._session: Optional[aiohttp.ClientSession] = None
        # 服务实例缓存: {service_key: {"instances": [...], "expire_time": float}}
        self._service_cache: Dict[str, Dict[str, Any]] = {}
        # 缓存锁
        self._cache_lock = asyncio.Lock()
        # 后台刷新去重
        self._discovery_inflight: Dict[str, bool] = {}

        logger.info(
            f"ServiceClient 初始化: "
            f"strategy={load_balance_strategy}, "
            f"timeout={timeout}s, "
            f"max_retries={max_retries}, "
            f"cache_ttl={cache_ttl}s"
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        """获取 HTTP session（带连接池配置）"""
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=CONNECTOR_LIMIT,
                limit_per_host=CONNECTOR_LIMIT_PER_HOST,
                keepalive_timeout=CONNECTOR_KEEPALIVE_TIMEOUT
            )
            self._session = aiohttp.ClientSession(connector=connector)
        return self._session

    async def close(self) -> None:
        """关闭客户端"""
        if self._session and not self._session.closed:
            await self._session.close()
            logger.info("ServiceClient 连接已关闭")

    async def invalidate_cache(self, service_name: str, group_name: Optional[str] = None) -> None:
        """
        使服务缓存失效

        Args:
            service_name: 服务名称
            group_name: 服务分组
        """
        cache_key = f"{group_name or 'DEFAULT'}:{service_name}"
        async with self._cache_lock:
            if cache_key in self._service_cache:
                del self._service_cache[cache_key]
                logger.debug(f"缓存已失效: {cache_key}")

    async def _get_cached_instances(
        self,
        service_name: str,
        group_name: Optional[str] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """
        从缓存获取服务实例

        Args:
            service_name: 服务名称
            group_name: 服务分组

        Returns:
            缓存的实例列表，如果缓存不存在或已过期则返回 None
        """
        cache_key = f"{group_name or 'DEFAULT'}:{service_name}"
        async with self._cache_lock:
            cached = self._service_cache.get(cache_key)
            if cached and cached["expire_time"] > time.time():
                logger.debug(f"命中缓存: {cache_key}, 实例数={len(cached['instances'])}")
                return cached["instances"]
            return None

    async def _cache_instances(
        self,
        service_name: str,
        group_name: Optional[str],
        instances: List[Dict[str, Any]],
        ttl: Optional[int] = None,
    ) -> None:
        """
        缓存服务实例

        Args:
            service_name: 服务名称
            group_name: 服务分组
            instances: 实例列表
            ttl: 缓存时间（秒），None 则使用默认 cache_ttl
        """
        cache_key = f"{group_name or 'DEFAULT'}:{service_name}"
        effective_ttl = ttl if ttl is not None else self.cache_ttl
        async with self._cache_lock:
            self._service_cache[cache_key] = {
                "instances": instances,
                "expire_time": time.time() + effective_ttl,
            }
            logger.debug(f"已缓存: {cache_key}, 实例数={len(instances)}, TTL={effective_ttl}s")
    
    # ==================== 核心调用方法 ====================

    async def call(
        self,
        service_name: str,
        path: str,
        method: str = "GET",
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None,
        timeout: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        调用微服务（带负载均衡和重试）

        Args:
            service_name: 服务名称（在 Nacos 注册的名称）
            path: 接口路径（如 "/api/user/123"）
            method: HTTP 方法（GET/POST/PUT/DELETE）
            data: 请求数据
            headers: 请求头
            group_name: 服务分组
            timeout: 逐请求超时覆盖（秒）；None 则回退实例默认 self.timeout。
                远程工具（http_api）的 tool_config.timeout 经 tool_resolver 透传至此，
                否则 web_search 等慢工具会被全局默认 10s 误杀。

        Returns:
            响应数据

        Raises:
            Exception: 所有实例都失败时抛出异常
        """
        # 1. 获取服务实例（stale-while-revalidate）
        instances = await self._resolve_instances(service_name, group_name)
        
        # 格式化实例列表
        instance_list = [f"{i['ip']}:{i['port']}" for i in instances]
        logger.info(
            f"发现服务实例: service={service_name}, "
            f"count={len(instances)}, "
            f"instances={instance_list}"
        )
        
        # 2. 尝试调用（失败后重试其他实例）
        tried_instances = []  # 记录已尝试的实例
        last_error = None
        
        for retry in range(min(self.max_retries, len(instances))):
            # 选择实例（负载均衡）
            instance = self.load_balancer.select_instance(service_name, instances)
            
            # 避免重复尝试同一个实例
            instance_key = f"{instance['ip']}:{instance['port']}"
            if instance_key in tried_instances:
                continue
            tried_instances.append(instance_key)
            
            # 构建请求 URL
            url = f"http://{instance['ip']}:{instance['port']}{path}"
            
            logger.info(
                f"调用服务: attempt={retry + 1}/{self.max_retries}, "
                f"url={url}"
            )
            
            try:
                # 如果使用最少连接策略，需要记录连接数
                if self.load_balancer.strategy == "least_connections":
                    self.load_balancer.increment_connection(service_name, instance)
                
                # 发起请求
                result = await self._http_request(
                    url=url,
                    method=method,
                    data=data,
                    headers=headers,
                    timeout=timeout
                )
                
                # 成功，减少连接数
                if self.load_balancer.strategy == "least_connections":
                    self.load_balancer.decrement_connection(service_name, instance)
                
                logger.info(f"调用成功: url={url}")
                return result
                
            except Exception as e:
                # 失败，减少连接数
                if self.load_balancer.strategy == "least_connections":
                    self.load_balancer.decrement_connection(service_name, instance)
                
                last_error = e
                logger.warning(
                    f"调用失败: url={url}, error={str(e)}, "
                    f"将尝试其他实例"
                )
                
                # 从可用实例列表中移除失败的实例
                instances = [
                    i for i in instances 
                    if f"{i['ip']}:{i['port']}" != instance_key
                ]
                
                if not instances:
                    break
        
        # 所有实例都失败，使缓存失效以便下次重新获取
        await self.invalidate_cache(service_name, group_name)
        raise Exception(
            f"服务 {service_name} 所有实例调用失败: {str(last_error)}"
        )
    
    # ==================== HTTP 请求封装 ====================
    
    async def _http_request(
        self,
        url: str,
        method: str,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        发起 HTTP 请求

        Args:
            url: 请求 URL
            method: HTTP 方法
            data: 请求数据
            headers: 请求头
            timeout: 逐请求超时覆盖（秒）；None 回退实例默认

        Returns:
            响应数据
        """
        session = await self._get_session()

        # 默认请求头
        default_headers = {
            "Content-Type": "application/json"
        }
        if headers:
            default_headers.update(headers)

        # 超时设置：逐请求覆盖（如远程工具 tool_config.timeout），否则回落实例默认
        effective_timeout = timeout if timeout is not None else self.timeout
        client_timeout = aiohttp.ClientTimeout(total=effective_timeout)

        try:
            async with session.request(
                method=method,
                url=url,
                json=data if data else None,
                headers=default_headers,
                timeout=client_timeout
            ) as resp:
                # 检查状态码
                if resp.status != 200:
                    text = await resp.text()
                    raise Exception(f"HTTP {resp.status}: {text}")

                # 返回 JSON 数据
                return await resp.json()

        except asyncio.TimeoutError:
            raise Exception(f"请求超时 ({effective_timeout}s)")
        except aiohttp.ClientError as e:
            raise Exception(f"网络错误: {str(e)}")
        except json.JSONDecodeError as e:
            raise Exception(f"响应格式错误: {str(e)}")
    
    # ==================== 代理方法 (网关用) ====================

    async def call_proxy(
        self,
        service_name: str,
        path: str,
        method: str = "GET",
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> Tuple[int, Dict[str, str], bytes]:
        """
        代理调用: 返回原始 (status, headers, body_bytes)。

        与 call() 不同，不解析 JSON，不限制 200 状态码，
        直接透传上游响应给客户端。
        """
        instances = await self._resolve_instances(service_name, group_name)

        tried_instances: list[str] = []
        last_error: Optional[Exception] = None

        for retry in range(min(self.max_retries, len(instances))):
            instance = self.load_balancer.select_instance(service_name, instances)
            instance_key = f"{instance['ip']}:{instance['port']}"
            if instance_key in tried_instances:
                continue
            tried_instances.append(instance_key)

            url = f"http://{instance['ip']}:{instance['port']}{path}"

            if self.load_balancer.strategy == "least_connections":
                self.load_balancer.increment_connection(service_name, instance)

            try:
                status, resp_headers, body = await self._http_proxy_request(
                    url=url, method=method, data=data,
                    headers=headers, params=params,
                    timeout=timeout,
                )
                if self.load_balancer.strategy == "least_connections":
                    self.load_balancer.decrement_connection(service_name, instance)
                return status, resp_headers, body
            except Exception as e:
                if self.load_balancer.strategy == "least_connections":
                    self.load_balancer.decrement_connection(service_name, instance)
                last_error = e
                logger.warning(f"代理调用失败: url={url}, error={e}")
                instances = [
                    i for i in instances
                    if f"{i['ip']}:{i['port']}" != instance_key
                ]
                if not instances:
                    break

        await self.invalidate_cache(service_name, group_name)
        raise Exception(
            f"服务 {service_name} 代理调用失败: {last_error}"
        ) from last_error

    async def call_streaming(
        self,
        service_name: str,
        path: str,
        method: str = "POST",
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None,
        timeout: Optional[int] = None,
    ):
        """
        流式代理调用: 逐块 yield 上游 SSE 响应。

        用于 /chat/stream 等需要透传 SSE 的场景。
        返回 AsyncIterator[bytes]。
        """
        instances = await self._resolve_instances(service_name, group_name)
        if not instances:
            raise Exception(f"服务 {service_name} 无可用实例")

        # 流式请求不重试 (连接已建立后无法切换实例)
        instance = self.load_balancer.select_instance(service_name, instances)
        url = f"http://{instance['ip']}:{instance['port']}{path}"

        if self.load_balancer.strategy == "least_connections":
            self.load_balancer.increment_connection(service_name, instance)

        try:
            async for chunk in self._http_streaming_request(
                url=url, method=method, data=data,
                headers=headers, params=params,
                timeout=timeout,
            ):
                yield chunk
        finally:
            if self.load_balancer.strategy == "least_connections":
                self.load_balancer.decrement_connection(service_name, instance)

    # ==================== 代理内部方法 ====================

    async def _resolve_instances(
        self,
        service_name: str,
        group_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """获取服务实例 (stale-while-revalidate)"""
        cache_key = f"{group_name or 'DEFAULT'}:{service_name}"

        async with self._cache_lock:
            cached = self._service_cache.get(cache_key)

        if cached is not None:
            instances = cached["instances"]
            if cached["expire_time"] > time.time():
                return instances  # fresh
            if instances:
                # stale but non-empty: serve stale, refresh in background
                self._trigger_bg_refresh(service_name, group_name, cache_key)
                return instances
            # stale and empty: fall through to sync refresh

        return await self._sync_discovery(service_name, group_name)

    def _trigger_bg_refresh(self, service_name: str, group_name: Optional[str], cache_key: str):
        if self._discovery_inflight.get(cache_key):
            return
        self._discovery_inflight[cache_key] = True
        asyncio.create_task(self._bg_refresh(service_name, group_name, cache_key))

    async def _bg_refresh(self, service_name: str, group_name: Optional[str], cache_key: str):
        try:
            await self._do_discovery(service_name, group_name)
        finally:
            self._discovery_inflight.pop(cache_key, None)

    async def _do_discovery(self, service_name: str, group_name: Optional[str]) -> List[Dict[str, Any]]:
        try:
            nacos = await get_nacos_http_client()
            instances = await nacos.discover_service(
                service_name=service_name,
                group_name=group_name,
                healthy_only=True,
            )
            if instances:
                await self._cache_instances(service_name, group_name, instances)
            else:
                await self._cache_instances(service_name, group_name, [], ttl=EMPTY_CACHE_TTL)
            return instances
        except Exception as e:
            logger.warning(f"服务发现失败: {e}")
            return []

    async def _sync_discovery(self, service_name: str, group_name: Optional[str]) -> List[Dict[str, Any]]:
        instances = await self._do_discovery(service_name, group_name)
        if not instances:
            raise Exception(f"服务 {service_name} 无可用实例")
        return instances

    async def _http_proxy_request(
        self,
        url: str,
        method: str,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
    ) -> Tuple[int, Dict[str, str], bytes]:
        """代理 HTTP 请求: 返回原始 (status, headers, body_bytes)"""
        session = await self._get_session()
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        client_timeout = aiohttp.ClientTimeout(total=timeout or self.timeout)

        async with session.request(
            method=method, url=url,
            # 网关代理：透传原始字节 body（由上层传入 request.body），保持上游
            # 逐字节验签所需的一致性；Content-Type 由 req_headers 携带。勿改回 json=。
            data=data if data else None,
            headers=req_headers, params=params,
            timeout=client_timeout,
        ) as resp:
            body = await resp.read()
            return resp.status, dict(resp.headers), body

    async def open_stream(
        self,
        service_name: str,
        path: str,
        method: str = "POST",
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> "StreamConnection":
        """
        打开上游流式连接，返回 StreamConnection 以便调用方在提交 SSE 响应前检查 status。

        用法:
            conn = await client.open_stream(...)
            if conn.status != 200:
                body = await conn.read_body()
                return HTTPResponse(body=body, status=conn.status)
            async def stream(response):
                async for chunk in conn.iter_chunks():
                    await response.write(chunk)
            return ResponseStream(stream, ...)
        """
        instances = await self._resolve_instances(service_name, group_name)
        if not instances:
            raise Exception(f"服务 {service_name} 无可用实例")

        instance = self.load_balancer.select_instance(service_name, instances)
        url = f"http://{instance['ip']}:{instance['port']}{path}"

        is_least_conn = self.load_balancer.strategy == "least_connections"
        if is_least_conn:
            self.load_balancer.increment_connection(service_name, instance)

        session = await self._get_session()
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        # SSE 流式代理：不设 total（活跃流不应被总时长上限截断，否则 >timeout 的长回答会被
        # 错误中断），仅用 sock_read 作为「两次读之间」的 gap 超时——真正的停滞才超时。
        # 配合服务端 RESPONSE_TIMEOUT=210s（服务端 gap 上限 > 客户端，停滞时由客户端先干净
        # 超时 TimeoutError，而非服务端 cancel 致 chunked 流被截断 TransferEncodingError）。
        client_timeout = aiohttp.ClientTimeout(
            total=None,
            sock_read=timeout or self.timeout,
        )

        resp = await session.request(
            method=method, url=url,
            # 网关流式代理：同样透传原始字节 body（见 _http_proxy_request 注释）。
            data=data if data else None,
            headers=req_headers, params=params,
            timeout=client_timeout,
        )

        async def _cleanup():
            try:
                await resp.release()
            except Exception:
                pass
            if is_least_conn:
                self.load_balancer.decrement_connection(service_name, instance)

        return StreamConnection(
            status=resp.status,
            headers=dict(resp.headers),
            resp=resp,
            cleanup=_cleanup,
        )

    async def _http_streaming_request(
        self,
        url: str,
        method: str,
        data: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
    ):
        """流式 HTTP 请求: 逐块 yield bytes"""
        session = await self._get_session()
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        # SSE 流式代理：不设 total（活跃流不应被总时长上限截断，否则 >timeout 的长回答会被
        # 错误中断），仅用 sock_read 作为「两次读之间」的 gap 超时——真正的停滞才超时。
        # 配合服务端 RESPONSE_TIMEOUT=210s（服务端 gap 上限 > 客户端，停滞时由客户端先干净
        # 超时 TimeoutError，而非服务端 cancel 致 chunked 流被截断 TransferEncodingError）。
        client_timeout = aiohttp.ClientTimeout(
            total=None,
            sock_read=timeout or self.timeout,
        )

        async with session.request(
            method=method, url=url,
            json=data if data else None,
            headers=req_headers, params=params,
            timeout=client_timeout,
        ) as resp:
            if resp.status != 200:
                body = await resp.read()
                raise Exception(f"上游返回 HTTP {resp.status}: {body[:200]}")
            async for chunk in resp.content.iter_chunked(4096):
                yield chunk

    # ==================== 便捷方法 ====================
    
    async def get(
        self,
        service_name: str,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        GET 请求
        
        Args:
            service_name: 服务名称
            path: 接口路径
            headers: 请求头
            group_name: 服务分组
            
        Returns:
            响应数据
        """
        return await self.call(
            service_name=service_name,
            path=path,
            method="GET",
            headers=headers,
            group_name=group_name
        )
    
    async def post(
        self,
        service_name: str,
        path: str,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        POST 请求
        
        Args:
            service_name: 服务名称
            path: 接口路径
            data: 请求数据
            headers: 请求头
            group_name: 服务分组
            
        Returns:
            响应数据
        """
        return await self.call(
            service_name=service_name,
            path=path,
            method="POST",
            data=data,
            headers=headers,
            group_name=group_name
        )
    
    async def put(
        self,
        service_name: str,
        path: str,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        PUT 请求
        """
        return await self.call(
            service_name=service_name,
            path=path,
            method="PUT",
            data=data,
            headers=headers,
            group_name=group_name
        )
    
    async def delete(
        self,
        service_name: str,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        group_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        DELETE 请求
        """
        return await self.call(
            service_name=service_name,
            path=path,
            method="DELETE",
            headers=headers,
            group_name=group_name
        )


# ==================== 全局单例 ====================

_service_client: Optional[ServiceClient] = None
_singleton_lock = asyncio.Lock()


async def get_service_client(
    load_balance_strategy: str = "round_robin"
) -> ServiceClient:
    """
    获取服务客户端单例（异步安全）

    Args:
        load_balance_strategy: 负载均衡策略

    Returns:
        ServiceClient 实例
    """
    global _service_client
    if _service_client is None:
        async with _singleton_lock:
            # 双重检查，避免重复创建
            if _service_client is None:
                _service_client = ServiceClient(load_balance_strategy)
    elif _service_client.load_balancer.strategy != load_balance_strategy:
        logger.warning(
            f"ServiceClient 已初始化为 {_service_client.load_balancer.strategy} 策略，"
            f"忽略新的策略参数: {load_balance_strategy}"
        )
    return _service_client


async def close_service_client() -> None:
    """关闭服务客户端单例"""
    global _service_client
    async with _singleton_lock:
        if _service_client is not None:
            await _service_client.close()
            _service_client = None
