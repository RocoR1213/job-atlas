"""读取归档实验，计算答辩指标并按需导出报告插图。"""
import argparse
from hashlib import sha256
import json
import os
from math import ceil
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("JOB_ATLAS_R7_OUT", ROOT / "报告材料/第7轮"))


def read(name):
    return json.loads((OUT / name).read_text(encoding="utf-8"))


def delays(rows):
    groups = {}
    for row in rows:
        key = " / ".join(filter(None, (row.get("engine"), row["query"], row["cache"])))
        groups.setdefault(key, []).append(row["ms"])
    return {key: {"n": len(v), "median": median(v), "p95": sorted(v)[ceil(.95 * len(v)) - 1]} for key, v in groups.items()}


def stage_stats(runs, history):
    seconds = median(r["seconds"] for r in runs)
    row = runs[0]
    stages = history["stages"][row["group"]]
    return dict(seconds=seconds, trials=[r["seconds"] for r in runs], rows=row["profile_job_rows"],
                rows_per_second=row["profile_job_rows"] / seconds,
                checks=sum(t[2] for t in row["tasks"]), updates=sum(t[3] for t in row["tasks"]),
                emitted=sum(t[4] for t in row["tasks"]), peak_kib=max(t[5] for r in runs for t in r["tasks"]),
                shuffle={k: sum(s[k] for s in stages) for k in
                         ("shuffleWriteRecords", "shuffleReadRecords", "shuffleWriteBytes", "shuffleReadBytes")})


def comparisons(rows, field):
    result = {}
    for other in ("popular", "greedy"):
        gaps = [r["methods"]["exact"][field] - r["methods"][other][field] for r in rows]
        result[other] = dict(wins=sum(v > 0 for v in gaps), ties=gaps.count(0), losses=sum(v < 0 for v in gaps),
                             median_gap=median(gaps), max_gap=max(gaps))
    return result


def summarize():
    cases = read("冻结条件.json")
    checksum = sha256((OUT / "冻结条件.json").read_bytes()).hexdigest()
    audit = read("三方对账.json")
    same = read("同范围方案比较.json")
    held = read("留出企业推荐.json")
    ids = [q["id"] for q in cases]
    for result in (audit, same, held):
        assert [q["id"] for q in result] == ids
    valid = [r for r in same if r["scored"]]
    test = [r for r in held if r["scored"]["train"] and r["scored"]["blind"]]
    size = sum(r["scored"]["blind"] for r in test)
    ablation, scale, digests = {}, {}, set()
    for folder in ("1", "2", "ablation"):
        raw = read(f"YARN/{folder}/timings.json")
        history = read(f"YARN/{folder}/history.json")
        assert raw["cases_sha256"] == checksum and raw["application"] == history["application"]
        if folder == "ablation":
            for method in dict.fromkeys(r["method"] for r in raw["runs"]):
                runs = [r for r in raw["runs"] if r["method"] == method]
                ablation[method] = stage_stats(runs, history)
            full = raw["runs"]
        else:
            scale[folder] = {pct: stage_stats([r for r in raw["runs"] if r["percent"] == pct], history)
                             for pct in (25, 50, 100)}
            full = [r for r in raw["runs"] if r["percent"] == 100]
        digests.update(r["scores_sha256"] for r in full)
    assert len(digests) == 1
    held_methods = {}
    for key in ("exact", "popular", "greedy"):
        total = sum(r["methods"][key]["test_gain"] for r in test)
        held_methods[key] = dict(gain=total, per100=100 * total / size)
    return dict(version=cases[0]["version"], cases_sha256=checksum, scores_sha256=digests.pop(), cases=len(audit),
                plans=sum(r["plans_scored"] for r in audit), lists=sum(r["lists_checked"] for r in audit),
                same=dict(n=len(valid), comparison=comparisons(valid, "gain")),
                held=dict(n=len(test), size=size, methods=held_methods, comparison=comparisons(test, "test_gain")),
                ablation=ablation, scale=scale, http=delays(read("HTTP时延.json")["trials"]),
                sql=delays(read("SQL时延.json")["trials"]), fp=read("YARN/fp/summary.json")["methods"])


