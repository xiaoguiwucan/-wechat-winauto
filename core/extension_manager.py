"""
Extensions loading / unloading / reloading.

Design goals:
- In dev (non-frozen): base_dir is the repo's backend/ directory; extensions live in backend/extensions/
- In frozen exe: base_dir is the exe directory; extensions live in ./extensions/ next to the exe
- Extensions are imported as: import extensions.<ext_name>
- Optional entrypoint: extensions.<ext_name>.extension with register(ctx)/unregister(ctx)
"""

from __future__ import annotations

import importlib
import os
import sys
import time
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional, Set

from config.logging import app_logger
from schemas.tool_calling import tool_registry, ToolRegistry
from database.base import SessionLocal


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_extensions_base_dir() -> str:
    """
    Returns base_dir used to locate extensions package.
    - frozen: directory of the executable
    - dev: backend/ directory (this file lives in backend/core/)
    """
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    # .../backend/core/extension_manager.py -> .../backend
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def get_extensions_pkg_dir(base_dir: Optional[str] = None) -> str:
    base = base_dir or get_extensions_base_dir()
    return os.path.join(base, "extensions")


def _ensure_package_dir(path: str) -> None:
    """
    Ensure directory exists and is a Python package (has __init__.py).
    We do this for the root `extensions/` package to make imports stable.
    """
    os.makedirs(path, exist_ok=True)
    init_file = os.path.join(path, "__init__.py")
    if not os.path.exists(init_file):
        try:
            with open(init_file, "w", encoding="utf-8") as f:
                f.write("# Auto-created to make 'extensions' importable.\n")
        except Exception as e:
            # Not fatal: import may still work with namespace packages, but we prefer explicit packages.
            app_logger.warning(f"[extensions] failed to create {init_file}: {e}")


class ToolRegistryProxy:
    """
    Proxy for ToolRegistry to track tools registered by a single extension.
    Extensions should call ctx.tool_registry.register_tool(tool_instance).
    """

    def __init__(self, inner: ToolRegistry, on_register: Callable[[str], None]):
        self._inner = inner
        self._on_register = on_register

    def register_tool(self, tool_instance: Any) -> None:
        self._inner.register_tool(tool_instance)
        try:
            tool_name = tool_instance.get_name()
        except Exception:
            tool_name = None
        if tool_name:
            self._on_register(tool_name)

    def unregister_tool(self, tool_name: str) -> bool:
        # Allow extensions to optionally clean up tools they own
        return self._inner.unregister_tool(tool_name)

    def get_tool(self, tool_name: str) -> Optional[Any]:
        return self._inner.get_tool(tool_name)

    def list_tools(self) -> List[str]:
        return self._inner.list_tools()


@dataclass
class ExtensionContext:
    """
    Context passed into extensions.<ext>.extension.register(ctx).
    """

    tool_registry: ToolRegistryProxy
    logger: Any

    def db_factory(self):
        return SessionLocal()


@dataclass
class ExtensionState:
    name: str
    loaded: bool = False
    loaded_at: Optional[float] = None
    last_error: Optional[str] = None
    entry_module: Optional[str] = None
    registered_tools: Set[str] = field(default_factory=set)
    module_keys: Set[str] = field(default_factory=set)
    unregister_fn: Optional[Callable[[ExtensionContext], None]] = None


