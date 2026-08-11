# -*- coding: utf-8 -*-
# @文件说明: 邮件模板 — 验证码邮件 HTML（中性品牌，供脚手架替换）

_BRAND = "YourApp"


def get_verification_code_html(code: str, expire_minutes: int = 5) -> str:
    """
    生成验证码邮件 HTML 内容。

    Args:
        code: 6 位验证码
        expire_minutes: 过期时间（分钟）
    """
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background-color:#F5F5F5;font-family:sans-serif;">
<div style="max-width:600px;margin:40px auto;background-color:#FFFFFF;border-radius:12px;overflow:hidden;border:1px solid #E8E8E8;">
  <!-- Header -->
  <div style="background-color:#1677FF;padding:32px;text-align:center;">
    <h1 style="margin:0;color:#FFFFFF;font-size:24px;font-weight:600;">{_BRAND}</h1>
  </div>
  <!-- Body -->
  <div style="padding:40px 32px;">
    <p style="margin:0 0 24px;font-size:16px;color:#333333;">您好，</p>
    <p style="margin:0 0 32px;font-size:16px;color:#333333;">您的验证码为：</p>
    <div style="text-align:center;margin:0 0 32px;">
      <span style="display:inline-block;font-size:36px;font-weight:700;color:#1677FF;letter-spacing:8px;background-color:#F5F5F5;padding:16px 40px;border-radius:8px;">{code}</span>
    </div>
    <p style="margin:0 0 16px;font-size:14px;color:#666666;">验证码 {expire_minutes} 分钟内有效，请勿泄露给他人。</p>
    <p style="margin:0;font-size:14px;color:#999999;">如非本人操作，请忽略此邮件。</p>
  </div>
  <!-- Footer -->
  <div style="padding:24px 32px;background-color:#F5F5F5;text-align:center;">
    <p style="margin:0;font-size:12px;color:#999999;">此邮件由系统自动发送，请勿回复</p>
  </div>
</div>
</body>
</html>"""


def get_verification_code_text(code: str, expire_minutes: int = 5) -> str:
    """纯文本版本（备用）"""
    return f"【{_BRAND}】您的验证码为：{code}，{expire_minutes}分钟内有效。如非本人操作，请忽略此邮件。"
