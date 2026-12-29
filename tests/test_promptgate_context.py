"""Adapted from PromptGate v2.5 tests/test_ctxfmt.py using only synthetic messages."""

import unittest

from shiftprobe.promptgate import ctxfmt as C
from shiftprobe.promptgate import translate

REMINDER_CTX = (
    '<system-reminder data-role="user-context">\n'
    "## user_info\n演示\n## identity_context\nSOUL.md\n## SOUL.md\n务实\n"
    "## memory_system\n长期记忆\n</system-reminder>"
)
REMINDER_SUM = (
    '<system-reminder data-role="compact-summary">\n'
    "前情提要：之前修了标题被注入块占据的问题。\n</system-reminder>"
)
REMINDER_META = (
    '<system-reminder data-role="additional-data">\n今天日期 2026-12-28\n</system-reminder>'
)


class CtxFmtTest(unittest.TestCase):
    # ---------- 文本工具 ----------
    def test_01_user_query_and_strip(self):
        t = REMINDER_CTX + "\n<user_query>帮我看下这个 bug</user_query>"
        self.assertEqual(C.user_query_text(t), "帮我看下这个 bug")
        self.assertEqual(C.query_of(t), "帮我看下这个 bug")
        # 多条 <user_query> 取最后一条（压缩后旧提问也在上下文里）
        t2 = "<user_query>旧问题</user_query>\n中间的话\n<user_query>新问题</user_query>"
        self.assertEqual(C.user_query_text(t2), "新问题")
        # 没有 <user_query> → 去掉注入块后的正文
        self.assertEqual(C.query_of(REMINDER_SUM + "\n我自己写的话"), "我自己写的话")
        self.assertEqual(C.strip_reminders(REMINDER_SUM), "")
        self.assertEqual(C.user_query_text(""), "")

    def test_02_split_user_blocks_in_order(self):
        t = (
            "开头的话\n"
            + REMINDER_CTX
            + "\n"
            + REMINDER_META
            + "\n<user_query>问题</user_query>\n结尾"
        )
        blocks = C.split_user_blocks(t)
        self.assertEqual(
            [b["key"] for b in blocks],
            ["plain", "reminder:user-context", "reminder:additional-data", "user_query", "plain"],
        )
        self.assertEqual(
            [b["label"] for b in blocks], ["正文", "身份与上下文", "时间与面板", "真实提问", "正文"]
        )
        for b in blocks:
            self.assertNotIn("pos", b)
            self.assertEqual(b["chars"], len(b["text"]))
        # 未知 data-role 也有标签
        b = C.split_user_blocks('<system-reminder data-role="weird">x</system-reminder>')
        self.assertEqual(b[0]["label"], "提醒 · weird")

    def test_03_context_sections(self):
        self.assertEqual(C.context_sections(REMINDER_CTX), ["用户信息", "身份", "SOUL", "长期记忆"])
        self.assertEqual(C.context_sections("什么都没有"), [])

    # ---------- 单条形态 ----------
    def test_04_system(self):
        r = C.classify_message({"role": "system", "content": "\n# PromptGate\n你是助手。"}, 0)
        self.assertEqual((r["kind"], r["label"], r["headline"]), ("system", "系统提示", "系统提示"))
        self.assertEqual(r["preview"], "# PromptGate")
        self.assertEqual(r["color"], "#6B46C1")

    def test_05_user_variants(self):
        # 注入块 + 真实提问 → 用户提问，说明前面带几块注入
        r = C.classify_message(
            {
                "role": "user",
                "content": REMINDER_CTX + "\n<user_query>帮我看下这个 bug</user_query>",
            },
            0,
        )
        self.assertEqual(r["kind"], "user.query")
        self.assertEqual(r["label"], "用户提问")
        self.assertEqual(r["headline"], "真实提问 · 前面带 1 块注入")
        self.assertEqual(r["preview"], "帮我看下这个 bug")
        self.assertEqual(r["sections"], ["用户信息", "身份", "SOUL", "长期记忆"])
        self.assertEqual([b["label"] for b in r["blocks"]], ["身份与上下文", "真实提问"])
        self.assertNotIn("text", r["blocks"][0])
        # 只有 user-context
        r = C.classify_message({"role": "user", "content": REMINDER_CTX}, 0)
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("user.context", "用户上下文", "身份与上下文")
        )
        self.assertTrue(r["preview"].startswith("## user_info"))
        # 只有 compact-summary
        r = C.classify_message({"role": "user", "content": REMINDER_SUM}, 0)
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("user.summary", "前情提要", "前情提要")
        )
        self.assertIn("前情提要：之前修了", r["preview"])
        # 只有 additional-data
        r = C.classify_message({"role": "user", "content": REMINDER_META}, 0)
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("user.meta", "时间与面板", "时间与面板")
        )
        # 裸提问
        r = C.classify_message({"role": "user", "content": "只回复四个字：已接通。"}, 0)
        self.assertEqual(
            (r["kind"], r["label"], r["headline"], r["preview"]),
            ("user.plain", "用户消息", "用户消息", "只回复四个字：已接通。"),
        )
        # content 为分块数组也能读
        r = C.classify_message(
            {"role": "user", "content": [{"type": "text", "text": "数组里的提问"}]}, 0
        )
        self.assertEqual(r["preview"], "数组里的提问")
        # 摘要里不出现换行
        self.assertNotIn("\n", r["preview"])

    def test_06_assistant_variants(self):
        tc = {
            "id": "call_1",
            "type": "function",
            "function": {"name": "Bash", "arguments": '{"command": "ls -la /opt"}'},
        }
        r = C.classify_message({"role": "assistant", "content": None, "tool_calls": [tc]}, 3)
        self.assertEqual((r["kind"], r["label"]), ("assistant.tool", "工具调用"))
        self.assertEqual(r["headline"], "调用 Bash")
        self.assertEqual(r["preview"], "Bash · ls -la /opt")
        self.assertEqual(r["idx"], 3)
        self.assertIn("工具调用：Bash", r["detail"])
        self.assertIn("参数：", r["detail"])
        self.assertNotIn("—— 正文 ——", r["detail"])
        # 带正文的工具调用
        r = C.classify_message(
            {"role": "assistant", "content": "我先看一下目录。", "tool_calls": [tc]}, 0
        )
        self.assertIn("—— 正文 ——\n我先看一下目录。", r["detail"])
        self.assertEqual(r["chars"], len("我先看一下目录。"))
        # 四个以上工具 → 「等 N 个」
        many = [{"id": f"c{i}", "function": {"name": f"T{i}", "arguments": "{}"}} for i in range(4)]
        r = C.classify_message({"role": "assistant", "content": "", "tool_calls": many}, 0)
        self.assertEqual(r["headline"], "调用 T0 / T1 / T2 等 4 个")
        # 纯正文
        r = C.classify_message({"role": "assistant", "content": "已经接通了。"}, 0)
        self.assertEqual(
            (r["kind"], r["label"], r["preview"]), ("assistant.text", "模型回复", "已经接通了。")
        )
        # 空正文
        r = C.classify_message({"role": "assistant", "content": None}, 0)
        self.assertEqual((r["kind"], r["label"]), ("assistant.empty", "模型（无正文）"))
        self.assertIn("没有正文", r["preview"])

    def test_07_tool_variants(self):
        def tool(text, name="Bash"):
            return C.classify_message(
                {"role": "tool", "tool_call_id": "x", "content": text}, 0, {"x": name}
            )

        r = tool("Stdout:\nhello world\nsecond line\nExit Code: 0")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"], r["preview"]),
            ("tool.cmd", "命令输出", "Bash · 命令输出 · 退出码 0", "hello world"),
        )
        r = tool("Stderr:\nboom\nExit Code: 1")
        self.assertEqual(r["headline"], "Bash · 命令输出 · 退出码 1")
        self.assertEqual(r["preview"], "boom")
        r = tool("Stdout:\n(empty)\nExit Code: 0")
        self.assertEqual(r["preview"], "（无输出）")
        r = tool("   \n".join([f"{i}→line {i}" for i in range(1, 6)]), "Read")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"], r["preview"]),
            ("tool.read", "读取文件", "Read · 文件片段 行 1–5", "line 1"),
        )
        r = tool("Successfully edited file: C:\\tmp\\a.py\napplied 2 edits", "Edit")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"], r["preview"]),
            ("tool.edit", "修改文件", "Edit · 已修改", "C:\\tmp\\a.py"),
        )
        r = tool("Successfully created and wrote to new file: D:\\x\\y.txt", "Write")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("tool.write", "新建文件", "Write · 已新建")
        )
        r = tool(
            '[{"file":"a.py","line":3,"text":"foo"},{"file":"b.py","line":9,"text":"bar"}]', "Grep"
        )
        self.assertEqual(
            (r["kind"], r["label"], r["headline"], r["preview"]),
            ("tool.search", "搜索命中", "Grep · 搜索命中 2 条", "a.py:3 foo"),
        )
        r = tool('[{"type":"text","text":"[Image 1200x800] screenshot"}]', "ViewImage")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("tool.image", "图片", "ViewImage · 图片")
        )
        self.assertEqual(r["preview"], "[Image 1200x800]")
        r = tool(
            "<persisted-output>\nOutput too large (71.5KB). Full output saved to: C:\\Users\\x\\out.txt\n</persisted-output>"
        )
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]),
            ("tool.persisted", "超长输出", "Bash · 超长输出 71.5KB"),
        )
        self.assertEqual(r["preview"], "完整输出已落盘：C:\\Users\\x\\out.txt")
        r = tool("随便一段工具输出\n第二行")
        self.assertEqual(
            (r["kind"], r["label"], r["headline"]), ("tool.other", "工具结果", "Bash · 输出")
        )
        # 没有工具名映射
        r = C.classify_message({"role": "tool", "content": "Stdout:\nx\nExit Code: 0"}, 0)
        self.assertEqual(r["headline"], "工具 · 命令输出 · 退出码 0")
        # 其他 role
        r = C.classify_message({"role": "weird", "content": "hi"}, 0)
        self.assertEqual((r["kind"], r["label"], r["headline"]), ("other", "其他", "weird"))

    def test_08_classify_messages_maps_tool_names(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": REMINDER_SUM},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_a",
                        "type": "function",
                        "function": {"name": "Bash", "arguments": '{"command":"pwd"}'},
                    },
                    {
                        "id": "call_b",
                        "type": "function",
                        "function": {"name": "Read", "arguments": '{"file_path":"/a.txt"}'},
                    },
                ],
            },
            {"role": "tool", "tool_call_id": "call_a", "content": "Stdout:\n/opt\nExit Code: 0"},
            {"role": "tool", "tool_call_id": "call_b", "content": "1→x\n2→y\n3→z"},
        ]
        rows = C.classify_messages(msgs)
        self.assertEqual(
            [r["kind"] for r in rows],
            ["system", "user.summary", "assistant.tool", "tool.cmd", "tool.read"],
        )
        self.assertEqual(rows[3]["tool_name"], "Bash")
        self.assertEqual(rows[4]["tool_name"], "Read")
        self.assertEqual([r["idx"] for r in rows], [0, 1, 2, 3, 4])
        for r in rows:
            for k in ("label", "color", "bg", "size", "headline", "preview", "detail"):
                self.assertTrue(r[k], f"{r['kind']} 缺 {k}")
            self.assertRegex(r["color"], r"^#[0-9A-Fa-f]{6}$")
            self.assertTrue(r["size"].endswith("字"))
        self.assertEqual(C.classify_messages([]), [])

    def test_09_palette_is_distinguishable(self):
        # 预设框架：主要形态各自有独立颜色，不是全灰
        kinds = [
            "system",
            "user.query",
            "user.context",
            "user.summary",
            "assistant.text",
            "assistant.tool",
            "tool.cmd",
            "tool.read",
            "tool.edit",
            "tool.search",
            "tool.image",
        ]
        colors = [C.KIND_STYLE[k][1] for k in kinds]
        self.assertEqual(len(set(colors)), len(kinds), colors)
        bgs = [C.KIND_STYLE[k][2] for k in kinds]
        self.assertEqual(len(set(bgs)), len(bgs), bgs)
        for k, (lab, fg, bg) in C.KIND_STYLE.items():
            self.assertTrue(lab and fg.startswith("#") and bg.startswith("#"), k)

    def test_10_info_line(self):
        r = C.classify_message({"role": "user", "content": REMINDER_CTX}, 0)
        line = C.info_line(r)
        self.assertIn("用户上下文", line)
        self.assertIn("含：用户信息 / 身份 / SOUL / 长期记忆", line)
        r = C.classify_message(
            {"role": "user", "content": REMINDER_CTX + "<user_query>问</user_query>"}, 0
        )
        line = C.info_line(r)
        self.assertIn("用户提问", line)
        self.assertIn("身份与上下文", line)
        self.assertIn("真实提问", line)
        self.assertIn("含：用户信息 / 身份 / SOUL / 长期记忆", line)
        self.assertIn("字", line)

    def test_11_part_style_distinct_and_cycles(self):
        # 全屏查看的划分规则：每次请求一个部分，相邻部分底色必须不同
        styles = [C.part_style(i) for i in range(len(C.PART_STYLES))]
        self.assertEqual(len({s["bg"] for s in styles}), len(styles))
        self.assertTrue(
            all(s["accent"].startswith("#") and s["bg"].startswith("#") for s in styles)
        )
        self.assertEqual(styles[0]["label"], "部分 1")
        self.assertEqual(styles[1]["label"], "部分 2")
        self.assertNotEqual(styles[0]["bg"], styles[1]["bg"])
        # 超过一轮循环，序号继续递增
        n = len(C.PART_STYLES)
        self.assertEqual(C.part_style(n)["bg"], C.part_style(0)["bg"])
        self.assertEqual(C.part_style(n)["label"], f"部分 {n + 1}")


