"""配置加载。"""
import os
import yaml


def load_config(path: str = "configs/config.yaml") -> dict:
    if not os.path.exists(path):
        example = "configs/config.example.yaml"
        if os.path.exists(example):
            path = example
        else:
            raise FileNotFoundError(f"config not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
