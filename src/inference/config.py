"""推理配置管理"""

import yaml
from pathlib import Path


class InferenceConfig:
    _config = None

    @classmethod
    def load(cls, config_path: str = "configs/inference_config.yaml"):
        if cls._config is None:
            path = Path(config_path)
            if path.exists():
                with open(path, 'r', encoding='utf-8') as f:
                    cls._config = yaml.safe_load(f)
            else:
                cls._config = {}  # 使用默认值
        return cls

    @classmethod
    def get(cls, key: str, default=None):
        if cls._config is None:
            cls.load()
        return cls._config.get(key, default)

    @classmethod
    def reload(cls):
        """重新加载配置"""
        cls._config = None
        cls.load()
