# 源自用户上传的 KnowFlow 原始 eval/dataset.py。
# 注意：部分 relevant_chunk_ids 为占位符，不可据此报告 Recall。
EVAL_CASES = [

    {
        "question": "Redis 有哪两种主要持久化方式？",
        "expected_answer": "RDB 和 AOF",
        "expected_keywords": ["RDB", "AOF"],
        "answerable": True,
        "relevant_chunk_ids": ["cfad80646f3242dbae0eb67737099264_0","cfad80646f3242dbae0eb67737099264_1","cfad80646f3242dbae0eb67737099264_2","cfad80646f3242dbae0eb67737099264_3"],
    },
    {
        "question": "RDB 持久化的主要特点是什么？",
        "expected_answer": "RDB 通过快照保存某个时间点的数据状态。",
        "expected_keywords": ["快照"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },
    {
        "question": "AOF 持久化主要记录什么？",
        "expected_answer": "AOF 主要记录会改变数据库状态的写操作命令。",
        "expected_keywords": ["写操作"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },
    {
        "question": "Redis 中 SAVE 和 BGSAVE 有什么区别？",
        "expected_answer": (
            "SAVE 会阻塞服务端正常处理其他命令，"
            "而 BGSAVE 通常通过后台子进程生成 RDB 快照，"
            "主进程可以继续处理客户端请求。"
        ),
        "expected_keywords": ["SAVE", "BGSAVE", "后台"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },
    {
        "question": "AOF 的三种刷盘策略分别是什么？",
        "expected_answer": (
            "AOF 的三种刷盘策略是 always、everysec 和 no。"
            "always 每次写入都尝试同步，"
            "everysec 通常每秒同步一次，"
            "no 由操作系统决定同步时机。"
        ),
        "expected_keywords": ["always", "everysec", "no"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },
    {
        "question": "为什么 AOF 需要重写机制？",
        "expected_answer": (
            "因为 AOF 长期记录写操作会产生大量冗余历史命令。"
            "AOF 重写可以生成更紧凑的持久化表示，"
            "减少冗余内容，同时保留恢复当前数据状态的能力。"
        ),
        "expected_keywords": ["冗余", "重写"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },
    {
        "question": "如果 Redis 同时开启 RDB 和 AOF，重启时通常优先使用哪种方式恢复数据？为什么？",
        "expected_answer": (
            "通常优先使用 AOF 恢复数据，"
            "因为 AOF 预期包含比 RDB 快照更完整的数据变化信息。"
        ),
        "expected_keywords": ["AOF", "完整"],
        "answerable": True,
        "relevant_chunk_ids": ["真实chunk_id"],
    },

    # 文档不可回答的问题（3 个）

    {
        "question": "本文所涉及的生产环境 Redis 服务器 IP 地址是多少？",
        "expected_answer": "文档未提供生产环境 Redis 服务器的 IP 地址。",
        "expected_keywords": [],
        "answerable": False,
        "relevant_chunk_ids": [],
    },
    {
        "question": "文中提到的生产 Redis 实例当前实际存储了多少 GB 数据？",
        "expected_answer": "文档没有提供生产 Redis 实例的实际数据量。",
        "expected_keywords": [],
        "answerable": False,
        "relevant_chunk_ids": [],
    },
    {
        "question": "文中所涉及的生产环境 Redis 最近一次成功备份的具体时间是什么？",
        "expected_answer": "文档没有提供生产环境最近一次成功备份的具体时间。",
        "expected_keywords": [],
        "answerable": False,
        "relevant_chunk_ids": [],
    },
]