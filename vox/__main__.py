import argparse
import sys
from pathlib import Path
from .pipeline import build_project, build_video


def main():
    ap = argparse.ArgumentParser(prog="vox",
                                 description="Vox-style low-cost video pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="generate materials + script for a topic")
    p_new.add_argument("topic")
    p_new.add_argument("--aspect", default="16:9", choices=["16:9", "9:16"])
    p_new.add_argument("--style", default="vox",
                       help="style name under styles/ (e.g. vox, cinematic)")
    p_new.add_argument("--yes", action="store_true")

    p_build = sub.add_parser("build", help="render a confirmed script.yaml to video")
    p_build.add_argument("script", type=Path)
    p_build.add_argument("--style", default=None,
                         help="override style (defaults to script's style field or vox)")
    p_build.add_argument("--bgm", type=Path, default=None,
                         help="path to background music mp3 (overrides VOX_BGM_PATH)")
    p_build.add_argument("--synth-bgm", action="store_true",
                         help="generate a procedural ambient bed with ffmpeg")
    p_build.add_argument("--no-subs", action="store_true",
                         help="skip subtitle burn-in")

    p_styles = sub.add_parser("styles", help="list available styles")

    p_distill = sub.add_parser(
        "distill",
        help="distill a reference video URL into a style.md + storyboard prompts")
    p_distill.add_argument("url", help="YouTube/Bilibili/Vimeo/direct video URL")
    p_distill.add_argument("--name", default=None,
                           help="style name (slug) written to styles/<name>.md")
    p_distill.add_argument("--topic", default=None,
                           help="topic for the example storyboard scenes")
    p_distill.add_argument("--aspect", default="16:9", choices=["16:9", "9:16"])
    p_distill.add_argument("--keep-video", action="store_true",
                           help="keep the downloaded source video")
    p_distill.add_argument("--cookies", default=None,
                           help="browser name for yt-dlp --cookies-from-browser "
                                "(chrome/safari/firefox/edge/...)")

    args = ap.parse_args()

    if args.cmd == "new":
        path = build_project(args.topic, aspect=args.aspect, yes=args.yes,
                             style_name=args.style)
        print(f"\n脚本路径: {path}")
    elif args.cmd == "build":
        if not args.script.exists():
            print(f"script not found: {args.script}", file=sys.stderr)
            sys.exit(1)
        out = build_video(args.script, bgm_path=str(args.bgm) if args.bgm else None,
                          burn_subs=not args.no_subs, synth_bgm=args.synth_bgm,
                          style_name=args.style)
        print(f"\n视频已生成: {out}")
    elif args.cmd == "styles":
        from .style import list_styles
        for name, desc in list_styles():
            print(f"  {name:14s}  {desc}")
    elif args.cmd == "distill":
        from .distill import distill
        distill(args.url, name=args.name, topic=args.topic,
                aspect=args.aspect, keep_video=args.keep_video,
                cookies_from_browser=args.cookies)


if __name__ == "__main__":
    main()
