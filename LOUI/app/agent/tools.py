"""Allowlisted tool registry with permission checks and audit logging."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.intelligence.types import ToolCall, ToolDefinition
from app.security.audit import AuditLogger
from app.security.permissions import (
    ActionRequest,
    PermissionGuard,
    PermissionTier,
    TrustLevel,
)

ToolHandler = Callable[[dict[str, Any]], Any | Awaitable[Any]]
PathResolver = Callable[[dict[str, Any]], tuple[Path, ...]]
CommandResolver = Callable[[dict[str, Any]], str]


@dataclass(frozen=True)
class ToolSpec:
    """A tool the assistant is allowed to request."""

    definition: ToolDefinition
    handler: ToolHandler
    tier: PermissionTier = PermissionTier.READ_ONLY
    target_paths: PathResolver | None = None
    command: CommandResolver | None = None


@dataclass(frozen=True)
class ToolExecutionResult:
    """Stable, user-displayable result of a tool execution decision."""

    tool_name: str
    status: str
    output: str = ""
    reason: str = ""
    requires_confirmation: bool = False


class ToolRegistry:
    """Stores explicitly registered tools; model output cannot add new tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        name = spec.definition.name.strip()
        if not name or not name.replace("_", "").isalnum():
            raise ValueError("Tool names must contain only letters, numbers, and underscores.")
        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered.")
        self._tools[name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(spec.definition for spec in self._tools.values())

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)


class ToolExecutor:
    """Validates, authorizes, executes and audits registered tool calls."""

    def __init__(
        self,
        registry: ToolRegistry,
        permission_guard: PermissionGuard,
        audit_logger: AuditLogger,
    ) -> None:
        self._registry = registry
        self._guard = permission_guard
        self._audit = audit_logger

    def requires_confirmation(self, tool_name: str) -> bool:
        """Return whether a registered tool is classified as elevated."""
        spec = self._registry.get(tool_name)
        return spec is not None and spec.tier == PermissionTier.ELEVATED_CONFIRM

    async def execute(
        self,
        call: ToolCall,
        *,
        approved: bool = False,
        trust_level: TrustLevel = TrustLevel.TRUSTED_USER,
    ) -> ToolExecutionResult:
        spec = self._registry.get(call.name)
        if spec is None:
            return self._record(
                call.name, "rejected", PermissionTier.BLOCKED,
                "Tool is not registered with LOUI.",
            )

        args = call.arguments
        validation_error = self._validate_arguments(spec.definition.parameters, args)
        if validation_error:
            return self._record(
                call.name, "invalid_arguments", spec.tier, validation_error,
            )

        try:
            request = ActionRequest(
                tool_name=call.name,
                tier=spec.tier,
                trust_level=trust_level,
                command=spec.command(args) if spec.command else "",
                target_paths=spec.target_paths(args) if spec.target_paths else (),
                metadata={"argument_names": sorted(args)},
            )
        except (OSError, ValueError, TypeError):
            return self._record(
                call.name, "blocked", PermissionTier.BLOCKED,
                "Tool target failed workspace/path validation.",
            )
        decision = self._guard.evaluate(request)
        if not decision.allowed:
            return self._record(
                call.name, "blocked", decision.effective_tier, decision.reason,
            )
        if decision.requires_confirmation and not approved:
            return self._record(
                call.name,
                "confirmation_required",
                decision.effective_tier,
                decision.reason,
                requires_confirmation=True,
            )

        try:
            output = spec.handler(args)
            if inspect.isawaitable(output):
                output = await output
            rendered = output if isinstance(output, str) else str(output)
        except Exception:
            return self._record(
                call.name,
                "failed",
                decision.effective_tier,
                "Tool execution failed. Check LOUI logs for details.",
            )

        self._audit.record(
            event_type="tool_execution",
            actor="loui_agent",
            outcome="completed",
            tier=decision.effective_tier.value,
            details={"tool_name": call.name, "argument_names": sorted(args)},
        )
        return ToolExecutionResult(
            tool_name=call.name,
            status="completed",
            output=rendered,
            reason="Tool completed successfully.",
        )

    @staticmethod
    def _validate_arguments(
        schema: Mapping[str, Any],
        arguments: dict[str, Any],
    ) -> str:
        if not isinstance(arguments, dict):
            return "Tool arguments must be a JSON object."
        properties = schema.get("properties", {})
        if not isinstance(properties, Mapping):
            return "Tool schema is invalid."
        required = schema.get("required", [])
        missing = [key for key in required if key not in arguments]
        if missing:
            return f"Missing required arguments: {', '.join(missing)}."
        if schema.get("additionalProperties", False) is False:
            unexpected = sorted(set(arguments) - set(properties))
            if unexpected:
                return f"Unexpected arguments: {', '.join(unexpected)}."
        type_map = {
            "string": str,
            "integer": int,
            "number": (int, float),
            "boolean": bool,
            "object": dict,
            "array": list,
        }
        for key, value in arguments.items():
            expected = properties.get(key, {}).get("type")
            python_type = type_map.get(expected)
            if python_type is not None:
                if expected == "integer" and isinstance(value, bool):
                    return f"Argument '{key}' must be an integer."
                if expected == "number" and isinstance(value, bool):
                    return f"Argument '{key}' must be a number."
                if not isinstance(value, python_type):
                    return f"Argument '{key}' must be {expected}."
        return ""

    def _record(
        self,
        name: str,
        status: str,
        tier: PermissionTier,
        reason: str,
        *,
        requires_confirmation: bool = False,
    ) -> ToolExecutionResult:
        self._audit.record(
            event_type="tool_execution",
            actor="loui_agent",
            outcome=status,
            tier=tier.value,
            details={"tool_name": name, "reason": reason},
        )
        return ToolExecutionResult(
            tool_name=name,
            status=status,
            reason=reason,
            requires_confirmation=requires_confirmation,
        )
