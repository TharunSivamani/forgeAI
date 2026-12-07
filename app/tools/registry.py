from typing import Dict, List

from app.schemas.tool_manifest import ToolManifest
from app.tools.base import BaseTool


class ToolRegistry:
    """
    Central registry for all available tools.

    Responsibilities:
    - Register tools
    - Retrieve a tool by name
    - List all tools
    - Expose tool manifests for discovery
    """

    def __init__(self):
        self.tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """
        Register a tool using its manifest name.

        Raises ValueError if the name is taken by another tool.
        """
        existing = self.tools.get(tool.manifest.name)
        if existing is not None and existing is not tool:
            raise ValueError(f"Tool '{tool.manifest.name}' is already registered.")
        self.tools[tool.manifest.name] = tool

    def get(self, name: str) -> BaseTool:
        """
        Retrieve a tool by name.
        """
        if name not in self.tools:
            raise ValueError(f"Tool '{name}' is not registered.")

        return self.tools[name]

    def list_tools(self) -> List[str]:
        """
        Return a list of registered tool names.
        """
        return list(self.tools.keys())

    def discover(self) -> List[ToolManifest]:
        """
        Return the manifests of all registered tools.
        """
        return [
            tool.manifest
            for tool in self.tools.values()
        ]