class TranslateHelpersTest(unittest.TestCase):
    """PromptGate 的离线直译和分块。"""

    tr = translate

    def test_01_needs_translation(self):
        T = self.tr
        self.assertTrue(T.needs_translation("You are a helpful assistant.", "中文"))
        self.assertFalse(T.needs_translation("这是一段纯中文的内容。", "中文"))
        self.assertFalse(T.needs_translation("   ", "中文"))
        self.assertTrue(T.needs_translation("请把这段翻成英文", "English"))
        self.assertFalse(T.needs_translation("Hello world, pure English.", "English"))

    def test_02_chunk_text_respects_limit_and_keeps_content(self):
        T = self.tr
        text = "\n".join(f"第{i}段：" + ("这是一句用来测试切块的长文本。" * 6) for i in range(12))
        chunks = T.chunk_text(text, max_chars=300)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 300 for c in chunks), [len(c) for c in chunks])
        self.assertEqual("".join(chunks), text)  # 不丢字符
        self.assertEqual(T.chunk_text("   "), [])
        self.assertEqual(T.chunk_text("短文本"), ["短文本"])
        hard = "A" * 700  # 无标点的超长单段也能切
        cs = T.chunk_text(hard, max_chars=200)
        self.assertTrue(all(len(c) <= 200 for c in cs), [len(c) for c in cs])
        self.assertEqual("".join(cs), hard)

    def test_03_offline_local_dictionary_no_network(self):
        """本地词典翻译：模块里没有任何联网/调 API 的入口，断网（socket 直接报错）也能译。"""
        import socket

        T = self.tr
        for gone in ("chat_url", "call_chat", "endpoint_provider", "build_translate_messages"):
            self.assertFalse(hasattr(T, gone), gone)
        with open(T.__file__, encoding="utf-8") as fh:
            src = fh.read()
        for bad in ("urllib", "http.client", "requests", "socket"):
            self.assertNotIn(bad, src)
        real_socket = socket.socket

        def boom(*a, **k):
            raise AssertionError("本地翻译不该碰网络")

        socket.socket = boom
        try:
            out = T.translate_text("Be brief. Read the file.", "中文")
        finally:
            socket.socket = real_socket
        self.assertIn("保持简洁", out)
        self.assertIn("文件", out)

    def test_04_en_to_zh_common_sentences(self):
        T = self.tr
        out = T.translate_text(
            "You are WorkBuddy.\n# Rules\nBe brief.\n# Tools\nBash, Read, Edit.", "中文"
        )
        for piece in ("你是 WorkBuddy", "# 规则", "保持简洁", "# 工具", "Bash", "编辑"):
            self.assertIn(piece, out)
        self.assertIn("，", out)
        self.assertNotIn("， ", out)  # 全角标点后不多空格
        out2 = T.translate_text(
            "Click the button to open the full screen view, then check the translation.", "中文"
        )
        for piece in ("点击", "按钮", "全屏", "视图", "检查", "翻译"):
            self.assertIn(piece, out2)
        self.assertNotIn("这按钮", out2)  # 冠词 the/a/an 译中文时省略
        self.assertEqual(T.translate_text("   ", "中文"), "")
        self.assertNotIn("You", T.translate_text("You and I", "中文"))

    def test_05_zh_to_en_common_sentences(self):
        T = self.tr
        out = T.translate_text("帮我看下这个 bug", "English")
        self.assertIn("take a look", out.lower())
        self.assertIn("bug", out)
        out2 = T.translate_text(
            "现在点击历史的时候会卡一下，点开全屏的时候，也需要卡一会儿", "English"
        )
        for piece in ("click", "history", "lag", "full screen", "need"):
            self.assertIn(piece, out2.lower())
        self.assertNotIn("point", out2.lower())  # 单字不再反向拆词（点开 ≠ point 开）
        out3 = T.translate_text("查看相关功能并且直接增加一会儿", "English")
        for piece in ("view", "feature", "directly"):
            self.assertIn(piece, out3.lower())
        # 认不出的词整块保留，不逐字拆
        out4 = T.translate_text("这个东西叫螺蛳粉", "English")
        self.assertIn("螺蛳粉", out4)

    def test_06_protect_code_paths_and_inline(self):
        T = self.tr
        bs = chr(92)  # 反斜杠单写，避开命令行转义
        win_path = "C:" + bs + "Users" + bs + "demo" + bs + "app.py"
        win_json = "C:" + bs + "tmp" + bs + "x.json"
        text = (
            "Run `npm run build` in /opt/api-hub with --verbose.\n"
            "```python\nprint('hello world')\n```\n"
            "Open "
            + win_path
            + " or https://example.com/a/b?x=1 and check snake_case_name and camelCaseName.\n"
            "Contact dev@example.com about v1.2.3.\n"
            "<system-reminder>keep me</system-reminder>"
        )
        out = T.translate_text(text, "中文")
        kept = [
            "`npm run build`",
            "/opt/api-hub",
            "--verbose",
            "```python\nprint('hello world')\n```",
            win_path,
            "https://example.com/a/b?x=1",
            "snake_case_name",
            "camelCaseName",
            "dev@example.com",
            "v1.2.3",
            "<system-reminder>",
            "</system-reminder>",
        ]
        for k in kept:
            self.assertIn(k, out, k)
        # 中文 → 英文同样原样保留
        out2 = T.translate_text(
            "请检查 `foo_bar` 并打开 " + win_json + "，参考 https://a.b/c", "English"
        )
        for k in ("`foo_bar`", win_json, "https://a.b/c"):
            self.assertIn(k, out2, k)

    def test_07_skip_same_language_and_bad_target(self):
        T = self.tr
        self.assertEqual(T.translate_text("纯中文内容", "中文"), "纯中文内容")
        self.assertEqual(
            T.translate_text("Hello world, pure English.", "English"), "Hello world, pure English."
        )
        with self.assertRaises(T.TranslateError):
            T.translate_text("Hello", "日本語")
        self.assertEqual(T.target_name("中文"), "简体中文")
        self.assertEqual(T.target_name("English"), "English")

    def test_08_chunks_progress_and_whole_text_conserved(self):
        T = self.tr
        prog, seen = [], []
        real = T._translate_chunk

        def spy(chunk, target):
            seen.append(chunk)
            return real(chunk, target)

        text = "\n".join(f"Line {i}: read the file and check the result." for i in range(90))
        T._translate_chunk = spy
        try:
            out = T.translate_text(
                text, "中文", progress=lambda d, t: prog.append((d, t)), max_chars=300
            )
        finally:
            T._translate_chunk = real
        self.assertGreater(len(seen), 1)
        self.assertTrue(all(len(c) <= 300 for c in seen))
        self.assertEqual("".join(seen), text)  # 分块不丢字、不改顺序
        self.assertEqual(prog[-1], (len(seen), len(seen)))
        self.assertIn("文件", out)
        self.assertEqual(out.count("\n"), text.count("\n"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
