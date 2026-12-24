"""Prompt templates and system messages (compatible with the original EAgent tool markers)."""
import os

from . import paths

ERR_EMPTY_WEB = "程序报错了，你再试一次，多次这样就算了"
ERR_EMPTY_API = "报错了，可能是读了不支持的文件。API只支持 图片/纯文本 ，不支持pdf/doc/excel等"
ERR_NO_TOOL = ("报错了，我看你刚刚输出内容包含[_识别头_完全保留本行注释]这几个字，我识别到了但没响应。"
               "你要用工具就再试一次，如果不用就忽略这提示。还有就是，假设你想写[open_识别头]，却误写[openfile_识别头]，避免这个幻觉的出现")
MSG_DENIED = "停下！现在啥也别做，等我指示"
MSG_NEW_CHAT = "现在开始根据这提示词跟我对话"
MSG_OLD_CHAT = "原临时文件夹已被清空，现临时文件夹为{temp}。现在啥都别做，等我指示。"


def default_system_prompt():
    with open(paths.resource_path("default_prompt.txt"), "r", encoding="utf-8") as f:
        return f.read()


def build_system_prompt(config, workdir, temp_dir, skills_dir):
    custom = (config.get("system_prompt") or "").strip("\ufeff")
    text = custom if custom.strip() else default_system_prompt()
    text = text.replace("{{WORKDIR}}", workdir or "")
    text = text.replace("{{TEMP_WORKDIR}}", temp_dir or "")
    text = text.replace("{{SKILLS_DIR}}", skills_dir or "")
    text = text.replace(r"C:\_EAgent\SKILL\\", (skills_dir or "") + "\\")
    text = text.replace(r"C:\_EAgent\SKILL", skills_dir or "")
    text = text.replace(r"C:\_EAgent\Run_TEMP", temp_dir or "")
    return text


def with_auto_append(text, auto_append, enabled=True):
    if enabled and auto_append:
        return text + "\n" + auto_append
    return text
