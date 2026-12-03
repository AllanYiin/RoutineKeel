"""Serve the CSV tool from a pinned, separate ToolAnything environment."""

import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tool-home", type=Path, required=True)
    args = parser.parse_args()
    os.environ["TOOLANYTHING_HOME"] = str(args.tool_home.resolve())

    from toolanything.core import ToolRegistry
    from toolanything.runtime import serve
    from toolanything.standard_tools.data import register_data_tools

    tools = ToolRegistry()
    register_data_tools(tools)
    registry = ToolRegistry()
    registry.register(tools.get_tool("standard.data.csv_inspect"))
    serve(stdio=True, registry=registry)


if __name__ == "__main__":
    main()