def figures(summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    plt.rcParams.update({"font.family": "Microsoft YaHei", "axes.unicode_minus": False, "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#c8d2d7",
                         "axes.labelcolor": "#273b47", "xtick.color": "#405564", "ytick.color": "#405564"})
    blue, teal, gray, orange = "#285280", "#117569", "#97a7b4", "#ac4d21"
    current = "grouped" in summary["ablation"]

    def save(fig, filename, appendix=False):
        # 答辩主图与补充实验分目录保存，历史版继续使用原取材路径。
        folder = ("报告附图" if appendix else "答辩主图") if current else "报告插图"
        dest = OUT / folder
        dest.mkdir(exist_ok=True)
        fig.savefig(dest / (filename + ".png"), dpi=180, bbox_inches="tight", pad_inches=.22, facecolor="white")
        plt.close(fig)

    def bars(ax, values, labels, colors, max_x, fmt):
        items = ax.barh(labels, values, color=colors, height=.55)
        ax.invert_yaxis()
        ax.set_xlim(0, max_x)
        ax.bar_label(items, labels=[fmt(v) for v in values], padding=5, fontsize=10)
        ax.grid(axis="x", alpha=.16)
        ax.set_axisbelow(True)

    m = summary["ablation"]
    methods = list(m)
    names = {"enumerate":"完整枚举", "direct":"首组剪枝", "signed":"双项校正", "grouped":"同缺口合并＋双项校正"}
    labels = [names[k] for k in methods]
    colors = [gray, blue, teal, orange][:len(methods)]
    fig, axs = plt.subplots(1, 2, figsize=(12, 4), layout="constrained")
    fig.suptitle("同批 30 组求职条件，各种计数实现得到相同得分", fontsize=17, weight="bold")
    times = [m[k]["seconds"] for k in methods]
    updates = [m[k]["updates"] for k in methods]
    bars(axs[0], times, labels, colors, max(times)*1.3, lambda x: f"{x:.3f} s")
    bars(axs[1], updates, labels, colors, max(updates)*1.4, lambda x: f"{x:,}")
    axs[0].set_xlabel(f"计数耗时中位数（每种实现 {len(m[methods[0]]['trials'])} 次）")
    axs[1].set_xlabel("分区计数器更新次数")
    save(fig, "01-同结果下的计数代价")

    same = read("同范围方案比较.json")
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.6), sharey=True, layout="constrained")
    fig.suptitle("同一求职条件下，精确方案比热门技能多覆盖多少岗位", fontsize=17, weight="bold")
    for ax, name, section in zip(axs, ["校招", "社招", "实习"], [same[:10],same[10:20],same[20:]]):
        for x, row in enumerate(section):
            v = row["methods"]["popular"]["gap"]
            if row["scored"] == 0:
                ax.scatter(x, 0, marker="x", color=gray, s=36)
            elif v == 0:
                ax.scatter(x, 0, facecolor="white", edgecolor=teal, s=36)
            else:
                ax.bar(x, v, width=.65, color=teal)
                ax.text(x, v+3, str(v), ha="center", fontsize=9)
        ax.set_title(name)
        ax.set_ylim(-6, max(10, max(r["methods"]["popular"]["gap"] for r in same)*1.15))
        ax.set_xticks(range(10), [r["id"] for r in section], rotation=55, fontsize=9)
        ax.grid(axis="y", alpha=.18)
        ax.set_axisbelow(True)
    axs[0].set_ylabel("新增覆盖差（岗位数）")
    axs[2].legend(handles=[Line2D([], [], marker="o", markerfacecolor="white", color=teal, ls="", label="收益相同"),
                           Line2D([], [], marker="x", color=gray, ls="", label="无可计分岗位")], loc="upper right", fontsize=9)
    save(fig, "02-三十组条件的岗位收益差")

    fig, ax = plt.subplots(figsize=(8.7, 4.8), layout="constrained")
    fig.suptitle("相同分区与输入下的 Spark 计数耗时", fontsize=17, weight="bold")
    for n, color, offset in [("1", blue, -.04), ("2", teal, .04)]:
        rows = summary["scale"][n]
        xs = [i+offset for i in range(3)]
        ax.plot(xs, [r["seconds"] for r in rows.values()], marker="D", color=color, label=n+" 个执行器 · 中位数")
        for x, r in zip(xs, rows.values()):
            ax.scatter([x]*3, r["trials"], facecolors="none", edgecolors=color, s=42)
            ax.annotate(f'{r["seconds"]:.3f}', (x, r["seconds"]), xytext=(9, 7), textcoords="offset points", color=color)
    ax.set_xlim(-.22, 2.36)
    ax.set_ylim(0, ax.get_ylim()[1]*1.1)
    ax.set_xticks(range(3), [f"{pct}%（{v['rows']:,}）" for pct,v in summary["scale"]["2"].items()])
    ax.set_xlabel("岗位 ID 哈希抽样比例（条件与岗位的配对数）")
    ax.set_ylabel("秒")
    ax.grid(axis="y", alpha=.2)
    ax.legend(loc="lower left", ncols=2)
    save(fig, "03-执行器数量与计数耗时")

    fig, ax = plt.subplots(figsize=(9.5, 4.4), layout="constrained")
    fig.suptitle("本机回放四类业务接口的第 95 百分位响应时间", fontsize=17, weight="bold")
    names = list(read("HTTP时延.json")["requests"])
    for shift, mode, label, color in [(-.18,"cold","重建查询连接",blue),(.18,"warm","复用查询连接",teal)]:
        vals = [summary["http"][name+" / "+mode]["p95"] for name in names]
        b = ax.bar([j+shift for j in range(4)], vals, width=.34, label=label, color=color)
        ax.bar_label(b, fmt="%.0f", padding=3)
    ax.set_ylim(0, ax.get_ylim()[1]*1.15)
    ax.set_xticks(range(4),names)
    ax.set_ylabel("毫秒")
    ax.grid(axis="y", alpha=.17)
    ax.set_axisbelow(True)
    ax.legend()
    save(fig, "04-四类接口的响应时间", appendix=True)

    fig, axs = plt.subplots(1, 2, figsize=(11, 3.8), layout="constrained")
    fig.suptitle(f"从留出企业的 {read('YARN/fp/summary.json')['tested']} 个岗位中各遮去一项必需技能", fontsize=16, weight="bold")
    for ax, key, name in zip(axs, ["hit_at_3", "coverage"], ["前三项命中率", "能给出建议的比例"]):
        vals = [summary["fp"][k][key]*100 for k in ("fp", "popular")]
        bars(ax, vals, ["FP-Growth 规则","同方向热门"], [blue,teal], 122, lambda x: f"{x:.2f}%")
        ax.set_xticks([0,25,50,75,100])
        ax.set_xlabel(name+"（%）")
    save(fig, "05-共现规则的留出企业评价", appendix=True)
    if not current:
        return

    # 用同一纵轴说明三种方案在留出企业上的实际收益。
    held = summary["held"]
    fig, ax = plt.subplots(figsize=(8.5,3.6), layout="constrained")
    fig.suptitle("在训练企业选技能，在留出企业计算新增岗位", fontsize=16, weight="bold")
    vals = [held["methods"][k]["per100"] for k in ("exact","greedy","popular")]
    bars(ax,vals,["精确推荐","逐项贪心","同范围热门"],[blue,teal,gray],max(vals)*1.25,lambda x:f"{x:.2f}")
    ax.set_xlabel(f"每百条可计分岗位新增覆盖数（{held['n']} 组条件，{held['size']:,} 条条件与岗位配对）")
    save(fig,"06-推荐方案在留出企业的收益", appendix=True)

    # 三类全国条件沿用早期实验预先选定的画像，使用同一岗位数坐标轴。
    picked = {r["id"]: r for r in same}
    rows = [picked[k] for k in ("Q01", "Q11", "Q21")]
    fig, ax = plt.subplots(figsize=(9, 4.2), layout="constrained")
    highest = max(row["methods"]["exact"]["gain"] for row in rows)
    for shift, method, label, color in [(-.17,"exact","技能补足推荐",teal),(.17,"popular","同范围热门技能",gray)]:
        vals = [r["methods"][method]["gain"] for r in rows]
        items = ax.barh([i+shift for i in range(3)], vals, height=.28, color=color, label=label)
        ax.bar_label(items, labels=[f"{v:,}" for v in vals], padding=6)
    ax.set_yticks(range(3), ["全国校招 · Q01", "全国社招 · Q11", "全国实习 · Q21"])
    ax.invert_yaxis()
    ax.set_xlim(0, highest*1.15)
    ax.set_xlabel("最多补两项技能后，新增满足已解析要求的岗位数")
    ax.set_title("同样补两项技能，三类全国画像能新增多少岗位", fontsize=16, weight="bold", pad=14)
    ax.grid(axis="x", alpha=.17)
    ax.set_axisbelow(True)
    ax.legend(loc="lower right")
    save(fig,"00-三类全国画像的新增岗位")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--figures", action="store_true", help="用本机中文字体导出报告插图")
    args = parser.parse_args()
    summary = summarize()
    (OUT / "量化指标.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    if args.figures:
        figures(summary)
    base, final = (summary["ablation"][name] for name in ("enumerate", list(summary["ablation"])[-1]))
    print(f'{summary["cases"]} 组 / {summary["plans"]:,} 个方案得分 / {summary["lists"]} 份名单')
    print(f'枚举 {base["seconds"]:.3f} 秒，最终实现 {final["seconds"]:.3f} 秒，耗时比 {base["seconds"]/final["seconds"]:.2f} 倍')