class ExtensionManager:
    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = base_dir or get_extensions_base_dir()
        self.extensions_pkg_dir = get_extensions_pkg_dir(self.base_dir)
        self._states: Dict[str, ExtensionState] = {}

    def _ensure_import_path(self) -> None:
        _ensure_package_dir(self.extensions_pkg_dir)
        # To import "extensions.*", Python needs base_dir on sys.path (base_dir contains the "extensions" folder).
        if self.base_dir not in sys.path:
            sys.path.insert(0, self.base_dir)
            app_logger.info(f"[extensions] added base_dir to sys.path: {self.base_dir}")

    def scan(self) -> List[str]:
        self._ensure_import_path()
        if not os.path.isdir(self.extensions_pkg_dir):
            return []

        names: List[str] = []
        try:
            for entry in os.listdir(self.extensions_pkg_dir):
                if entry.startswith(("_", ".")):
                    continue
                full = os.path.join(self.extensions_pkg_dir, entry)
                if not os.path.isdir(full):
                    continue
                if entry == "__pycache__":
                    continue
                # Require ext package marker
                if not os.path.exists(os.path.join(full, "__init__.py")):
                    continue
                names.append(entry)
        except Exception as e:
            app_logger.error(f"[extensions] scan failed: {e}", exc_info=True)
        names.sort()
        return names

    def list_states(self) -> List[Dict[str, Any]]:
        result = []
        for name in sorted(set(self._states.keys()) | set(self.scan())):
            st = self._states.get(name) or ExtensionState(name=name)
            result.append(
                {
                    "name": st.name,
                    "loaded": st.loaded,
                    "loaded_at": st.loaded_at,
                    "last_error": st.last_error,
                    "entry_module": st.entry_module,
                    "registered_tools": sorted(st.registered_tools),
                    "module_count": len(st.module_keys),
                }
            )
        return result

    def load_all(self) -> Dict[str, Any]:
        names = self.scan()
        ok = 0
        failed = 0
        errors: Dict[str, str] = {}
        for n in names:
            try:
                self.load(n)
                ok += 1
            except Exception as e:
                failed += 1
                errors[n] = str(e)
        return {"total": len(names), "success": ok, "failed": failed, "errors": errors}

    def load(self, ext_name: str) -> ExtensionState:
        from core.license_guard import require_extension_capability
        if not require_extension_capability(ext_name):
            state = self._states.get(ext_name) or ExtensionState(name=ext_name)
            state.last_error = "服务器授权不可用，无法加载扩展"
            raise RuntimeError(state.last_error)

        self._ensure_import_path()

        t0 = time.time()
        state = self._states.get(ext_name) or ExtensionState(name=ext_name)
        state.last_error = None
        state.registered_tools.clear()
        state.module_keys.clear()
        state.unregister_fn = None

        registered_tools: Set[str] = set()

        def on_register(tool_name: str):
            registered_tools.add(tool_name)

        ctx = ExtensionContext(
            tool_registry=ToolRegistryProxy(tool_registry, on_register=on_register),
            logger=app_logger,
        )

        entry_module_name = f"extensions.{ext_name}.extension"
        fallback_module_name = f"extensions.{ext_name}"

        module: ModuleType
        try:
            module = importlib.import_module(entry_module_name)
            state.entry_module = entry_module_name
        except ModuleNotFoundError as e:
            # Only fallback when the missing module is the entrypoint itself
            if getattr(e, "name", "") == entry_module_name:
                module = importlib.import_module(fallback_module_name)
                state.entry_module = fallback_module_name
            else:
                raise

        # Track module keys currently loaded for this extension (prefix-based)
        prefix = f"extensions.{ext_name}"
        state.module_keys = {k for k in sys.modules.keys() if k == prefix or k.startswith(prefix + ".")}

        # Optional register/unregister
        register_fn = getattr(module, "register", None)
        unregister_fn = getattr(module, "unregister", None)
        if callable(register_fn):
            register_fn(ctx)
        if callable(unregister_fn):
            state.unregister_fn = unregister_fn

        state.loaded = True
        state.loaded_at = time.time()
        state.registered_tools = registered_tools

        elapsed = (time.time() - t0) * 1000
        app_logger.info(
            f"[extensions] loaded '{ext_name}' via {state.entry_module} "
            f"(modules={len(state.module_keys)}, tools={len(state.registered_tools)}, {elapsed:.1f}ms)"
        )

        self._states[ext_name] = state
        return state

    def unload(self, ext_name: str) -> ExtensionState:
        state = self._states.get(ext_name) or ExtensionState(name=ext_name)
        if not state.loaded:
            self._states[ext_name] = state
            return state

        t0 = time.time()
        ctx = ExtensionContext(
            tool_registry=ToolRegistryProxy(tool_registry, on_register=lambda _: None),
            logger=app_logger,
        )

        try:
            if state.unregister_fn:
                try:
                    state.unregister_fn(ctx)
                except Exception as e:
                    app_logger.warning(f"[extensions] '{ext_name}' unregister() failed: {e}", exc_info=True)

            # Remove tools registered by this extension
            removed_tools = 0
            for tool_name in list(state.registered_tools):
                if tool_registry.unregister_tool(tool_name):
                    removed_tools += 1

            # Remove modules from sys.modules
            prefix = f"extensions.{ext_name}"
            removed_modules = 0
            for key in list(sys.modules.keys()):
                if key == prefix or key.startswith(prefix + "."):
                    sys.modules.pop(key, None)
                    removed_modules += 1

            state.loaded = False
            state.loaded_at = None
            state.entry_module = None
            state.registered_tools.clear()
            state.module_keys.clear()
            state.unregister_fn = None
            state.last_error = None

            importlib.invalidate_caches()

            elapsed = (time.time() - t0) * 1000
            app_logger.info(
                f"[extensions] unloaded '{ext_name}' (removed_modules={removed_modules}, removed_tools={removed_tools}, {elapsed:.1f}ms)"
            )
            self._states[ext_name] = state
            return state

        except Exception as e:
            state.last_error = str(e)
            app_logger.error(f"[extensions] unload '{ext_name}' failed: {e}", exc_info=True)
            self._states[ext_name] = state
            raise

    def reload(self, ext_name: str) -> ExtensionState:
        self.unload(ext_name)
        return self.load(ext_name)


_extension_manager: Optional[ExtensionManager] = None


def initialize_extension_manager() -> ExtensionManager:
    global _extension_manager
    if _extension_manager is None:
        _extension_manager = ExtensionManager()
    return _extension_manager


def get_extension_manager() -> ExtensionManager:
    if _extension_manager is None:
        raise RuntimeError("ExtensionManager尚未初始化")
    return _extension_manager

