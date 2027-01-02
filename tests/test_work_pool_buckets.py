"""工作池的分桶与去噪: 谁该进池、谁该出池、查空要不要留记忆。

背景(2027-01-02): 扩面池里 4 千多个名字是上一轮已经查空过的,却因为没有"查空几次"的记忆,
每 7 天被无条件重扫一遍;另有 5 百多个名字是 gfriends 文件名噪声(`あき21歳`、`屑男BOX3`),
在任何站点都查不到,却和正常名字一样排队吃 `--limit` 的配额。
"""

from __future__ import annotations

from scraper import aggregate


def test_script_buckets():
    assert aggregate.name_script("一之瀬瞳") == "kanji"
    assert aggregate.name_script("あおい小春") == "kana"
    assert aggregate.name_script("三上悠亜") == "kanji"  # 々 不是假名
    assert aggregate.name_script("Abe Kanna") == "roman"
    assert aggregate.name_script("Miku 未来") == "mix"
    assert aggregate.name_script("น้องแนท") == "other"


def test_noise_detection():
    # 文件名噪声: 编号、标点、装饰符、BOX
    for name in ("あき21歳", "Misaki19", "屑男BOX3", "♡みるく♡", "Marin.", "M@MI"):
        assert aggregate.name_script(name) == aggregate.NOISE_BUCKET, name
    # AllMovies 多人合串
    for name in ("桜井涼子(白鳥美香)", "A|B", "A/B", "A、B"):
        assert aggregate.name_script(name) == aggregate.NOISE_BUCKET, name
    # 这些是真条目: 尊称/中点/空格都不算噪声
    for name in ("あみちゃん", "てんしちゃん", "アテナ・ファリス", "一二三 鈴", "Abe Kanna"):
        assert aggregate.name_script(name) != aggregate.NOISE_BUCKET, name


def test_filter_pool_excludes_noise_by_default():
    names = ["一之瀬瞳", "あみちゃん", "Abe Kanna", "屑男BOX3", "あき21歳"]
    assert aggregate.filter_pool(names) == ["一之瀬瞳", "あみちゃん", "Abe Kanna"]


def test_filter_pool_by_script():
    names = ["一之瀬瞳", "あみちゃん", "Abe Kanna", "Miku 未来"]
    assert aggregate.filter_pool(names, ("kanji",)) == ["一之瀬瞳"]
    assert aggregate.filter_pool(names, ("kana",)) == ["あみちゃん"]
    assert aggregate.filter_pool(names, ("roman",)) == ["Abe Kanna"]
    # --limit 是在过滤之后取的,不会被"用不上的桶"占满
    assert len(aggregate.filter_pool(names, ("kanji",),)) == 1


def test_miss_ladder_grows_and_parks(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    waits = []
    for _ in range(len(aggregate.MISS_LADDER) + 1):
        state.record_miss("查不到的人")
        entry = state.actors["查不到的人"]
        assert entry["fail_streak"] == 0  # 查空不算站点故障
        waits.append(entry["miss_days"])
    assert waits == list(aggregate.MISS_LADDER) + [aggregate.MISS_LADDER[-1]]
    assert state.actors["查不到的人"]["miss_count"] == len(waits)
    # 冷冻档(365 天)之内不再到期,所以不会每轮都被重扫
    assert state.due("查不到的人") is False


def test_miss_count_resets_on_success(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    state.record_miss("某人")
    state.record_miss("某人")
    assert state.actors["某人"]["miss_count"] == 2
    state.record_attempt("某人", ok=True)
    # 成功只清失败次数与本轮冷却;查空次数保留,下次查空继续按阶梯退避
    assert state.actors["某人"]["fail_streak"] == 0
    assert state.actors["某人"]["miss_count"] == 2
