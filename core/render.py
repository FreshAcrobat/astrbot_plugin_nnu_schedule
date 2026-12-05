from urllib.parse import quote


def _cmd_input(input_text: str, show_text: str):
    return f'<qqbot-cmd-input text="{quote(input_text, safe="")}" show="{quote(show_text, safe="")}" reference="false" />'


def title(platform_name: str, label: str) -> str:
    if platform_name == "qq_official":
        return f"# 📆 {label}日课程:\n"
    return f"📆 {label}日课程:\n"


def bind_hint(platform_name: str) -> str:
    if platform_name == "qq_official":
        return f"❌ 你还没有绑定课表哦，请先使用 {_cmd_input('/绑定课表', ' 🔗 绑定课表')} 绑定吧。"
    return "❌ 你还没有绑定课表哦，请先使用 绑定课表 绑定吧。"


def query_hint(platform_name: str) -> str:
    if platform_name == "qq_official":
        return f"\n开始查询: \n{_cmd_input('/今日课表', ' 📆 今日课表')} | {_cmd_input('/明日课表', ' 📆 明日课表')}"
    return ""


def schedule_hint(platform_name: str, other: str, other_label: str) -> str:
    if platform_name == "qq_official":
        return f"\n{_cmd_input(other, other_label)}, 课表对不上? 试试看{_cmd_input('/更新课表', '更新课表')}"
    return ""
