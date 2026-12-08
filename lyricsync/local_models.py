"""Explicit, pinned model acquisition. Importing this module performs no I/O.

Only the named official safetensors/ONNX models with fixed hashes are accepted. Cache state is
independent of projects and of the GUI Python environment.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat as stat_mode
import struct
import sys
import tempfile
import zipfile
import zlib
from functools import lru_cache
import lzma
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
import time
import socket
import threading
from collections import deque

class ModelError(RuntimeError):
    pass

@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str

@dataclass(frozen=True)
class ModelSpec:
    id: str
    repo: str
    revision: str
    license: str
    files: tuple[ModelFile, ...]
    homepage: str = ""
    license_page: str = ""

    @property
    def size(self):
        return sum(item.size for item in self.files)

    @property
    def source_url(self):
        return self.homepage or f"https://huggingface.co/{self.repo}/tree/{self.revision}"

    @property
    def license_url(self):
        return self.license_page or f"https://huggingface.co/{self.repo}/blob/{self.revision}/README.md"

QWEN = ModelSpec(
    "qwen3-fa-hf", "Qwen/Qwen3-ForcedAligner-0.6B-hf",
    "c07281df297b9905d24a508279258cccf987a064", "Apache-2.0", (
        ModelFile("README.md", 9419, "30de8315ece609b239c719539336b99188a2a92aef89a1fdcd60b11e40abd063"),
        ModelFile("chat_template.jinja", 551, "59b5ae119bda7c00089bba5f49af775791ea67c7aeb7d2b828cddda9463121bf"),
        ModelFile("config.json", 248029, "82ac390b36a8f80c5a0c4e202367debd149e5d8c30abe4cf5eed439101b1c5ce"),
        ModelFile("model.safetensors", 1835545960, "00568245ceca5af1991d28562a75fe1ddc9bfeb041c27fda66947ea05c47fb86"),
        ModelFile("processor_config.json", 487, "bc0b230081b44e629dd5b9045b78495615c1831b4b9f4cffe97bd37e82a6156a"),
        ModelFile("tokenizer.json", 11429842, "cadfb9cbd9ff8f4e309075ec6a71b063295ff796afb4b5dbc0fd2873fbb301f2"),
        ModelFile("tokenizer_config.json", 998, "945e980986de2ca7768f3326bfdbb4fbea3406f972b8ae0be233089f2b253c11"),
    ))
UVR = ModelSpec("uvr-mdx-inst-hq3", "TRvlvr/model_repo", "asset-112310332-sha317554b0",
    "MIT (UVR official model-use statement)", (
    ModelFile("UVR-MDX-NET-Inst_HQ_3.onnx", 66759214, "317554b07fe1ea5279a77f2b1520a41ea4b93432560c4ffd08792c30fddf9adc"),),
    "https://github.com/TRvlvr/model_repo/releases/tag/all_public_uvr_models",
    "https://github.com/Anjok07/ultimatevocalremovergui/blob/a5f88453bfb2b38b05a965bcf67727243e0cbf19/README.md#license")
# Official UVR release asset 101350754, fetched and SHA-256 checked 2026-11-13.
# DSP metadata: upstream a5f88453, tail-10240000 MD5 291c2049608edb52648b96e27eb80e95.
UVR_HQ1 = ModelSpec("uvr-mdx-inst-hq1", "TRvlvr/model_repo", "asset-101350754-sha38a045c4",
    UVR.license, (
    ModelFile("UVR-MDX-NET-Inst_HQ_1.onnx", 66759214, "38a045c4ded87e3bf97b609ec5be7910e8a7cecec455f507227ab12b5e29f7f9"),),
    UVR.homepage, UVR.license_page)
SEPARATION_MODELS = {model.id: model for model in (UVR, UVR_HQ1)}
SEPARATION_PROFILES = {
    UVR.id: {"compensation": 1.022, "adapter": "lyria-mdx-hq3-ola-v1"},
    UVR_HQ1.id: {"compensation": 1.035, "adapter": "lyria-mdx-hq1-ola-v1"},
}


def separation_spec(model_id=UVR.id):
    try:
        return SEPARATION_MODELS[model_id]
    except (KeyError, TypeError) as exc:
        raise ModelError('请选择受支持的人声分离模型；不会自动切换或下载备用模型。') from exc


ASR = ModelSpec("qwen3-asr-hf", "Qwen/Qwen3-ASR-0.6B-hf",
    "7f1569a48a89f3e3f4dc3a5c9d28bddd903bc76c", "Apache-2.0", (
    ModelFile('README.md', 16538, '742006d0f99ce6475b1c5e7b66e4a2f166cce836dd7ce3d7f20707252859195a'),
    ModelFile('chat_template.jinja', 1434, 'f50e6b694fbf4a683206e37869990d68333fe95d285730f084c838a34b0d98c2'),
    ModelFile('config.json', 2398, '9eecf6f1b383e343889c2e6010e632590fa57d4bc678e151c7d6a160a0dfb04a'),
    ModelFile('generation_config.json', 165, '9939fc9388b79bd70757f938b87381e817173d6a6158f5af6506c0b73e775c3c'),
    ModelFile('model.safetensors', 1564928088, 'd3f212dd20abecd315d830bc54ae3865e56ebfc3276484e57b771288ba27fd35'),
    ModelFile('processor_config.json', 487, 'bc0b230081b44e629dd5b9045b78495615c1831b4b9f4cffe97bd37e82a6156a'),
    ModelFile('tokenizer.json', 11429653, 'fe1fad59be22a41ee293363fcf95fdedbc7c93f3b49270b1d2e18bd1399a7a05'),
    ModelFile('tokenizer_config.json', 998, '945e980986de2ca7768f3326bfdbb4fbea3406f972b8ae0be233089f2b253c11'),
))
NEXTFIRE = ModelSpec("nextfire-ja-latn", 'NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn',
    '2ab2b5f46539ee284703c281f286b01d2410ee12', "CC-BY-NC-SA-4.0", (
    ModelFile('README.md', 597, '3a23befdfce500c6da47026854b547698166f11d8567670344959d0fb4c1208d'),
    ModelFile('added_tokens.json', 30, 'ad6e3518e1ac75c1f277c3af874f8d73e62efe8bfb9ed78ff1745e6cffdd8318'),
    ModelFile('config.json', 2034, '665dbd5be3a170d0b53f86e702a4f65f755471a2d81c1e0cf35ba566a72bf382'),
    ModelFile('model.safetensors', 1261938632, '4d1d6fbb543534ab32bcceac5f5a42052c7fde3d16a83cbbce858473d5735042'),
    ModelFile('processor_config.json', 299, '8bc3c8d6d97ea61524d5c15d8554b4baf072d2264c0bda1839bc7a822c200d66'),
    ModelFile('tokenizer_config.json', 1364, 'b96525cd12d87182b9edd1613b47bc691f64184ad9d37c8a2f8b44a5fb3b8043'),
    ModelFile('vocab.json', 331, '26dc928520b2bde28e1c9e7fd425aae6b4eb40cd992bcb0bcc16ca6fada46491'),
) )
ALIGNMENT_MODELS = {model.id: model for model in (QWEN, NEXTFIRE)}
# The ONNX digests match RapidAI's pinned registry. The Tesseract inventory
# below is a build-time snapshot of the reviewed portable tree (without HTML/JAR).
# NEVER derive these trust anchors from the downloaded bundle or a sidecar.
_OCR_REPO = "RapidAI/RapidOCR"
_OCR_HOME = "https://www.modelscope.cn/models/RapidAI/RapidOCR"
_OCR_LICENSE = "https://github.com/RapidAI/RapidOCR/blob/v3.10.0/LICENSE"
_OCR_CLS = ModelFile("ch_ppocr_mobile_v2.0_cls_infer.onnx", 585532,
                     "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c")
PPOCR_V4 = ModelSpec("ppocr-v4", _OCR_REPO, "v3.4.0", "Apache-2.0", (
    ModelFile("ch_PP-OCRv4_det_infer.onnx", 4745517, "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
    ModelFile("ch_PP-OCRv4_rec_infer.onnx", 10857958, "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
    ModelFile("japan_PP-OCRv4_rec_infer.onnx", 9753335, "e1075a67dba758ecfc7ebc78a10ae61c95ac8fb66a9c86fab5541e33f085cb7a"),
    _OCR_CLS,
), _OCR_HOME, _OCR_LICENSE)
PPOCR_V6 = ModelSpec("ppocr-v6", _OCR_REPO, "v3.10.0", "Apache-2.0", (
    ModelFile("PP-OCRv6_det_small.onnx", 9929594, "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"),
    ModelFile("PP-OCRv6_rec_medium.onnx", 76629984, "eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b"),
    _OCR_CLS,
), _OCR_HOME, _OCR_LICENSE)
TESSERACT = ModelSpec("tesseract-ocr-win64", "tesseract-ocr/tesseract", "lyria-win64-c66f0f12",
                      "Apache-2.0 (Tesseract); bundled DLLs retain their own licenses", (
    ModelFile("doc/AUTHORS", 787, "720862b7253993b348fe15f37ed6e0d4feb0fc8df8324284d75975d54dd29923"),
    ModelFile("doc/LICENSE", 11358, "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
    ModelFile("doc/README.md", 8152, "35ca53a67a2895ebdc2cf6777fc5808c1b0c5df650b896b79c82b2c4a004bd76"),
    ModelFile("libLerc.dll", 804265, "6887fb5aeabf382a835a4cb693025e8d48d9c90e82ca4eae5d2d8ffb70c6ca9a"),
    ModelFile("libarchive-13.dll", 972210, "ddabddfdc98e1e1342ce4a7069fb4004de6c870d7bc9f4e95ef243dd18468e97"),
    ModelFile("libb2-1.dll", 34653, "77bab532b5421d6cdddb96c3ae9a4bde144eb481ccaf243336c9f8c690a50987"),
    ModelFile("libbrotlicommon.dll", 143429, "ca7bc06ead80259971badf2cd0bfc688db9154dad65f139f49a38b4be9976f97"),
    ModelFile("libbrotlidec.dll", 62461, "a142dc6cfa77cb907028aa9426f486f3d8de37855e8db2ae2894147908121881"),
    ModelFile("libbz2-1.dll", 100964, "b79cd3a7102e359ef6324e98966a67939e58ec2b651ae2847cae84a4dfa453f7"),
    ModelFile("libcairo-2.dll", 1247164, "c474166543aed18b389b20122ca2741189504994dafd86cd5ed121e95bd82ce4"),
    ModelFile("libcurl-4.dll", 1226963, "3d302f9690e810fdfd950254e2f0663d0ff768737f350c602a4ed3a06e9b6b2b"),
    ModelFile("libdatrie-1.dll", 35033, "2f784872e6404e57847201fe1e7e591bd5b5be4a319ef38ebcb36014ac7f385d"),
    ModelFile("libdeflate.dll", 99228, "3f3fc3a73bc3623dc93b37bb321c484d3731d93006fd01c0495d15711826eb44"),
    ModelFile("libexpat-1.dll", 237603, "92ae866c6c58dd2d8366aa0e6230ba8d434d5306e8d8c3a08b7e61750fc16153"),
    ModelFile("libffi-8.dll", 40945, "390e4bf8abd037abd0e1dd1f311606715e43f8efe812e5c5b8775acf2cb2f21e"),
    ModelFile("libfontconfig-1.dll", 502866, "661c44249b9b06820554940a984b783b1daae9740a4a2eb265fe77205962486f"),
    ModelFile("libfreetype-6.dll", 790651, "bbb3e6390ee229c867ef31f10e42a49a61a92e434a11d40c6139a2608ebc6194"),
    ModelFile("libfribidi-0.dll", 156403, "84930fd86a3b46b62794a3bbaff21fbbaeaade5ff7cdc70be7f717ad29af87ed"),
    ModelFile("libgcc_s_seh-1.dll", 954773, "172cfdc9d83703ec0a0ca2cee08f6cf2a166b801717ee51a56b3a63b36bc2f83"),
    ModelFile("libgif-7.dll", 45777, "5b3d837ccaab84683dd93fbaddf2d98e1a9f90e0ddb8ea73dc70157adb4d26f1"),
    ModelFile("libgio-2.0-0.dll", 1915159, "3dc3d4d477633cc9265b0796f9037a9fa387f4a1e8b7258890987a8c2c21eb0a"),
    ModelFile("libglib-2.0-0.dll", 1566649, "43f2015fccfb10e22ecece61855d9ea21835f833b6533bc53ab77b54f4d66c34"),
    ModelFile("libgmodule-2.0-0.dll", 26748, "69cf44cda7756a6ec4a926e0cf9fe81721f05d65abfab88ff83004fa508bb0e7"),
    ModelFile("libgobject-2.0-0.dll", 359475, "acf20d5ddd3d2e4b4355576f5cf662c18f42746c50f43eaccc0596592616602a"),
    ModelFile("libgraphite2.dll", 167155, "063a9ad34a5ec87d038b4646660957395224ecf2cf707917256b7d251a7c5f57"),
    ModelFile("libharfbuzz-0.dll", 1541957, "54fb644a1143b3b81d494684f299aca9ff4b72134f12a7b1cfb2bd0f8fa9cef7"),
    ModelFile("libiconv-2.dll", 1143148, "7a282a854e01be726c6cccfe46f548c716aa45b3014818468253aaa4efbcd067"),
    ModelFile("libicudt78.dll", 33120806, "47d19b605a28461d44e0d8c062c465e92c9edfb0244f023a8066f7337d317d0e"),
    ModelFile("libicuin78.dll", 3186867, "af3341827897a41ab16667ee0699acdb2b0338c3bf4ecc7f510a324f18755422"),
    ModelFile("libicuuc78.dll", 1999466, "3186171e946552e2a5e371cd0bc68bf37bd6e229a85dbb0d3c40231cf0858b49"),
    ModelFile("libidn2-0.dll", 247081, "9880b52651a0247640a2531d777380f7c35fac7efa7e3979b265ddcb78db8642"),
    ModelFile("libintl-8.dll", 298731, "0537c3dd2378218508ebe3cc416d72a99ee2d24ae1c5525e23458f32544ef861"),
    ModelFile("libjbig-0.dll", 62083, "275a827ba6839d47cfdbe059db1b1b403a92ff26e2b76a29362915487868bef2"),
    ModelFile("libjpeg-8.dll", 967968, "b564d34adaca83e73af0e2231719dd0198ea6cd074c64b2ba85bfd7182f27db7"),
    ModelFile("libleptonica-6.dll", 2850600, "1869b44e3d46fd830620b042477e5d60a950779582f38f60291547efb27792f1"),
    ModelFile("liblz4.dll", 158649, "35f917274bca8f19677ba66f1b3cc3c83568c3249fc43215fc16e76439c8e856"),
    ModelFile("liblzma-5.dll", 190709, "ccb6a179acf35e704b2ffd7f232677982c4856bd1dda1341713a27518cf97ce1"),
    ModelFile("libopenjp2-7.dll", 519082, "123587086cb1a25d2a338fb9b7c1d6bda10bf9062625b4f08c6a92b3d9cafe47"),
    ModelFile("libpango-1.0-0.dll", 437317, "a7722692aa345f88cd0cb0296ad144e14b89a25c9926b5c3bac815331bba2127"),
    ModelFile("libpangocairo-1.0-0.dll", 84876, "f0efa65511bc8f35186e9adf4628fb9ed505b31435a93afe218ae6c348197954"),
    ModelFile("libpangoft2-1.0-0.dll", 112015, "adeeffc8438397998f449f8da1bd3832f4c031215415d7ed21109582dc6908a6"),
    ModelFile("libpangowin32-1.0-0.dll", 112948, "08a8ac72c621158d47eb713139e0ad9021c43bef1af01f1365a41fb7f33272c8"),
    ModelFile("libpcre2-8-0.dll", 717955, "a499fb8a7eff453d6e4f0842576bc5171d40a1505d8f7f13fff6cee51b738a62"),
    ModelFile("libpixman-1-0.dll", 740378, "55ce45825eb8e825c635416171be4736147a6b0b690469f545d8c4ae8e85b4a3"),
    ModelFile("libpng16-16.dll", 264269, "3737838ee8d6b893df7bdabf7439775371a57dce7e17ee6b35586023c64bd9ab"),
    ModelFile("libpsl-5.dll", 105304, "b31fc70eda598a39b65fe2736d815518db0652d641346f75eac40c2a0499b058"),
    ModelFile("libsharpyuv-0.dll", 53757, "ab0c9f61dc69b6bcdff1011e215f8d5fd6e5096aba9be3386ab87f217fbbeffe"),
    ModelFile("libssh2-1.dll", 271318, "ee7fe3e749859334c99e9261689481dd879811122598d22585421f95d29fc7ae"),
    ModelFile("libstdc++-6.dll", 26390974, "5fe5d4d8f6636eb6f2dc55be99dc5dc8a6c40db1abdf592e84480d1e6985abd0"),
    ModelFile("libtesseract-5.dll", 3501048, "54d54528b453ce3a5ba79487687f8df43e7b194b9ea97beba74200453fe1fb46"),
    ModelFile("libthai-0.dll", 72294, "5d741974fdec19e0f6cddbcdb539428af0c7392740a056634714c2884157fdb9"),
    ModelFile("libtiff-6.dll", 625178, "47fe69165bf8e211aaa84224f51f145dc894e330fe7ca167f7c99419e0c8c894"),
    ModelFile("libunistring-5.dll", 2251328, "b91e2850d3668d4931056a8f4d35783b8ec3eea3735485108a936a072cd16071"),
    ModelFile("libwebp-7.dll", 749724, "c6c21a10f8cfe13270832e64640b82709e1d87b956b5f15af435a6c25acd6bbf"),
    ModelFile("libwebpmux-3.dll", 82858, "2c8a2e9d7901ec65330f31f9989c2a07ef0506e903b485fcd8b241a6bab9b88f"),
    ModelFile("libwinpthread-1.dll", 65955, "6a661d5846d80a91394dbb9b2dab87ba3cc705eac80ad45fe73677bff70cd6d2"),
    ModelFile("libzstd.dll", 1218273, "b95c223a9548a9ecf51377c962e0bc8f0c51eb0c6f67a296dbc885996f0dd40d"),
    ModelFile("tessdata/LICENSE", 11358, "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
    ModelFile("tessdata/chi_sim.traineddata", 2469156, "a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730"),
    ModelFile("tessdata/configs/alto", 23, "23a038ff290c7471a1a8aa4b5d23e310b0bf49f718480dad6b619a7d06eca330"),
    ModelFile("tessdata/configs/ambigs.train", 146, "717e534fd4330ed3f9bdb006f0465aa2633cca866786a8f8d469dbd4b01c10c2"),
    ModelFile("tessdata/configs/api_config", 26, "2929bc0f1d2ba77f28cfc230f7b835b2b54038c0f9d2e8e4c5ada43803c999fd"),
    ModelFile("tessdata/configs/bigram", 129, "65e6583abc617a34d4091285181f2493d312c296a85629ac3c092d3b93b6e554"),
    ModelFile("tessdata/configs/box.train", 311, "a421355e3488bf3fdfc14a1bdcca08c6f6414ec92c53f0eea22317c868c1a623"),
    ModelFile("tessdata/configs/box.train.stderr", 311, "3e62cd37d2383abf0c6dfa5ba39fd1187fcff6856c4f4f27ea1554cb4c1874d2"),
    ModelFile("tessdata/configs/digits", 37, "e757d95bb1e51444860ea10d7f2c8bb8a0c9c4ccc58a0e8c67e8dc2933a56e2e"),
    ModelFile("tessdata/configs/get.images", 24, "28c774c157a2f48d835a1d58f5a35dd70106c136e176572ee43bbf46f3d65c92"),
    ModelFile("tessdata/configs/hocr", 40, "d6a7ec7c5143317a59fce2393054f6b7a8261824b934e7426fdd24febc929ad6"),
    ModelFile("tessdata/configs/inter", 59, "46303bf83668e446f4966d1ebf7418ad9f0c5e08836bc59d98cae3bbfc3aee9d"),
    ModelFile("tessdata/configs/kannada", 101, "7d34fec99283142a3a22d157dc5cc8824b93ee923e576e6bfd1b026039c2e8f0"),
    ModelFile("tessdata/configs/linebox", 70, "eb0279527b009a53432a9e1dde85bf42814901393546bc365bb61837f83355c9"),
    ModelFile("tessdata/configs/logfile", 25, "5eed5e41e5fbbf0862836c0e4cda7821f8e08441645858ec6821ab41d926e195"),
    ModelFile("tessdata/configs/lstm.train", 282, "3d1f8e5ab4e41467fdd938dc4d266eea081b477f8d74ab6b198dd1d854b5301c"),
    ModelFile("tessdata/configs/lstmbox", 26, "61255d1b7c9df76b673ff43d2d91cda7f4c3c2e7d7f0643a71b212739833017e"),
    ModelFile("tessdata/configs/lstmdebug", 98, "62d40d7a7d80315e10cdca2561d2ddf2981f53dfdbd567513b04d36f3add7f4e"),
    ModelFile("tessdata/configs/makebox", 26, "a8fe20a2bc9ff1e9e8ed06d56845336c978627b8e965600abd63f1f412c18ffe"),
    ModelFile("tessdata/configs/page", 67, "6e4b43f27a77124e66c87fce8de518ff81e918d3cc36fe71a3d01179c1856a07"),
    ModelFile("tessdata/configs/pdf", 22, "54d56e81dfefe289b0d2e4c7bc9bbe662711f5b8255c128b73bcd66efb6bba1a"),
    ModelFile("tessdata/configs/quiet", 21, "8a93fad8251f61b5f17b8628203a0e068c71e0907cd63012ab22afb7b560fce3"),
    ModelFile("tessdata/configs/rebox", 65, "73ca35d7d71084fb88e2eb9a5c53ad91682754b3aecb918dece7591ec22a0b26"),
    ModelFile("tessdata/configs/strokewidth", 377, "ffb140aadd3e26d0d9b3b355d592b50cff8b2c3ce0394b4a6de4fabc1c0942c9"),
    ModelFile("tessdata/configs/tsv", 22, "59d079bb75d8b3d7c839a3564580cb559e362c93a9d70f234e421c0c3e767e04"),
    ModelFile("tessdata/configs/txt", 166, "9bcbdbe285fd3a024be563cb237751ceb3435d86610e231f08894023321af5d7"),
    ModelFile("tessdata/configs/unlv", 45, "1b02e7801de71f0757a26ba6d749e9182a0d9971929966bebb67f99db8733f40"),
    ModelFile("tessdata/configs/wordstrbox", 29, "9d1787cdce085ad36dc9d6ba6b2702ac262beaf06a0bb4a0b84355f6458261e5"),
    ModelFile("tessdata/eng.traineddata", 4113088, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    ModelFile("tessdata/jpn.traineddata", 2471260, "1f5de9236d2e85f5fdf4b3c500f2d4926f8d9449f28f5394472d9e8d83b91b4d"),
    ModelFile("tessdata/jpn_vert.traineddata", 3037480, "bf1e2640954691797e2dc14f38533e601b59ee37958698ae0f0b81dc6f09c71b"),
    ModelFile("tessdata/pdf.ttf", 572, "c7845420925a23d88ed830a63957b8af85a66a8daf8d9fc90e843673b2ef1a59"),
    ModelFile("tessdata/tessconfigs/batch", 49, "d91107c3a8c1c311b00c64aee56cbce4d48894c6e5762165f1ec7871c7b7bf4e"),
    ModelFile("tessdata/tessconfigs/batch.nochop", 37, "5acabb534cfd4fd8fe111c854955e1ffa9390619ef43775b1a5fbaf5283f68bb"),
    ModelFile("tessdata/tessconfigs/matdemo", 243, "d098cdf6ffe691ccc9dfa4490603f6ae33cdd313010cedfa50007ebde3ddd2d0"),
    ModelFile("tessdata/tessconfigs/msdemo", 368, "0ed753a05ea60766f4269d81873b6390e937ea2df1758de91c57db7e92429555"),
    ModelFile("tessdata/tessconfigs/nobatch", 1, "01ba4719c80b6fe911b091a7c05124b64eeece964e09c058ef8f9805daca546b"),
    ModelFile("tessdata/tessconfigs/segdemo", 295, "7ec19f77f8c76b4dfb33ec8b13e11d7685ae5c9cf6eca4e7333cce0513ddac56"),
    ModelFile("tesseract.exe", 1867784, "c66f0f12ed76f6aa455dac97684bbc86756d6a732380bee09122454cfda3f420"),
    ModelFile("zlib1.dll", 128488, "93e9243a44c29200eeacaf9658efe2558581770e4b11ca4b500e18e424a6e3b5"),
), "https://github.com/tesseract-ocr/tesseract", "https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE")

OCR_MODEL_IDS = (PPOCR_V4.id, PPOCR_V6.id)
OCR_BUNDLE_NAMES = {PPOCR_V4.id: "lyria-ppocr-v4.zip", PPOCR_V6.id: "lyria-ppocr-v6.zip",
                    TESSERACT.id: "lyria-tesseract-win64.zip"}
CATALOG = {model.id: model for model in (QWEN, UVR, UVR_HQ1, ASR, NEXTFIRE, PPOCR_V4, PPOCR_V6, TESSERACT)}
# Evaluated experimental choices retain explicit limitations and separate licenses.
EVALUATED_MODELS = ({
    "repo": "NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn",
    "license": "CC-BY-NC-SA-4.0",
    "enabled": True,
    "reason": "Explicit Japanese-only experimental choice; editable readings and review of forced-path candidates required. Code license does not change noncommercial weight terms.",
    "source": "https://huggingface.co/NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn",
},)
MODEL_SCOPE_REVISION = "053506a54ad1c9deea6105050330d7c500b9f098"
ASR_MODEL_SCOPE_REVISION = "005b749cd1566dc579fe0238316087e2fc1945c0"
DOWNLOAD_SOURCES = {
    "mirror": {"label": "国内镜像源（推荐 · HF-Mirror / 魔搭 / GitHub 加速）", "revision": QWEN.revision,
               "page": "https://hf-mirror.com"},
    "official": {"label": "官方直连源（Hugging Face / GitHub）", "revision": QWEN.revision,
                 "page": "https://huggingface.co"},
    "huggingface": {"label": "Hugging Face · 官方 Qwen", "revision": QWEN.revision,
                   "page": QWEN.source_url},
    "modelscope": {"label": "ModelScope · 官方 Qwen", "revision": MODEL_SCOPE_REVISION,
                  "page": "https://modelscope.cn/models/Qwen/Qwen3-ForcedAligner-0.6B-hf"},
}
DOWNLOAD_SOURCES["uvr"] = {"label": 'GitHub · 官方 UVR', "revision": UVR.revision, "page": UVR.source_url}
BLOCK = 1024 * 1024
DOWNLOAD_READ_TIMEOUT = 30

def _source(source):
    try:
        return DOWNLOAD_SOURCES[source]
    except (KeyError, TypeError) as exc:
        raise ModelError('请选择软件内置的官方下载源或国内镜像源，或使用离线导入。') from exc

# RapidOCR 3.4.1's registry and licenses/ppocrv6/SOURCE_MANIFEST.json pin
# these exact ONNX conversions, not Paddle's similarly named re-exports.
_OCR_HF_SPACE = "spaces/RapidAI/RapidOCR/resolve/5126d3e65a22c45dcc2afb3d4f25480b4c059748/models/"
_OCR_HF_PATHS = {
    "ch_PP-OCRv4_det_infer.onnx": _OCR_HF_SPACE + "text_det/ch_PP-OCRv4_det_infer.onnx",
    "ch_PP-OCRv4_rec_infer.onnx": _OCR_HF_SPACE + "text_rec/ch_PP-OCRv4_rec_infer.onnx",
    _OCR_CLS.name: "SWHL/RapidOCR/resolve/1cfba2e90fc938db55889873735088de210cc173/PP-OCRv1/" + _OCR_CLS.name,
}


def _rapidocr_urls(item, source):
    name = item.name
    v6 = name.startswith("PP-OCRv6_")
    stage = "cls" if name == _OCR_CLS.name else ("det" if "_det_" in name else "rec")
    level = "PP-OCRv6" if v6 else "PP-OCRv4"
    base = _OCR_HOME + "/resolve/"
    if v6:
        # Same bytes in the v3.9.2/v3.10.0 registries.
        ms = [f"{base}{tag}/onnx/{level}/{stage}/{name}" for tag in ("v3.10.0", "v3.9.2")]
    else:
        ms = [f"{base}v3.4.0/onnx/{level}/{stage}/{name}",
              f"{base}v3.10.0/onnx/{level}/{stage}/" + name.replace("_infer.onnx", "_mobile.onnx")]
    hf_path = _OCR_HF_PATHS.get(name)
    hf = ["https://huggingface.co/" + hf_path] if hf_path else []
    if source == "mirror":
        return ms[:1] + (["https://hf-mirror.com/" + hf_path] if hf_path else []) + hf + ms[1:]
    if source == "official":
        return ms + hf
    if source == "modelscope":
        return ms
    if source == "huggingface" and hf:
        return hf
    raise ModelError("该文件没有经核实的所选源；请选择国内镜像源、魔搭或离线导入。")


_TESSERACT_SETUP_URL = "https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3/tesseract-ocr-w64-setup-5.5.3.20260724.exe"
_TESSERACT_SETUP_FILE = ModelFile(
    "tesseract-ocr-w64-setup-5.5.3.20260724.exe",
    26573224,
    "bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4",
)
_TESSDATA_FAST_BASE = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/"
_TESSDATA_LANG_FILES = (
    "tessdata/chi_sim.traineddata",
    "tessdata/eng.traineddata",
    "tessdata/jpn.traineddata",
    "tessdata/jpn_vert.traineddata",
)
_TESSERACT_PATCHED_LZMA = "liblzma-5.dll"


def _tesseract_upstream_urls(raw_url, source="mirror"):
    _source(source)
    if source == "mirror":
        if raw_url.startswith(("https://github.com/", "https://raw.githubusercontent.com/")):
            return ["https://gh-proxy.com/" + raw_url, "https://ghfast.top/" + raw_url, raw_url]
        return ["https://gh-proxy.com/" + raw_url, raw_url]
    if source in ("official", "uvr", "huggingface"):
        return [raw_url]
    raise ModelError("Tesseract 组件不支持仅魔搭源，请改用国内镜像源、官方直连源或导入本地 ZIP。")


def download_urls(spec, item, source="mirror"):
    """Build ordered pinned candidate URLs for explicit source mode."""
    _source(source)
    if item not in spec.files:
        raise ModelError('模型文件不在所需清单中。')
    if spec.id in OCR_MODEL_IDS:
        return _rapidocr_urls(item, source)
    if spec.id == TESSERACT.id:
        if item.name in _TESSDATA_LANG_FILES:
            return _tesseract_upstream_urls(_TESSDATA_FAST_BASE + Path(item.name).name, source)
        if item.name != _TESSERACT_PATCHED_LZMA:
            return _tesseract_upstream_urls(_TESSERACT_SETUP_URL, source)
        raise ModelError("liblzma-5.dll 使用随附安全审计补丁提供，不从外部单独下载。")
    quoted = urllib.parse.quote(item.name, safe='')
    gh_url = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/" + item.name
    hf_url = f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{quoted}"
    hf_mirror_url = f"https://hf-mirror.com/{spec.repo}/resolve/{spec.revision}/{quoted}"
    if source == "mirror":
        if spec.id in SEPARATION_MODELS:
            return [
                "https://gh-proxy.com/" + gh_url,
                "https://ghfast.top/" + gh_url,
                gh_url,
            ]
        urls = [hf_mirror_url]
        if spec.id == QWEN.id and spec.repo == QWEN.repo and spec.revision == QWEN.revision:
            urls.append(f"https://modelscope.cn/models/{spec.repo}/resolve/{MODEL_SCOPE_REVISION}/{quoted}")
        elif spec.id == ASR.id and spec.repo == ASR.repo and spec.revision == ASR.revision:
            urls.append(f"https://modelscope.cn/models/{spec.repo}/resolve/{ASR_MODEL_SCOPE_REVISION}/{quoted}")
        urls.append(hf_url)
        return urls
    if source == "official":
        if spec.id in SEPARATION_MODELS:
            return [gh_url]
        return [hf_url]
    if spec.id in SEPARATION_MODELS:
        if source != "uvr":
            raise ModelError('人声分离模型（UVR）仅支持从 GitHub 官方源或国内镜像源下载或离线导入。')
        return [gh_url]
    if source == "uvr":
        raise ModelError('所选模型不属于 UVR 官方发布模型。')
    if source == "huggingface":
        return [hf_url]
    if spec.id != QWEN.id or spec.repo != QWEN.repo or spec.revision != QWEN.revision:
        raise ModelError('该模型暂不支持从魔搭（ModelScope）下载，请改用国内镜像源、Hugging Face 或离线导入。')
    return [f"https://modelscope.cn/models/{spec.repo}/resolve/{MODEL_SCOPE_REVISION}/{quoted}"]


def download_url(spec, item, source=None):
    return download_urls(spec, item, source or ("mirror" if spec.id in OCR_MODEL_IDS else "huggingface"))[0]


def default_cache():
    preset=os.environ.get("LYRIA_SPLIT_MODEL_CACHE")
    if preset and Path(preset).is_absolute():return Path(preset)
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache"))) / "Lyria" / "models-v1"

def check_cancel(cancel):
    if cancel():
        raise InterruptedError('已取消本地模型任务。')

def _plain_path(path):
    """Reject symlinks/junctions rather than follow a model cache elsewhere."""
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ModelError('模型目录不支持符号链接或映射目录，请选择普通本地文件夹。')
    return path

def _spec(model_id):
    try:
        return CATALOG[model_id]
    except KeyError as exc:
        raise ModelError('不支持加载该模型文件。') from exc

def _hash_file(path, item, cancel=lambda: False):
    path = _plain_path(path)
    if not path.is_file() or path.stat().st_size != item.size:
        raise ModelError(f"模型文件缺失或大小不符：{item.name}")
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(BLOCK):
            check_cancel(cancel)
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ModelError(f'校验期间模型文件发生了变动：{item.name}')
    if digest.hexdigest() != item.sha256:
        raise ModelError(f'模型文件校验未通过（可能已损坏）：{item.name}，请重新下载或导入。')

def _trusted_url(url, source="huggingface"):
    _source(source)
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
            return False
    except ValueError:
        return False
    uvr_hosts = ("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com", "raw.githubusercontent.com")
    hf_trusted = (host == "huggingface.co" or host.endswith(".huggingface.co") or
                  host == "hf.co" or host.endswith(".hf.co"))
    ms_trusted = host == "modelscope.cn" or host.endswith(".modelscope.cn")
    if source == "uvr":
        return host in uvr_hosts
    if source == "modelscope":
        # Deliberately do not allow all aliyuncs.com (shared tenants). A newly
        # observed CDN host must be reviewed before a release expands this list.
        return ms_trusted
    if source == "official":
        return hf_trusted or host in uvr_hosts
    if source == "mirror":
        return (host in uvr_hosts or hf_trusted or ms_trusted or
                host == "hf-mirror.com" or host.endswith(".hf-mirror.com") or
                host == "gh-proxy.com" or host.endswith(".gh-proxy.com") or
                host == "ghfast.top" or host.endswith(".ghfast.top"))
    return hf_trusted

class _TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, source="huggingface"):
        super().__init__()
        _source(source)
        self.source = source

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _trusted_url(newurl, self.source):
            raise ModelError('下载链接跳转到了非官方域名，已停止下载；请切换下载源或使用离线导入。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _https_handlers():
    paths = ssl.get_default_verify_paths()
    if (paths.cafile and Path(paths.cafile).is_file()) or (paths.capath and Path(paths.capath).is_dir()):
        return ()
    try:
        import certifi
    except ImportError:
        return ()
    cafile = Path(certifi.where())
    if cafile.is_file():
        return (urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(cafile))),)
    return ()


class _ResilientOpener:
    """Use configured system proxy first, falling back to direct connection on proxy failure."""

    def __init__(self, *, policy=None, archive_url=None):
        handlers = _https_handlers()
        redirect = _ArchiveRedirect(archive_url) if archive_url else _TrustedRedirect(policy)
        self._default = urllib.request.build_opener(*handlers, redirect)
        self._direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), *handlers, redirect)
        self._prefer_direct = False

    def open(self, request, timeout=DOWNLOAD_READ_TIMEOUT):
        if self._prefer_direct:
            return self._direct.open(request, timeout=timeout)
        if not urllib.request.getproxies():
            return self._default.open(request, timeout=timeout)
        try:
            return self._default.open(request, timeout=timeout)
        except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (407, 502, 503, 504):
                raise
            response = self._direct.open(request, timeout=timeout)
            self._prefer_direct = True
            return response

def _change_stamp(path, stat):
    """Windows st_ctime is creation time; use NTFS ChangeTime for cache reuse.

    If the OS/filesystem cannot supply it, fail closed to full hashing rather
    than trusting a timestamp that can be preserved by an ordinary copy tool.
    """
    if os.name != "nt":
        return stat.st_ctime_ns
    import ctypes
    from ctypes import wintypes
    class BasicInfo(ctypes.Structure):
        _fields_ = [(name, ctypes.c_longlong) for name in
                    ("CreationTime", "LastAccessTime", "LastWriteTime", "ChangeTime")] + [
                    ("FileAttributes", wintypes.DWORD)]
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    create = api.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    query = api.GetFileInformationByHandleEx
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    query.restype = wintypes.BOOL
    close = api.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handle = create(str(path), 0x80, 7, None, 3, 0, None)  # READ_ATTRIBUTES, share R/W/delete
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), "Cannot query model file change stamp")
    try:
        info = BasicInfo()
        if not query(handle, 0, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "Cannot query model file change stamp")
        return info.ChangeTime
    finally:
        close(handle)


_OCR_HINT = "不会自动下载。请打开「模型下载与加速中心」，下载或导入对应 OCR 组件。"


def _ocr_cache(cache_root):
    return Path(cache_root) if cache_root else default_cache()


def _absolute_env(name):
    value = os.environ.get(name)
    return Path(value) if value and Path(value).is_absolute() else None


def _dev_resources(resources_dir):
    return Path(resources_dir) if resources_dir is not None else Path(__file__).resolve().parents[1] / "resources"


def resolve_ocr_models_dir(cache_root=None, *, resources_dir=None):
    """Lookup only; never create a cache or use RapidOCR wheel-bundled weights."""
    explicit = _absolute_env("LYRIA_OCR_MODELS_DIR")
    if explicit is not None:
        return explicit
    cached = _ocr_cache(cache_root) / "ocr-models"
    if cached.exists() or getattr(sys, "frozen", False):
        return cached
    development = _dev_resources(resources_dir) / "models"
    return development if development.is_dir() else cached


def _tesseract_location(cache_root=None, *, resources_dir=None):
    """Return (component directory, executable, managed) without launching anything."""
    explicit = _absolute_env("LYRIA_TESSERACT_DIR")
    cached = _ocr_cache(cache_root) / "tesseract"
    if explicit is not None or cached.exists() or getattr(sys, "frozen", False):
        directory = explicit or cached
        return directory, directory / "tesseract.exe", True
    binary = _absolute_env("LYRICSYNC_TESSERACT")
    if binary and binary.is_file():
        return binary.parent, binary, False
    development = _dev_resources(resources_dir) / "tesseract"
    if (development / "tesseract.exe").is_file():
        return development, development / "tesseract.exe", True
    candidates = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe"]
    system = shutil.which("tesseract")
    if system:
        candidates.append(Path(system))
    for binary in candidates:
        if binary.is_file():
            return binary.parent, binary, False
    return cached, cached / "tesseract.exe", True


def resolve_tesseract_dir(cache_root=None, *, resources_dir=None):
    return _tesseract_location(cache_root, resources_dir=resources_dir)[0]


@lru_cache(maxsize=384)
def _verified_file_stamp(path, item, identity):
    # Memory only. Filesystems with no trustworthy change stamp always rehash.
    _hash_file(path, item)


def verified_ocr_component(directory, model_id, *, hashes=True):
    """Enforce bundled pins before engine construction. No network or disk writes."""
    spec = _spec(model_id)
    if model_id not in OCR_BUNDLE_NAMES:
        raise ModelError("不是可选 OCR 组件。")
    try:
        root = _plain_path(directory)
        if model_id == TESSERACT.id and root.is_dir():
            # The Windows child runs with cwd=tessdata, not just beside the EXE.
            # Keep that directory and all loader search paths free of extra DLLs
            # and manifests too. HTML/JAR docs exist only in the original dev tree.
            dev = not getattr(sys, "frozen", False) and root == _dev_resources(None) / "tesseract"
            _file_inventory(root, {f.name for f in spec.files},
                            ignored_suffixes=(".html", ".jar") if dev else ())
        for item in spec.files:
            target = _plain_path(root / item.name)
            st = target.stat()
            if not stat_mode.S_ISREG(st.st_mode) or st.st_size != item.size:
                raise ModelError("模型文件大小校验失败：" + item.name)
            if hashes:
                try:
                    changed = _change_stamp(target, st)
                except OSError:
                    _hash_file(target, item)
                else:
                    _verified_file_stamp(target, item, (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, changed))
    except (ModelError, OSError) as exc:
        raise ModelError(f"OCR 组件 {model_id} 缺失或校验失败：{exc}。{_OCR_HINT}") from exc
    return {item.name: item.sha256 for item in spec.files} if hashes else {}


def ocr_runtime_status(cache_root=None, settings=None):
    """Offline, read-only component readiness. Presence is not a digest match."""
    options = settings or {}
    if cache_root is None:
        cache_root = options.get("cache_root")
    models = resolve_ocr_models_dir(cache_root)
    tess, binary, managed = _tesseract_location(cache_root)
    def ready(root, component):
        try:
            verified_ocr_component(root, component)
            return True
        except (ModelError, OSError):
            return False
    v4, v6 = (ready(models, model_id) for model_id in OCR_MODEL_IDS)
    if managed:
        tess_ready = ready(tess, TESSERACT.id)
    else:
        # Distro installations may store data outside the executable's folder.
        # Inspect local known paths only; a status query must not run a binary.
        langs = str(options.get("language", "jpn+eng")).split("+")
        folders = [tess / "tessdata"]
        if prefix := _absolute_env("TESSDATA_PREFIX"):
            folders.insert(0, prefix)
        if os.name != "nt":
            folders.extend(Path("/usr/share/tesseract-ocr").glob("*/tessdata"))
        tess_ready = binary.is_file() and all(re.fullmatch(r"[\w-]+", x) for x in langs) and any(
            all((folder / (x + ".traineddata")).is_file() for x in langs) for folder in folders)
    return {"rapidocr_v4_ready": v4, "rapidocr_v6_ready": v6, "tesseract_ready": tess_ready,
            "any_ocr_ready": v4 or v6 or tess_ready, "models_dir": str(models), "tesseract_dir": str(tess)}


def _member_dirs(names):
    return {"/".join(parts[:i]) for name in names for parts in (name.split("/"),)
            for i in range(1, len(parts))}


def _file_inventory(directory, allowed, *, ignored_suffixes=()):
    """Reject aliases, reparse points, special files, unexpected dirs or DLLs."""
    directory = _plain_path(directory)
    folders = _member_dirs(allowed)
    pending, found = [directory], set()
    while pending:
        for entry in pending.pop().iterdir():
            _plain_path(entry)
            name = entry.relative_to(directory).as_posix()
            if entry.is_dir() and name in folders:
                pending.append(entry)
            elif name in allowed and entry.is_file():
                found.add(name)
            elif entry.suffix.lower() in ignored_suffixes and entry.is_file():
                continue
            else:
                raise ModelError("模型目录中包含多余文件或目录：" + name)
    return found


def _allowed_in_cache(spec):
    if spec.id in OCR_MODEL_IDS:
        return {f.name for key in OCR_MODEL_IDS for f in _spec(key).files}
    return {f.name for f in spec.files}


def _archive_id(path):
    return next((key for key, name in OCR_BUNDLE_NAMES.items() if name == path.name.lower()), None)


def _archive_limit(spec):
    # Stored data, deflate expansion, directory/header/footer overhead.
    return spec.size + max(1024 * 1024, spec.size // 100)


def _https_origin(url):
    try:
        parsed = urllib.parse.urlsplit(url)
        if (not isinstance(url, str) or "\\" in url or any(ord(c) < 32 for c in url)
                or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.fragment or parsed.port not in (None, 443)):
            return None
        return parsed.hostname.lower()
    except (ValueError, TypeError, AttributeError):
        return None


def _archive_redirect_allowed(original, target):
    origin, host = _https_origin(original), _https_origin(target)
    if not origin or not host:
        return False
    return (origin == host or
            any(_trusted_url(original, group) and _trusted_url(target, group)
                for group in ("huggingface", "modelscope", "uvr")))


class _ArchiveRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, url):
        self.origin = url

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _archive_redirect_allowed(self.origin, newurl):
            raise ModelError("Tesseract 归档跳转到未经授权的地址，已停止下载。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_zip_envelope(stream, limit, member_limit):
    """Bound metadata allocation *before* ZipFile constructs its member objects.

    These small components need neither multi-disk nor ZIP64 archives. Compressed
    payload bytes alone aren't a useful bound on a malicious central directory.
    """
    size = stream.seek(0, os.SEEK_END)
    if size > limit:
        raise ModelError("OCR 归档超过组件大小上限。")
    length = min(size, 65535 + 22)
    stream.seek(size - length)
    tail = stream.read(length)
    # Match the standard reader's choice: exact trailing EOCD if no ZIP comment,
    # otherwise its rightmost signature in the bounded final comment window.
    end_tag = bytes.fromhex("50 4b 05 06")
    at = (len(tail)-22 if len(tail) >= 22 and tail[-22:-18] == end_tag and tail[-2:] == bytes(2)
          else tail.rfind(end_tag))
    if at < 0 or at + 22 > len(tail):
        raise ModelError("无效或截断的 OCR ZIP 归档。")
    disk, first, per_disk, count, cd_size, cd_offset, comment = struct.unpack_from("<4H2IH", tail, at + 4)
    if (disk or first or per_disk != count or not 0 < count <= member_limit
            or cd_size > 4096 * member_limit or cd_offset + cd_size > size
            or at + 22 + comment != len(tail)):
        raise ModelError("OCR ZIP 目录大小、成员数或结构异常。")
    pos = size - length + at
    if pos >= 20:
        stream.seek(pos - 20)
        if stream.read(4) == bytes.fromhex("50 4b 06 07"):
            raise ModelError("此 OCR 组件不需要 ZIP64 归档，请使用普通 ZIP。")
    stream.seek(0)


def _extract_pinned_zip(stream, staging, spec, cancel, progress):
    """Never extract archive-supplied paths. Copy only the code-pinned names."""
    expected = {item.name: item for item in spec.files}
    directories = _member_dirs(expected)
    _check_zip_envelope(stream, _archive_limit(spec), len(expected) + len(directories))
    try:
        with zipfile.ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members) > len(expected) + len(directories):
                raise ModelError("OCR 归档包含多余或重复的成员。")
            seen = set()
            files = {}
            for info in members:
                check_cancel(cancel)
                name = info.filename
                directory = info.is_dir()
                mode = stat_mode.S_IFMT(info.external_attr >> 16)
                if (name != info.orig_filename or name in seen or (info.flag_bits & 1)
                        or info.external_attr & 0x400   # Windows reparse point
                        or mode not in (0, stat_mode.S_IFDIR if directory else stat_mode.S_IFREG)
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ModelError("OCR 归档含重复成员、别名、链接、加密或不支持的压缩格式。")
                seen.add(name)
                if directory and name[:-1] in directories and info.file_size == 0:
                    continue
                # Exact allowlist also rejects Windows drive/UNC/ADS, dot segments,
                # backslashes, trailing dots, case aliases and manifest impostors.
                if name not in expected or info.file_size != expected[name].size:
                    raise ModelError("OCR 归档路径或文件大小不在内置清单中：" + name)
                files[name] = info
            if files.keys() != expected.keys():
                raise ModelError("OCR 归档缺少模型或运行库文件。")
            done = 0
            for name, item in expected.items():
                check_cancel(cancel)
                out = _plain_path(staging / name)
                out.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                count = 0
                with archive.open(files[name]) as source, out.open("xb") as target:
                    while data := source.read(BLOCK):
                        check_cancel(cancel)
                        count += len(data)
                        if count > item.size:
                            raise ModelError("OCR 归档成员超出预期大小：" + name)
                        digest.update(data)
                        target.write(data)
                        done += len(data)
                        progress(min(99, round(100 * done / spec.size)), "正在导入并校验：" + name)
                if count != item.size or digest.hexdigest() != item.sha256:
                    raise ModelError("OCR 归档文件校验未通过：" + name)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
        raise ModelError("OCR ZIP 归档已损坏或格式不受支持。") from exc


def _patched_liblzma_source(spec, cancel):
    lzma_item = next(item for item in spec.files if item.name == _TESSERACT_PATCHED_LZMA)
    candidates = []
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        candidates.append(_plain_path(Path(sys._MEIPASS) / "resources" / "windows-runtime" / "liblzma-5.dll"))
    candidates.append(_plain_path(_dev_resources(None) / "windows-runtime" / "liblzma-5.dll"))
    candidates.append(_plain_path(_dev_resources(None) / "tesseract" / "liblzma-5.dll"))
    for candidate in candidates:
        if candidate.is_file():
            _hash_file(candidate, lzma_item, cancel)
            return candidate
    raise ModelError("缺少经安全审计的 liblzma-5.dll 补丁文件，请重新安装软件或导入本地 ZIP。")


def _extract_pinned_tesseract_setup(setup_path, staging, spec, cancel, progress, *, setup_pin=None):
    """Stream-extract pinned Tesseract files from an NSIS Solid LZMA installer without executing it."""
    setup_pin = setup_pin or _TESSERACT_SETUP_FILE
    _hash_file(setup_path, setup_pin, cancel)
    expected_items = [
        item for item in spec.files
        if item.name not in _TESSDATA_LANG_FILES and item.name != _TESSERACT_PATCHED_LZMA
    ]
    by_key = {}
    for item in expected_items:
        by_key.setdefault((item.size, item.sha256), []).append(item)
    want_sizes = {item.size for item in expected_items}
    matched = set()
    tmp_block = _plain_path(staging / ".setup-block.tmp")
    try:
        with setup_path.open("rb") as raw_stream:
            prefix_buf = raw_stream.read(262144)
            sig_pos = prefix_buf.find(b"\xef\xbe\xad\xdeNullsoftInst")
            if sig_pos < 4:
                raise ModelError("Tesseract 官方安装包头格式异常。")
            fh_pos = sig_pos - 4
            if fh_pos + 33 > len(prefix_buf):
                raise ModelError("Tesseract 官方安装包头不完整。")
            flags, siginfo, magic, hdr_size, arch_size = struct.unpack_from("<II12sII", prefix_buf, fh_pos)
            if (flags != 0 or siginfo != 0xdeadbeef or magic != b"NullsoftInst"
                    or not (0 < hdr_size <= 4 * 1024 * 1024)
                    or not (33 < arch_size <= setup_pin.size - fh_pos)):
                raise ModelError("Tesseract 官方安装包归档参数异常。")
            raw_stream.seek(fh_pos + 28)
            hdr5 = raw_stream.read(5)
            if len(hdr5) != 5:
                raise ModelError("Tesseract 官方安装包压缩头缺失。")
            props = hdr5[0]
            dict_size = struct.unpack_from("<I", hdr5, 1)[0]
            if props >= 225 or not (0 < dict_size <= 64 * 1024 * 1024):
                raise ModelError("Tesseract 官方安装包 LZMA 参数异常。")
            dec = lzma.LZMADecompressor(
                format=lzma.FORMAT_RAW,
                filters=[{
                    "id": lzma.FILTER_LZMA1,
                    "lc": props % 9,
                    "lp": (props // 9) % 5,
                    "pb": (props // 9) // 5,
                    "dict_size": dict_size,
                }],
            )
            comp_remaining = arch_size - 33
            buf = bytearray()

            def _next_out_chunk():
                nonlocal comp_remaining
                while True:
                    check_cancel(cancel)
                    if not dec.needs_input:
                        out_data = dec.decompress(b"", max_length=BLOCK)
                        if out_data:
                            return out_data
                    if dec.eof or comp_remaining <= 0:
                        return b""
                    raw_in = raw_stream.read(min(65536, comp_remaining))
                    if not raw_in:
                        return b""
                    comp_remaining -= len(raw_in)
                    out_data = dec.decompress(raw_in, max_length=BLOCK)
                    if out_data:
                        return out_data

            def _ensure(need):
                while len(buf) < need:
                    piece = _next_out_chunk()
                    if not piece:
                        return False
                    buf.extend(piece)
                return True

            while len(matched) < len(expected_items):
                if not _ensure(4):
                    break
                block_len = struct.unpack_from("<I", buf, 0)[0]
                del buf[:4]
                if block_len > 64 * 1024 * 1024:
                    raise ModelError("Tesseract 官方安装包块长度异常。")
                if block_len == 0:
                    continue
                if block_len in want_sizes:
                    digest = hashlib.sha256()
                    rem = block_len
                    tmp_block.unlink(missing_ok=True)
                    with tmp_block.open("xb") as dst:
                        while rem > 0:
                            check_cancel(cancel)
                            if not buf:
                                piece = _next_out_chunk()
                                if not piece:
                                    raise ModelError("Tesseract 官方安装包解压流意外结束。")
                                buf.extend(piece)
                            take = min(rem, len(buf))
                            chunk_bytes = bytes(buf[:take])
                            del buf[:take]
                            dst.write(chunk_bytes)
                            digest.update(chunk_bytes)
                            rem -= take
                    candidates = [m for m in by_key.get((block_len, digest.hexdigest()), ()) if m.name not in matched]
                    if candidates:
                        for m in candidates[:-1]:
                            out = _plain_path(staging / m.name)
                            out.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(tmp_block, out)
                            matched.add(m.name)
                        last = candidates[-1]
                        out = _plain_path(staging / last.name)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(tmp_block, out)
                        matched.add(last.name)
                        progress(min(99, round(len(matched) * 100 / len(expected_items))), "正在解包并校验：" + last.name)
                    else:
                        tmp_block.unlink(missing_ok=True)
                else:
                    rem = block_len
                    while rem > 0:
                        check_cancel(cancel)
                        if not buf:
                            piece = _next_out_chunk()
                            if not piece:
                                raise ModelError("Tesseract 官方安装包解压流意外结束。")
                            buf.extend(piece)
                        take = min(rem, len(buf))
                        del buf[:take]
                        rem -= take
    except lzma.LZMAError as exc:
        raise ModelError("Tesseract 官方安装包解压失败。") from exc
    finally:
        tmp_block.unlink(missing_ok=True)
    if len(matched) != len(expected_items):
        raise ModelError("Tesseract 官方组件包解包校验未通过，缺少预期文件。")


class ModelManager:
    def __init__(self, root=None, *, tesseract_archive_url=None):
        self.root = _plain_path(root or default_cache())
        self.tesseract_archive_url = tesseract_archive_url

    def path(self, model_id=QWEN.id):
        spec = _spec(model_id)
        if spec.id in OCR_MODEL_IDS:
            return _plain_path(self.root / "ocr-models")
        if spec.id == TESSERACT.id:
            return _plain_path(self.root / "tesseract")
        return _plain_path(self.root / spec.id / spec.revision)

    def file_problem(self, model_id, details=""):
        spec = _spec(model_id)
        name = spec.files[0].name if model_id in SEPARATION_MODELS else spec.repo
        hint = "也可取消「先分离人声」继续打轴。" if model_id in SEPARATION_MODELS else ""
        return f"{name} 模型文件缺失或不完整。目录：{self.path(model_id)}。{details}请在「模型与环境」下载或本地导入后校验。{hint}"

    def _snapshot(self, spec):
        path = self.path(spec.id)
        names = {item.name for item in spec.files}
        if not path.is_dir():
            raise ModelError(self.file_problem(spec.id))
        actual_names = _file_inventory(path, _allowed_in_cache(spec))
        if names - actual_names:
            raise ModelError(self.file_problem(spec.id, "缺少 " + "、".join(sorted(names - actual_names)) + "。"))
        files = []
        for item in spec.files:
            target = _plain_path(path / item.name)
            stat = target.stat()
            if not target.is_file() or stat.st_size != item.size:
                raise ModelError(self.file_problem(spec.id, f"{item.name} 大小不符。"))
            try:
                changed = _change_stamp(target, stat)
            except OSError:
                changed = None
            files.append([item.name, item.size, item.sha256, stat.st_dev, stat.st_ino,
                          stat.st_mtime_ns, changed])
        return {"version": 1, "path": str(path), "model_id": spec.id,
                "revision": spec.revision, "files": files}

    def _receipt_path(self, model_id):
        spec = _spec(model_id)
        return _plain_path(self.root / '.verification-v1' / (spec.id + '.json'))

    def _record_verified(self, spec, snapshot):
        # This is a local performance receipt, NOT a signature or security boundary.
        # Only fixed bundled hashes authorize downloaded/imported model content.
        receipt = self._receipt_path(spec.id)
        try:
            receipt.parent.mkdir(parents=True, exist_ok=True)
            temporary = receipt.with_name(receipt.name + '.' + uuid.uuid4().hex + '.tmp')
            temporary.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
            os.replace(temporary, receipt)
        except OSError:
            # Read-only caches remain usable; they will be fully verified next run.
            pass

    def invalidate(self, model_id=QWEN.id):
        try:
            self._receipt_path(model_id).unlink(missing_ok=True)
        except OSError:
            pass

    def _receipt_matches(self, spec):
        try:
            receipt = self._receipt_path(spec.id)
            if receipt.stat().st_size > 65536:
                return False
            snapshot = self._snapshot(spec)
            if any(row[-1] is None for row in snapshot['files']):
                return False
            with receipt.open('r', encoding='utf-8') as stream:
                cached = json.loads(stream.read(65537))
            return cached == snapshot
        except (OSError, ValueError, ModelError):
            return False

    def ensure_verified(self, model_id=QWEN.id, *, cancel=lambda: False, progress=lambda p, m: None):
        """Reuse a prior SHA check only for unchanged local file identities.

        Not tamper-proof against a local actor who can alter models AND receipts.
        Explicit verify() always hashes all bytes. Runtime load failures invalidate.
        """
        check_cancel(cancel)
        spec = _spec(model_id)
        if self._receipt_matches(spec):
            progress(100, '模型文件未变动，沿用已完成的完整校验；运行效果仍需实际检查')
            return self.path(model_id)
        return self.verify(model_id, cancel=cancel, progress=progress)

    def status(self, model_id=QWEN.id):
        """Cheap presence only. Never mistake this for integrity verification."""
        spec = _spec(model_id)
        target = self.path(model_id)
        missing = [f.name for f in spec.files if not (target / f.name).is_file()]
        wrong_size = [f.name for f in spec.files if (target / f.name).is_file()
                      and (target / f.name).stat().st_size != f.size]
        present = not missing and not wrong_size
        return {"present": present, "verified": False, "verification_cached": present and self._receipt_matches(spec), "missing": missing, "wrong_size": wrong_size, "path": str(target),
                "bytes": spec.size, "license": spec.license, "revision": spec.revision}

    def verify(self, model_id=QWEN.id, *, cancel=lambda: False, progress=lambda p, m: None):
        spec = _spec(model_id)
        path = self.path(model_id)
        self.invalidate(model_id)
        before = self._snapshot(spec)
        for index, item in enumerate(spec.files):
            check_cancel(cancel)
            progress(round(100 * index / len(spec.files)), f'正在校验模型文件：{item.name}')
            _hash_file(path / item.name, item, cancel)
        if before != self._snapshot(spec):
            raise ModelError('校验期间模型文件发生了变动，请重新校验。')
        self._record_verified(spec, before)
        progress(100, '模型文件完整性校验通过')
        return path

    @contextmanager
    def _lock(self, spec):
        _plain_path(self.root).mkdir(parents=True, exist_ok=True)
        # Profiles share a classifier and the same atomic directory swap.
        group = "ocr-models" if spec.id in OCR_MODEL_IDS else spec.id
        lock = _plain_path(self.root / (group + ".lock"))
        try:
            descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise ModelError('该模型正在下载或校验中；若上次异常退出导致卡住，可手动删除模型目录中的 .lock 文件后重试。') from exc
        try:
            os.close(descriptor)
            yield
        finally:
            lock.unlink(missing_ok=True)

    def _publish(self, staging, spec, cancel):
        names = {item.name for item in spec.files}
        if _file_inventory(staging, names) != names:
            raise ModelError("暂存目录缺少所选组件文件。")
        for item in spec.files:
            _hash_file(staging / item.name, item, cancel)
        target = self.path(spec.id)
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = None
        disposable = False
        if target.exists() and spec.id in OCR_MODEL_IDS:
            # Build the new union before replacing anything. Installing v6 never
            # drops a working v4 (and vice versa). A corrupt sibling is preserved
            # but will not pass runtime verification.
            current = _file_inventory(target, _allowed_in_cache(spec))
            for name in sorted(current - names):
                check_cancel(cancel)
                old = _plain_path(target / name)
                destination = _plain_path(staging / name)
                try:
                    os.link(old, destination)
                except OSError:
                    shutil.copy2(old, destination)
            # The first installation of the other profile isn't a new version
            # of those weights: avoid retaining a duplicate 83 MB directory.
            replaced = {item.name: item for item in spec.files if item.name in current}
            try:
                for name, item in replaced.items():
                    _hash_file(target / name, item, cancel)
                disposable = True
            except ModelError:
                pass  # Keep the existing corrupt copy for inspection.
        check_cancel(cancel)
        if target.exists():
            previous = _plain_path(target.with_name(target.name + ".replaced-" + uuid.uuid4().hex))
            target.rename(previous)
        try:
            staging.rename(target)
            try:
                snapshot = self._snapshot(spec)
            except BaseException:
                target.rename(staging)
                raise
        except BaseException:
            if previous is not None:
                previous.rename(target)
            raise
        self._record_verified(spec, snapshot)
        if disposable and previous is not None:
            # Only our freshly renamed, fully enumerated private cache directory.
            shutil.rmtree(previous, ignore_errors=True)
        if spec.id in OCR_MODEL_IDS:
            for other_id in OCR_MODEL_IDS:
                if other_id == spec.id or not self._receipt_path(other_id).is_file():
                    continue
                try:
                    other_spec = _spec(other_id)
                    for item in other_spec.files:
                        _hash_file(target / item.name, item, cancel)
                    self._record_verified(other_spec, self._snapshot(other_spec))
                except (ModelError, OSError):
                    pass
        return target

    def import_folder(self, folder, model_id=None, *, cancel=lambda: False, progress=lambda p, m: None):
        """Copy allowlisted files from a folder, or import a single offline ZIP."""
        source = _plain_path(folder)
        if source.is_file() and source.suffix.lower() == ".zip":
            return self.import_zip(source, model_id, cancel=cancel, progress=progress)
        spec = _spec(model_id or QWEN.id)
        if source == self.path(spec.id):
            return self.verify(spec.id, cancel=cancel, progress=progress)
        with self._lock(spec), tempfile.TemporaryDirectory(dir=self.root, prefix=".import-") as tmp:
            staging = Path(tmp)
            copied = 0
            for item in spec.files:
                _hash_file(source / item.name, item, cancel)
                out = _plain_path(staging / item.name)
                out.parent.mkdir(parents=True, exist_ok=True)
                with (source / item.name).open("rb") as src, out.open("xb") as dst:
                    while chunk := src.read(BLOCK):
                        check_cancel(cancel)
                        dst.write(chunk)
                        copied += len(chunk)
                        progress(min(99, round(copied * 100 / spec.size)), f'正在导入模型文件：{item.name}')
            result = self._publish(staging, spec, cancel)
            progress(100, '模型导入并校验完成')
            return result

    def _install_zip(self, stream, spec, cancel, progress):
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".import-") as tmp:
            staging = Path(tmp)
            _extract_pinned_zip(stream, staging, spec, cancel, progress)
            result = self._publish(staging, spec, cancel)
            progress(100, "OCR 组件已安装并通过 SHA-256 校验")
            return result

    def import_zip(self, archive, model_id=None, *, cancel=lambda: False, progress=lambda p, m: None):
        source = _plain_path(archive)
        selected = model_id or _archive_id(source)
        if selected not in OCR_BUNDLE_NAMES or not source.is_file():
            raise ModelError("请选择有效的 OCR 组件 ZIP，并指定对应组件。")
        spec = _spec(selected)
        check_cancel(cancel)
        with source.open("rb") as stream, self._lock(spec):
            return self._install_zip(stream, spec, cancel, progress)

    def _download_tesseract(self, spec, url, cancel, progress, opener):
        if not _https_origin(url):
            raise ModelError("请在「模型下载与加速中心」配置 Tesseract ZIP 的 HTTPS 归档地址，或直接导入本地 ZIP。")
        check_cancel(cancel)
        client = opener or _ResilientOpener(archive_url=url)
        request = urllib.request.Request(url, headers={"User-Agent": "Lyria-local-model-manager/1", "Accept-Encoding": "identity"})
        with self._lock(spec), tempfile.TemporaryFile(dir=self.root) as stream:
            try:
                with client.open(request, timeout=DOWNLOAD_READ_TIMEOUT) as response, _cancel_response_read(response, cancel):
                    if response.getcode() != 200 or not _archive_redirect_allowed(url, response.geturl()):
                        raise ModelError("Tesseract 归档下载地址跳转或响应异常。")
                    read = getattr(response, "read1", None) or response.read
                    while block := read(BLOCK):
                        check_cancel(cancel)
                        if stream.tell() + len(block) > _archive_limit(spec):
                            raise ModelError("下载的 Tesseract 归档超出组件大小上限。")
                        stream.write(block)
                        progress(min(49, round(49 * stream.tell() / _archive_limit(spec))), "正在下载 Tesseract 离线组件")
            except InterruptedError:
                raise
            except (OSError, urllib.error.URLError) as exc:
                check_cancel(cancel)
                raise ModelError("Tesseract 归档下载中断；也可导入本地 ZIP。") from exc
            check_cancel(cancel)
            return self._install_zip(stream, spec, cancel,
                                     lambda n, msg: progress(50 + n // 2, msg))

    def _fetch_pinned_item(self, item, candidates, target, part, clients, source_info, policy_fn, meter, done_before, total_bytes, scale_pct, cancel, progress, opener):
        last_exc = None
        for candidate_index, url in enumerate(candidates):
            offset = part.stat().st_size if part.exists() else 0
            if offset > item.size:
                part.unlink()
                offset = 0
            resumes = 0
            while offset < item.size:
                attempt_start = offset
                headers = {"User-Agent": "Lyria-local-model-manager/1", "Accept-Encoding": "identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                try:
                    policy = policy_fn(url)
                    client = opener or clients.get(policy)
                    if client is None:
                        client = clients[policy] = _ResilientOpener(policy=policy)
                    response = client.open(urllib.request.Request(url, headers=headers), timeout=DOWNLOAD_READ_TIMEOUT)
                    with response, _cancel_response_read(response, cancel):
                        if not _trusted_url(response.geturl(), policy):
                            raise ModelError('下载连接非可信 HTTPS 地址，已停止下载。')
                        status = response.getcode()
                        if offset and status == 206:
                            value = response.headers.get("Content-Range", "")
                            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", value)
                            if (not match or int(match[1]) != offset or int(match[3]) != item.size
                                    or not offset <= int(match[2]) < item.size):
                                raise ModelError('服务器断点续传响应异常，请重试下载。')
                        elif status == 200:
                            offset = 0  # Server ignored Range: restart, never append duplicate bytes.
                        else:
                            raise ModelError(f"模型服务器返回异常状态：{status}")
                        meter.mark(done_before + offset)
                        read = getattr(response, "read1", None) or response.read
                        last_progress = 0.
                        with part.open("ab" if offset else "wb") as output:
                            while True:
                                check_cancel(cancel)
                                chunk = read(BLOCK)
                                check_cancel(cancel)
                                if not chunk:
                                    break
                                offset += len(chunk)
                                if offset > item.size:
                                    raise ModelError('下载文件大小超出预期，已停止下载。')
                                output.write(chunk)
                                now = time.monotonic()
                                if now - last_progress >= .15 or offset == item.size:
                                    pct = min(scale_pct, round((done_before + offset) * scale_pct / total_bytes))
                                    progress(pct, f"{source_info['label']} | {item.name}\n" + meter.update(done_before + offset))
                                    last_progress = now
                        if offset < item.size:
                            raise OSError("模型连接提前结束，等待断点续传")
                except (OSError, urllib.error.URLError, http.client.HTTPException, ModelError) as exc:
                    if isinstance(exc, InterruptedError):
                        raise
                    check_cancel(cancel)
                    last_exc = exc
                    if isinstance(exc, ModelError) and '206' in str(exc):
                        raise
                    is_http_client_err = isinstance(exc, urllib.error.HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504)
                    if not isinstance(exc, ModelError) and not is_http_client_err and offset > attempt_start and resumes < 3:
                        resumes += 1
                        pct = min(scale_pct, round((done_before + offset) * scale_pct / total_bytes))
                        progress(pct, f"{source_info['label']} 传输中断，正在自动续传（第 {resumes}/3 次）…")
                        time.sleep(0.5)
                        continue
                    break
            else:
                last_exc = None
            if offset < item.size:
                if candidate_index + 1 < len(candidates):
                    pct = min(scale_pct, round((done_before + offset) * scale_pct / total_bytes))
                    progress(pct, f"{source_info['label']} 当前节点连接受阻，自动切换备用线路…")
                    continue
                raise ModelError(f"{source_info['label']} 下载中断，已保留下载进度，可点击重试、切换下载源或离线导入。") from last_exc
            try:
                _hash_file(part, item, cancel)
                last_exc = None
                break
            except ModelError as exc:
                # Wrong bytes must not be resumed forever.
                part.unlink(missing_ok=True)
                last_exc = exc
                if candidate_index + 1 < len(candidates):
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        part.rename(target)

    def _download_tesseract_public(self, spec, source, cancel, progress, opener):
        source = source or "mirror"
        source_info = _source(source)
        lzma_src = _patched_liblzma_source(spec, cancel)
        upstream_plan = [(_TESSERACT_SETUP_FILE, _tesseract_upstream_urls(_TESSERACT_SETUP_URL, source))]
        for rel in _TESSDATA_LANG_FILES:
            lang_item = next(item for item in spec.files if item.name == rel)
            upstream_plan.append((lang_item, _tesseract_upstream_urls(_TESSDATA_FAST_BASE + Path(rel).name, source)))
        upstream_total = sum(item.size for item, _ in upstream_plan)
        check_cancel(cancel)
        clients = {}
        policy = "mirror" if source == "mirror" else "uvr"
        with self._lock(spec):
            suffix = "" if source in ("huggingface", "official") else "-" + source
            staging = _plain_path(self.root / (".download-" + spec.id + "-" + spec.revision + suffix))
            if staging.exists():
                for entry in list(staging.iterdir()):
                    if entry.name != ".upstream":
                        if entry.is_dir():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
            staging.mkdir(exist_ok=True)
            upstream_dir = _plain_path(staging / ".upstream")
            upstream_dir.mkdir(exist_ok=True)
            total = 0
            meter = DownloadMeter(upstream_total)
            for u_item, candidates in upstream_plan:
                check_cancel(cancel)
                base_name = Path(u_item.name).name
                target = _plain_path(upstream_dir / base_name)
                part = _plain_path(upstream_dir / (base_name + ".part"))
                if target.exists():
                    _hash_file(target, u_item, cancel)
                    total += u_item.size
                    continue
                self._fetch_pinned_item(
                    u_item, candidates, target, part, clients, source_info,
                    lambda _u, p=policy: p, meter, total, upstream_total, 78, cancel, progress, opener,
                )
                total += u_item.size
            _extract_pinned_tesseract_setup(
                upstream_dir / _TESSERACT_SETUP_FILE.name, staging, spec, cancel,
                lambda p, msg: progress(78 + (p * 17) // 100, msg),
            )
            for rel in _TESSDATA_LANG_FILES:
                check_cancel(cancel)
                lang_item = next(item for item in spec.files if item.name == rel)
                src_lang = _plain_path(upstream_dir / Path(rel).name)
                dst_lang = _plain_path(staging / rel)
                dst_lang.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src_lang, dst_lang)
                _hash_file(dst_lang, lang_item, cancel)
            lzma_item = next(item for item in spec.files if item.name == _TESSERACT_PATCHED_LZMA)
            dst_lzma = _plain_path(staging / _TESSERACT_PATCHED_LZMA)
            shutil.copyfile(lzma_src, dst_lzma)
            _hash_file(dst_lzma, lzma_item, cancel)
            shutil.rmtree(upstream_dir)
            progress(96, "正在完成 Tesseract 完整性校验与安装…")
            result = self._publish(staging, spec, cancel)
            progress(100, '模型下载并校验完成')
            return result

    def download(self, model_id=QWEN.id, *, source=None, archive_url=None, cancel=lambda: False, progress=lambda p, m: None, opener=None):
        """Explicit only. Resume pinned files; incomplete data is never a model."""
        spec = _spec(model_id)
        if spec.id == TESSERACT.id:
            url = archive_url or self.tesseract_archive_url or os.environ.get("LYRIA_TESSERACT_ARCHIVE_URL")
            if url:
                return self._download_tesseract(spec, url, cancel, progress, opener)
            return self._download_tesseract_public(spec, source, cancel, progress, opener)
        if archive_url is not None:
            raise ModelError("仅 Tesseract 组件接受自定义归档地址；其他模型使用固定版本源。")
        source = source or ("mirror" if spec.id in OCR_MODEL_IDS else "huggingface")
        source_info = _source(source)
        # Reject unsupported source/profile pairs before creating even a staging directory.
        for required in spec.files:
            download_urls(spec, required, source)
        check_cancel(cancel)
        clients = {}
        with self._lock(spec):
            suffix = "" if source in ("huggingface", "official") else "-" + source
            staging = _plain_path(self.root / (".download-" + spec.id + "-" + spec.revision + suffix))
            staging.mkdir(exist_ok=True)
            total = 0
            meter = DownloadMeter(spec.size)
            def _policy(url):
                if spec.id in OCR_MODEL_IDS:
                    host = urllib.parse.urlsplit(url).hostname
                    return ("modelscope" if host.endswith("modelscope.cn") else
                            "mirror" if host == "hf-mirror.com" else "huggingface")
                return source
            for item in spec.files:
                check_cancel(cancel)
                target = _plain_path(staging / item.name)
                part = _plain_path(staging / (item.name + ".part"))
                if target.exists():
                    _hash_file(target, item, cancel)
                    total += item.size
                    continue
                self._fetch_pinned_item(
                    item, download_urls(spec, item, source), target, part, clients, source_info,
                    _policy, meter, total, spec.size, 99, cancel, progress, opener,
                )
                total += item.size
            result = self._publish(staging, spec, cancel)
            progress(100, '模型下载并校验完成')
            return result



@contextmanager
def _cancel_response_read(response, cancel):
    """Cancel only our response socket. Connect/header phases use OS timeouts."""
    raw = getattr(getattr(response, "fp", None), "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is None:
        yield
        return
    done = threading.Event()
    def watch():
        while not done.wait(.05):
            if cancel():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                # Windows shutdown does not reliably wake a stalled timed read.
                # Detach prevents a later close from touching a reused descriptor.
                try:
                    socket.close(sock.detach())
                except (OSError, ValueError):
                    pass
                return
    monitor = threading.Thread(target=watch, name="Lyria-model-read-cancel", daemon=True)
    monitor.start()
    try:
        yield
    finally:
        done.set()
        monitor.join()


def readable_bytes(value):
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f} GB"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f} MB"
    if value >= 1000:
        return f"{value / 1000:.1f} KB"
    return f"{value:.0f} B"


class DownloadMeter:
    """Measure only newly received bytes, never restored partial file bytes."""
    def __init__(self, total, clock=time.monotonic):
        self.total, self.clock = total, clock
        self.samples = deque()
    def mark(self, done):
        self.samples.clear()
        self.samples.append((self.clock(), done))
    def update(self, done):
        now = self.clock()
        if not self.samples or done < self.samples[-1][1]:
            self.mark(done)
        self.samples.append((now, done))
        while len(self.samples) > 2 and self.samples[1][0] < now - 8:
            self.samples.popleft()
        elapsed = now - self.samples[0][0]
        received = done - self.samples[0][1]
        speed = received / elapsed if elapsed >= .5 and received > 0 else None
        rate = readable_bytes(speed) + "/s" if speed else "未知"
        eta = "未知"
        if speed and elapsed >= 2:
            seconds = max(0, round((self.total - done) / speed))
            eta = f"{seconds // 60} 分 {seconds % 60} 秒" if seconds >= 60 else f"{seconds} 秒"
        return f"已下载 {readable_bytes(done)} / {readable_bytes(self.total)} · 速度 {rate} · 预计剩余 {eta}"
