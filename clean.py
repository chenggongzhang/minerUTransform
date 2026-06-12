#!/usr/bin/env python3
"""清理 MinerU 转换输出目录。

遍历指定目录（含子目录），删除所有 MinerU 生成的输出文件夹，
保留原始文件（PDF/DOC/DOCX 等）不受影响。

用法:
    python clean.py <目录路径>           # 预览模式，仅列出将删除的内容
    python clean.py <目录路径> --execute  # 实际执行删除
"""

import shutil
import logging
import argparse
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

_MINERU_OUTPUT_MARKERS = frozenset({
    'vlm', 'office', 'auto', 'txt', 'ocr', 'layout',
    'hybrid_auto', 'hybrid_txt', 'hybrid_ocr',
})


def _is_mineru_output_dir(dir_path: Path) -> bool:
    """判断一个目录是否为 MinerU 输出目录。

    条件：包含 MinerU 标记子目录（vlm/office 等），
    且标记子目录内有 .md 或 *_content_list.json 等特征文件。
    """
    for marker in _MINERU_OUTPUT_MARKERS:
        marker_dir = dir_path / marker
        if not marker_dir.is_dir():
            continue
        for f in marker_dir.iterdir():
            if f.is_file() and (
                f.suffix == '.md'
                or f.name.endswith('_content_list.json')
                or f.name.endswith('_content_list_v2.json')
            ):
                return True
    return False


def clean_mineru_output(root_dir: str, dry_run: bool = True):
    root_path = Path(root_dir).resolve()

    if not root_path.exists() or not root_path.is_dir():
        logging.error(f"目录不存在: {root_path}")
        return

    logging.info(f"扫描目录: {root_path}")
    if dry_run:
        logging.info("【预览模式】不会实际删除，加 --execute 参数执行删除\n")

    # 收集所有 MinerU 输出目录
    candidates = []
    for d in root_path.rglob('*'):
        if d.is_dir() and _is_mineru_output_dir(d):
            candidates.append(d)

    if not candidates:
        logging.info("未发现 MinerU 输出目录")
        return

    # 去重：如果目录 A 是目录 B 的子目录，只保留 B（删除父目录时子目录一并消失）
    candidates.sort(key=lambda p: len(p.parts))
    final = []
    for d in candidates:
        if not any(d.is_relative_to(parent) for parent in final):
            final.append(d)

    # 计算总大小
    total_size = sum(
        f.stat().st_size for d in final for f in d.rglob('*') if f.is_file()
    )
    logging.info(f"发现 {len(final)} 个 MinerU 输出目录，共 {total_size / 1024 / 1024:.1f} MB\n")

    for d in sorted(final):
        rel = d.relative_to(root_path)
        size = sum(f.stat().st_size for f in d.rglob('*') if f.is_file())
        tag = "[预览]" if dry_run else "[已删除]"
        logging.info(f"{tag} {rel}  ({size / 1024:.0f} KB)")

    logging.info("")
    if dry_run:
        logging.info(f"预览完成，共 {len(final)} 个目录。加 --execute 参数执行实际删除。")
    else:
        for d in final:
            shutil.rmtree(d, ignore_errors=True)
        logging.info(f"清理完成！删除 {len(final)} 个目录，释放 {total_size / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理 MinerU 转换输出目录")
    parser.add_argument("directory", help="要清理的根目录路径")
    parser.add_argument("--execute", action="store_true",
                        help="实际执行删除（默认为预览模式）")
    args = parser.parse_args()

    clean_mineru_output(args.directory, dry_run=not args.execute)
