# -*- coding: utf-8 -*-
"""工具层错误：带上错误码，供 MCP 调用方按码处理。"""


class ToolError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__("%s: %s" % (code, message))
