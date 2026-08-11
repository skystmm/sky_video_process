from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from . import config


def _setup_font():
    for path in (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ):
        if Path(path).exists():
            font_manager.fontManager.addfont(path)
            prop = font_manager.FontProperties(fname=path)
            plt.rcParams["font.family"] = prop.get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False


_setup_font()


def render_chart(chart_type: str, data: list[dict], title: str,
                 out_path: Path, w: int = 1920, h: int = 1080, style=None):
    from .style import load_style
    style = style or load_style()
    cc = style.chart_colors
    bg = cc["bg"]
    ink = cc["ink"]
    accent = cc["accent"]
    palette = cc["series"]
    muted = "#888888"
    label_size = style.charts.get("label_size", 14)
    title_size = int(w / 100 * style.type_scale.get("chart_title", 0.034) * 100 / 3)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    dpi = 100
    fig, ax = plt.subplots(figsize=(w / dpi, h / dpi), dpi=dpi, facecolor=bg)
    ax.set_facecolor(bg)
    labels = [d.get("label", "") for d in data]
    values = [float(d.get("value", 0)) for d in data]

    if chart_type == "bar":
        bars = ax.bar(labels, values, color=palette[:len(values)],
                      edgecolor=ink, linewidth=1.5)
        for bar, v in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(),
                    _fmt(v), ha="center", va="bottom",
                    fontsize=label_size + 4, color=ink, fontweight="bold")
        ax.set_ylim(0, max(values) * 1.18)
    elif chart_type == "line":
        ax.plot(labels, values, color=accent, linewidth=5, marker="o",
                markersize=14, markerfacecolor=ink, markeredgecolor=bg,
                markeredgewidth=3)
        for x, v in zip(labels, values):
            ax.annotate(_fmt(v), (x, v), textcoords="offset points",
                        xytext=(0, 18), ha="center", fontsize=label_size + 2,
                        color=ink, fontweight="bold")
    elif chart_type == "pie":
        ax.pie(values, labels=labels, colors=palette[:len(values)],
               autopct="%1.0f%%", startangle=90,
               textprops={"fontsize": label_size + 4, "color": ink},
               wedgeprops={"edgecolor": bg, "linewidth": 3})
        ax.axis("equal")
    else:
        raise ValueError(f"unknown chart_type: {chart_type}")

    ax.set_title(title, fontsize=title_size, color=ink, fontweight="bold",
                 pad=24, loc="left")
    if chart_type != "pie":
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(muted)
        ax.tick_params(colors=ink, labelsize=label_size)
        if style.charts.get("grid", True):
            ax.grid(axis="y", color=muted, alpha=0.2, linewidth=1)
            ax.set_axisbelow(True)
        else:
            ax.grid(False)
    fig.tight_layout()
    fig.savefig(out_path, facecolor=bg)
    plt.close(fig)
    return out_path


def _fmt(v: float) -> str:
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.1f}"
