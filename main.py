import argparse
import json
import os
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from MyAgent.core.agent import ReactCodeAgent
from MyAgent.core.config import load_config
from MyAgent.core.session import ChatSession
from MyAgent.tools.registry import build_default_tool_registry
from MyAgent.clients.llm_factory import build_llm_client


console = Console()


def run_once(task: str, config_path: str | None) -> None:
    # 单次运行模式：适合脚本/自动化场景。
    # 注意：这里每次调用都会重新加载配置、创建 LLM 客户端和工具注册表。
    cfg = load_config(config_path)
    llm = build_llm_client(cfg)
    tools = build_default_tool_registry()

    # ReactCodeAgent 是“推理 + 工具调用”的闭环。
    # 关键参数（如 max_steps、temperature）统一从配置读取，便于你在 config.json/.env 里集中调参。
    agent = ReactCodeAgent(
        llm=llm,
        tools=tools,
        max_steps=cfg.max_steps,
        temperature=cfg.temperature,
        planner_enabled=cfg.planner_enabled,
        context_compress_every=cfg.context_compress_every,
        context_keep_last=cfg.context_keep_last,
    )

    # Session 是“多轮对话状态”的容器：包含历史消息与摘要。
    # 单次运行也用 Session 是为了复用同一套 Agent API（run 接口总是接收 session）。
    session = ChatSession()
    result = agent.run(task=task, session=session)

    console.print(Panel.fit(result.final_text or "(no output)", title="Assistant"))


def interactive(config_path: str | None) -> None:
    # 交互式模式：从这里进入“CLI 菜单”。
    # 和 run_once 不同：interactive() 会在函数内部创建一次 agent/session，
    # 然后在 while True 菜单循环中复用它们，从而获得“多轮上下文连续”的体验。
    cfg = load_config(config_path)
    llm = build_llm_client(cfg)
    tools = build_default_tool_registry()

    agent = ReactCodeAgent(
        llm=llm,
        tools=tools,
        max_steps=cfg.max_steps,
        temperature=cfg.temperature,
        planner_enabled=cfg.planner_enabled,
        context_compress_every=cfg.context_compress_every,
        context_keep_last=cfg.context_keep_last,
    )

    # 这里的 session 会被菜单的所有分支复用。
    # 也就是说：你先执行“新任务”，再进入“多轮对话模式”，上下文仍然延续。
    # 如果你想做“每个任务一个独立会话”，可以把 ChatSession() 的创建移到分支内部。
    session = ChatSession()

    while True:
        # 菜单页：只负责展示选项 + 获取用户输入。
        # 业务逻辑放在下面的 if/elif 分支里，便于你未来扩展更多菜单项。
        console.print(
            "\n" + "=" * 60 + " DM-Agent " + "=" * 60,
            style="bold cyan",
        )
        console.print("1. 执行新任务")
        console.print("2. 多轮对话模式")
        console.print("3. 查看可用工具列表")
        console.print("4. 退出程序")
        choice = console.input("请选择操作 (1-4): ").strip()

        if choice == "1":
            # 分支 1：执行一次任务（但仍然沿用同一个 session，从而积累上下文）。
            task = console.input("请输入任务: ").strip()
            if not task:
                continue
            result = agent.run(task=task, session=session)
            console.print(Panel.fit(result.final_text or "(no output)", title="Assistant"))
        elif choice == "2":
            # 分支 2：多轮对话模式。
            # 这里用一个内层 while True 来持续读取用户输入；用 /exit 退出到主菜单。
            console.print("进入多轮对话模式，输入 /exit 退出。", style="bold")
            while True:
                user_msg = console.input("You> ").strip()
                if user_msg == "/exit":
                    break
                if not user_msg:
                    continue
                # 复用同一个 agent + session，让模型能够看到此前对话历史。
                result = agent.run(task=user_msg, session=session)
                console.print(Panel.fit(result.final_text or "(no output)", title="Assistant"))
        elif choice == "3":
            # 分支 3：列出工具。
            # 这能帮助你理解当前 Agent 能“实际做什么”，以及工具是如何被注入到提示词里的。
            console.print("可用工具:")
            for t in tools.list_tools():
                console.print(f"- {t.name}: {t.description}")
        elif choice == "4":
            # 分支 4：直接 return 退出 interactive()，也就回到 main() 并结束进程。
            return


def main() -> None:
    # main() 是 Python 脚本的标准入口：解析命令行参数并选择运行模式。
    # 设计要点：
    # - 传入 task -> 走 run_once（适合一条命令跑完）
    # - 不传 task -> 走 interactive（适合人类交互式使用）
    parser = argparse.ArgumentParser(description="Minimal DM-Code-Agent compatible implementation")
    parser.add_argument("task", nargs="?", help="task to execute")
    parser.add_argument("--config", default=None, help="path to config.json")
    args = parser.parse_args()

    if args.task:
        run_once(args.task, args.config)
    else:
        interactive(args.config)


if __name__ == "__main__":
    main()
