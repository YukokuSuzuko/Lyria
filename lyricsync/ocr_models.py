"""Pinned, offline-only OCR model identities. No downloader is called here."""
from pathlib import Path
from .storage import file_hash

from .local_models import CATALOG, resolve_ocr_models_dir, verified_ocr_component

MODEL_SOURCE_REVISION = "RapidAI/RapidOCR ModelScope v3.10.0"
# Legacy public verifier for the two v6-specific weights. Construction of a
# real provider also enforces the shared classifier via verified_profile().
V6_MODELS = {item.name: item.sha256 for item in CATALOG["ppocr-v6"].files
             if item.name.startswith("PP-OCRv6_")}

_MODEL_IDS = {"ppocrv4": "ppocr-v4", "ppocrv6": "ppocr-v6"}


def verified_profile(model, cache_root=None, *, resources_dir=None, hashes=True):
    """Resolve and verify all local inputs before importing a network-capable engine."""
    try:
        model_id = _MODEL_IDS[model]
    except (KeyError, TypeError) as exc:
        raise ValueError("未知 OCR 识字模型") from exc
    root = resolve_ocr_models_dir(cache_root, resources_dir=resources_dir)
    return root, verified_ocr_component(root, model_id, hashes=hashes)


def verified_v6_models(root=None):
    root = resolve_ocr_models_dir() if root is None else root
    root = Path(root)
    result = {}
    for name, expected in V6_MODELS.items():
        path = root / name
        if not path.is_file():
            raise RuntimeError("缺少增强 OCR 离线模型：" + name + "。请打开「模型下载与加速中心」下载或导入该组件，或选择已安装的兼容模型（PP-OCRv4）；不会自动下载。")
        actual = file_hash(path)
        if actual != expected:
            raise RuntimeError("增强 OCR 模型校验失败：" + name + "。请打开「模型下载与加速中心」重新下载或导入该组件，不会静默切换。")
        result[name] = actual
    return result
