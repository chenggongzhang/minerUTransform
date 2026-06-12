import os
import shutil
import subprocess
from pathlib import Path
import logging

# 配置日志格式
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# MinerU 输出目录中的特征子目录名，用于过滤掉输出目录中的文件副本
_MINERU_OUTPUT_MARKERS = frozenset({
    'vlm', 'office', 'auto', 'txt', 'ocr',  
    'hybrid_auto', 'hybrid_txt', 'hybrid_ocr',
})


def _get_output_subdir(suffix: str, backend: str) -> str:
    """根据文件类型和 backend 确定 MinerU 输出的中间子目录名。

    MinerU v3.1.6 的输出结构为: {output_dir}/{stem}/{subdir}/{stem}.md
    - vlm-* backend → subdir = "vlm"
    - pipeline backend → subdir = parse_method (默认 "auto")
    - hybrid-* backend → subdir = "hybrid_{method}" (默认 "hybrid_auto")
    - doc/docx 等办公文件 → subdir = "office"
    """
    office_extensions = {'.doc', '.docx', '.pptx', '.xlsx'}
    if suffix.lower() in office_extensions:
        return "office"
    if backend.startswith("vlm"):
        return "vlm"
    if backend.startswith("pipeline"):
        return "auto"
    if backend.startswith("hybrid"):
        return "hybrid_auto"
    return "auto"


def _cleanup_mineru_nested_output(stem_dir: Path):
    """清理 MinerU 输出中的嵌套子目录。

    MinerU VLM 后端会在 vlm/ 内创建 _origin/ _layout/ 等子目录，
    并对其中派生的 PDF 递归处理，导致多层嵌套。此函数仅删除
    包含 MinerU 标记子目录（vlm/office/auto 等）的嵌套输出目录，
    保留 images/ 等合法子目录不受影响。
    """
    if not stem_dir.is_dir():
        return
    for marker in _MINERU_OUTPUT_MARKERS:
        marker_dir = stem_dir / marker
        if not marker_dir.is_dir():
            continue
        for entry in list(marker_dir.iterdir()):
            if entry.is_dir():
                # 仅删除内部又包含 MinerU 标记目录的嵌套输出
                if any((entry / m).is_dir() for m in _MINERU_OUTPUT_MARKERS):
                    shutil.rmtree(entry, ignore_errors=True)
                    logging.info(f"[清理] 已删除嵌套目录: {entry.name}")


def _convert_doc_to_docx(doc_path: Path) -> Path:
    """使用 macOS textutil 将 .doc 文件转换为 .docx 格式。

    返回转换后的 .docx 文件路径。如果已存在且比源文件新，则跳过转换。
    """
    docx_path = doc_path.with_suffix('.docx')
    if docx_path.exists() and docx_path.stat().st_mtime >= doc_path.stat().st_mtime:
        logging.info(f"[跳过转换] .docx 已存在: {docx_path.name}")
        return docx_path

    logging.info(f"[转换] {doc_path.name} → {docx_path.name}")
    subprocess.run(
        ["textutil", "-convert", "docx", "-output", str(docx_path), str(doc_path)],
        capture_output=True, text=True, check=True, timeout=120,
    )
    return docx_path


def _convert_with_libreoffice(src_path: Path, target_format: str) -> Path:
    """使用 LibreOffice 将旧版 Office 文件转换为新格式。

    支持 .ppt→.pptx, .xls→.xlsx 等转换。
    需要系统安装 LibreOffice (brew install --cask libreoffice)。
    如果目标文件已存在且比源文件新，则跳过转换。
    """
    ext_map = {'pptx': '.pptx', 'xlsx': '.xlsx'}
    target_path = src_path.with_suffix(ext_map[target_format])

    if target_path.exists() and target_path.stat().st_mtime >= src_path.stat().st_mtime:
        logging.info(f"[跳过转换] {target_format} 已存在: {target_path.name}")
        return target_path

    logging.info(f"[转换] {src_path.name} → {target_path.name}")
    subprocess.run(
        [
            "soffice", "--headless", "--convert-to", target_format,
            "--outdir", str(src_path.parent), str(src_path),
        ],
        capture_output=True, text=True, check=True, timeout=120,
    )
    return target_path


