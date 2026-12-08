"""Optional dependencies: the writer's SDKs, the portable OCR engine and the MCP server install as extras."""

from __future__ import annotations

import importlib
from types import ModuleType

EXTRA = {"anthropic": "anthropic", "openai": "openai", "rapidocr": "rapidocr", "mcp": "mcp"}


def require(module: str) -> ModuleType:
    """The module, or an error that names the extra to install."""
    try:
        return importlib.import_module(module)
    except ImportError as e:
        extra = EXTRA.get(module.split(".")[0], module)
        raise ImportError(f"{module} is not installed: pip install 'typesafe-computer-use[{extra}]'") from e
