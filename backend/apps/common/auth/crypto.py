# -*- coding: utf-8 -*-
# @文件说明: PII 字段加密/解密工具 — AES-256-GCM

"""
用于敏感字段（如身份证号、手机号）的加密存储。
加密密钥从配置 ``security.encryption_key`` 读取（32 字节 hex）。
"""

import base64
import hashlib
import os
import logging

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.config import Config

logger = logging.getLogger(__name__)

_NONCE_SIZE = 12  # AES-GCM 标准 nonce 长度


def _get_encryption_key() -> bytes:
    """从配置获取加密密钥"""
    key_hex = Config.security.get("encryption_key", "")
    if not key_hex:
        raise RuntimeError("security.encryption_key not configured")
    return bytes.fromhex(key_hex)


def encrypt_field(plaintext: str) -> str:
    """AES-256-GCM 加密，返回 base64 编码的 nonce+ciphertext"""
    key = _get_encryption_key()
    nonce = os.urandom(_NONCE_SIZE)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_field(encrypted: str) -> str:
    """AES-256-GCM 解密，输入为 base64 编码的 nonce+ciphertext"""
    key = _get_encryption_key()
    raw = base64.b64decode(encrypted)
    nonce = raw[:_NONCE_SIZE]
    ciphertext = raw[_NONCE_SIZE:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")


def hash_id_number(id_number: str) -> str:
    """SHA-256 哈希身份证号，用于唯一性校验"""
    return hashlib.sha256(id_number.encode("utf-8")).hexdigest()


def mask_real_name(name: str) -> str:
    """脱敏姓名：保留第一个字，其余用 * 替代"""
    if len(name) <= 1:
        return name
    return name[0] + "*" * (len(name) - 1)


def mask_id_number(id_number: str) -> str:
    """脱敏身份证号：保留前3位和后4位"""
    if len(id_number) <= 7:
        return id_number
    return id_number[:3] + "*" * (len(id_number) - 7) + id_number[-4:]