def batch_process_documents(
    root_dir: str,
    backend: str = "vlm-auto-engine",
    api_url: str | None = None,
):
    root_path = Path(root_dir).resolve()

    if not root_path.exists() or not root_path.is_dir():
        logging.error(f"目标目录不存在: {root_path}")
        return

    # 配置环境变量
    run_env = os.environ.copy()
    # 强制所有模型库使用本地缓存，确保完全离线运行
    run_env['HF_HUB_OFFLINE'] = '1'        # huggingface_hub
    run_env['TRANSFORMERS_OFFLINE'] = '1'   # transformers
    run_env['MODELSCOPE_OFFLINE'] = '1'     # modelscope
    run_env['no_proxy'] = 'localhost,127.0.0.1,::1'
    # 移除可能干扰的代理变量
    for key in ['http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY']:
        run_env.pop(key, None)

    # 定义需要处理的文件后缀
    # MinerU v3.1.6 原生支持：pdf, docx, pptx, xlsx（以及图片格式）
    # 旧版格式自动转换：.doc→.docx (textutil), .xls→.xlsx (xls2xlsx), .ppt→.pptx (LibreOffice)
    supported_extensions = {'.pdf', '.doc', '.docx', '.pptx', '.xlsx', '.ppt', '.xls'}

    success_count = 0
    skip_count = 0
    error_count = 0

    logging.info(f"开始扫描目录: {root_path}")

    # 递归遍历所有子目录中的文件
    for file_path in root_path.rglob('*'):
        if file_path.is_file() and file_path.suffix.lower() in supported_extensions:
            # 避开 MinerU 已经生成的临时隐藏文件或系统缓存
            if file_path.name.startswith('~') or file_path.name.startswith('.'):
                continue

            # 跳过 MinerU 输出目录中的文件副本，避免重复处理导致无限嵌套
            if _MINERU_OUTPUT_MARKERS & set(file_path.relative_to(root_path).parts):
                continue

            # 旧版格式转换：MinerU 仅支持新版 Office 格式，需先转换
            actual_file = file_path
            if file_path.suffix.lower() == '.doc':
                try:
                    actual_file = _convert_doc_to_docx(file_path)
                except Exception as e:
                    logging.error(f"[转换失败] {file_path.name}: {e}")
                    error_count += 1
                    continue
            elif file_path.suffix.lower() in {'.ppt', '.xls'}:
                target_fmt = 'pptx' if file_path.suffix.lower() == '.ppt' else 'xlsx'
                try:
                    actual_file = _convert_with_libreoffice(file_path, target_fmt)
                except FileNotFoundError:
                    logging.error(
                        f"[跳过] {file_path.suffix} 转换需要 LibreOffice，"
                        f"请运行: brew install --cask libreoffice — 文件: {file_path.name}"
                    )
                    skip_count += 1
                    continue
                except Exception as e:
                    logging.error(f"[转换失败] {file_path.name}: {e}")
                    error_count += 1
                    continue

            file_stem = actual_file.stem
            parent_dir = actual_file.parent

            # MinerU v3.1.6 输出结构: {output_dir}/{stem}/{subdir}/{stem}.md
            subdir = _get_output_subdir(actual_file.suffix, backend)
            expected_md_path = parent_dir / file_stem / subdir / f"{file_stem}.md"

            # 增量判断：MD 不存在或源文件更新时才处理
            needs_processing = True
            if expected_md_path.exists():
                source_mtime = file_path.stat().st_mtime
                md_mtime = expected_md_path.stat().st_mtime
                if source_mtime <= md_mtime:
                    needs_processing = False

            if not needs_processing:
                logging.info(f"[跳过] 已存在且未更新: {actual_file.name}")
                _cleanup_mineru_nested_output(parent_dir / file_stem)
                skip_count += 1
                continue

            logging.info(f"[处理中] 正在解析: {actual_file}")

            cmd = [
                "mineru",
                "-p", str(actual_file),
                "-o", str(parent_dir),
                "-b", backend,
            ]
            if api_url:
                cmd.extend(["--api-url", api_url])

            try:
                subprocess.run(
                    cmd,
                    env=run_env,
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=2400,  # 40分钟超时，适用于大型文档的处理
                )
                logging.info(f"[成功] {actual_file.name} 解析完成")
                _cleanup_mineru_nested_output(parent_dir / file_stem)
                success_count += 1
            except subprocess.TimeoutExpired:
                logging.error(f"[超时] 解析耗时过长，已跳过: {actual_file.name}")
                error_count += 1
            except subprocess.CalledProcessError as e:
                logging.error(f"[失败] 解析出错: {actual_file.name}\n错误信息: {e.stderr.strip()}")
                error_count += 1

    logging.info("=" * 40)
    logging.info("扫描与处理任务结束！")
    logging.info(f"成功: {success_count} | 跳过: {skip_count} | 失败/超时: {error_count}")

if __name__ == "__main__":
    # 将下面的路径替换为你实际需要批量处理的根目录路径
    TARGET_DIRECTORY = "/Users/zhangchenggong/obsidian/clic/公司公文"
    # 指定 api_url 可复用已运行的 mineru-api server，避免每个文件重复加载模型
    # 先在另一个终端启动: HF_HUB_OFFLINE=1 mineru-api --enable-vlm-preload=true
    API_URL = "http://127.0.0.1:8000"  # 设为 None 则每个文件独立启动临时 server
    batch_process_documents(TARGET_DIRECTORY, api_url=API_URL)