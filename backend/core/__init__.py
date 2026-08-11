# -*- coding: utf-8 -*-
# @文件说明: 核心基础设施层
'''
核心模块 —— 跨服务共享的基础设施：
- database / db_base / db_types: 共享数据库 engine、声明式 Base、跨方言类型
- cache: 共享 Redis 连接池 + API 响应缓存装饰器（cached_api）
'''
