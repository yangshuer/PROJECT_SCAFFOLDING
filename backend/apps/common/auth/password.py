# -*- coding: utf-8 -*-
# @时间: 2026-04-06
# @开发者: yangshuer
# @文件说明: 密码哈希与验证工具

"""
使用 bcrypt 库进行密码哈希 (不依赖 passlib, 兼容 bcrypt>=4.0)。

使用方式:
    from backend.apps.common.auth.password import hash_password, verify_password

    hashed = hash_password("mypassword")
    is_valid = verify_password("mypassword", hashed)
"""

import bcrypt


def hash_password(password: str, rounds: int = 12) -> str:
    """对密码进行 bcrypt 哈希, 返回 utf-8 字符串"""
    return bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(rounds=rounds),
    ).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """验证密码是否匹配哈希"""
    return bcrypt.checkpw(
        password.encode("utf-8"),
        password_hash.encode("utf-8"),
    )
