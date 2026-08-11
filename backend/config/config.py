import os
import re
import sys
import yaml
from box import Box
from pathlib import Path

sys.path.insert(0, os.getcwd())

# ================== .env 文件加载 ==================

def _load_dotenv(env_file: Path) -> None:
    """
    手动加载 .env 文件到 os.environ（不依赖 python-dotenv）。

    规则:
        - 忽略空行和 # 开头的注释行
        - key=value 格式，去首尾空格
        - 支持双引号和单引号包裹的值
        - 已存在于 os.environ 的变量不覆盖（命令行 env 优先）
    """
    if not env_file.exists():
        return
    with open(env_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                continue
            key, _, value = line.partition('=')
            key = key.strip()
            value = value.strip()
            # 去掉包裹引号
            if len(value) >= 2:
                if (value.startswith('"') and value.endswith('"')) or \
                   (value.startswith("'") and value.endswith("'")):
                    value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value


# ================== ${ENV} 占位符展开 ==================

_ENV_PATTERN = re.compile(r'\$\{([^}:]+)(?::([^}]*))?\}')

def _coerce_env_value(val: str):
    """
    将 env 字符串值转换为适当的 Python 类型。

    仅对单值 ${...} 占位符的展开结果调用：
      - "true" / "false" → bool
      - 纯整数串（如 "5432"）→ int
      - 纯浮点串（如 "0.7"）→ float
      - 其他 → 原字符串

    数字转换失败时回退为字符串，避免密码等纯数字串被误转。
    """
    if not isinstance(val, str):
        return val
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    # int: 仅纯数字（可带负号），不转超大值（可能是 hex 密钥）
    try:
        ival = int(val)
        # 超过 32 位有符号范围的数字大概率不是端口/pool_size，保留为字符串
        if -2_147_483_648 <= ival <= 2_147_483_647:
            return ival
    except ValueError:
        pass
    # float（不处理如 int，避免 "0.5" 变成 int 0）
    if "." in val:
        try:
            return float(val)
        except ValueError:
            pass
    return val

def _expand_env_vars(obj):
    """
    递归展开配置中的 ${VAR} 和 ${VAR:default} 占位符。

    支持 dict / list / str 三种类型。当整个值是一个 ${...} 占位符时，
    展开结果会尝试类型收敛（"5432"→5432、"true"→True 等）。
    数字/布尔原样返回。
    """
    if isinstance(obj, dict):
        return {k: _expand_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env_vars(item) for item in obj]
    if isinstance(obj, str):
        def _replace(match):
            var_name = match.group(1)
            default = match.group(2) if match.group(2) is not None else ""
            return os.environ.get(var_name, default)
        result = _ENV_PATTERN.sub(_replace, obj)
        # 只有整个值是单个 ${...} 时才做类型收敛（避免部分匹配的误转）
        if _ENV_PATTERN.fullmatch(obj):
            result = _coerce_env_value(result)
        return result
    return obj


# ================== 读取配置信息 ==================

def _load_config():
    """
    从环境变量读取服务启动模式,并加载对应的配置文件。

    环境变量:
        SERVER_START_MODE: 服务启动模式 (dev/pro),默认为 dev

    配置文件:
        dev: backend/config/dev_config.yaml
        pro: backend/config/pro_config.yaml

    加载流程:
        1. 加载对应的 .env.{mode} 文件到 os.environ（不覆盖已设 env）
        2. 读取 YAML 配置文件
        3. 递归展开所有 ${VAR} / ${VAR:default} 占位符

    返回:
        Box: 配置对象,支持点号访问
    """
    # 从环境变量获取启动模式,默认为 dev
    start_mode = os.getenv('SERVER_START_MODE', 'dev').lower()

    # 根据启动模式确定配置文件名
    config_filename = f'{start_mode}_config.yaml'

    # 配置文件路径 (相对于项目根目录或backend目录)
    # 优先尝试从项目根目录加载
    config_path = Path('backend/config') / config_filename
    if not config_path.exists():
        # 如果不存在,尝试从当前目录加载(在backend目录下运行时)
        config_path = Path('config') / config_filename

    # 检查配置文件是否存在
    if not config_path.exists():
        raise FileNotFoundError(f'配置文件不存在: {config_path}')

    # 1. 加载 backend/.env 作为基础环境变量（API keys 等）
    #    然后加载 config/.env.{mode} 覆盖（可按模式设不同的中间件地址等）
    _load_dotenv(config_path.parent.parent / '.env')       # backend/.env
    env_filename = '.env.prod' if start_mode == 'pro' else '.env.dev'
    env_file = config_path.parent / env_filename
    _load_dotenv(env_file)                                 # backend/config/.env.{mode}

    # 2. 读取并解析 YAML 配置文件
    with open(config_path, 'r', encoding='utf-8') as fin:
        raw = yaml.load(fin, Loader=yaml.SafeLoader)

    # 3. 展开 ${ENV} 占位符
    expanded = _expand_env_vars(raw)

    return Box(expanded)


Config = _load_config()