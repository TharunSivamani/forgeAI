from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult


@dataclass(frozen=True)
class ApprovalRequest:
    """What the user is shown before a tool call is allowed to run."""

    # One line: "Overwrite src/app.py".
    reason: str
    # A unified diff (or plain text) showing the change, when the tool can compute one.
    preview: str | None = None


class BaseTool(ABC):
    manifest: ToolManifest

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        raise NotImplementedError

    def needs_approval(self, **arguments) -> ApprovalRequest | None:  # noqa: ARG002
        """Ask the user before running these arguments? None means no.

        Runs before `execute` with the same arguments, inside the chat's workspace context.
        A tool that can change things should return a request that shows what will change;
        reads and calculations return None. Raising makes the caller ask anyway.
        """
        return None
