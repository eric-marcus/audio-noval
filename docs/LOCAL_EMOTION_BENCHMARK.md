# 本地 emotion2vec+ Base 试验

本地测试值得用 emotion2vec+ Base 做 CPU 表演特征对照和复听定位。用同角色、不同文本的人工正反样片校验结果。情感标签及特征距离仅作提示，暂不接入 L2，不触发自动拒收或返工。

Codex Cloud 沿用声学检查及本地 ASR，再由 Gemini 在既有审批、预算和覆盖约束内抽检重点片段。完整转折装不下时保留证据不足结果。

## 本地 setup

1. 在仓库之外建立独立 Python 3.12 虚拟环境。以下为 Linux x86_64 的 CPU 组合。其他平台选择匹配的 PyTorch 与 torchaudio 版本。

   ```bash
   BENCH_DIR="$HOME/audio-noval-emotion"
   python3.12 -m venv "$BENCH_DIR/venv"
   . "$BENCH_DIR/venv/bin/activate"
   python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.7.1+cpu' 'torchaudio==2.7.1+cpu'
   python -m pip install 'funasr==1.3.1' 'numpy==1.26.4' 'soundfile==0.13.1' 'setuptools<81'
   python -m pip check
   ```

2. 确认[模型许可](https://huggingface.co/emotion2vec/emotion2vec_plus_base)后，从固定 revision 下载模型。权重、私人 WAV、特征缓存和凭据存放在 Git 之外。

   ```bash
   MODEL_DIR="$BENCH_DIR/base"
   MODEL_REV=b318240bfe67db81a8c572ecb37ce9c3759b81c9
   mkdir -p "$MODEL_DIR"
   for file in config.yaml configuration.json tokens.txt model.pt; do
     curl -fsSL "https://huggingface.co/emotion2vec/emotion2vec_plus_base/resolve/$MODEL_REV/$file" -o "$MODEL_DIR/$file" || break
   done
   printf '%s  %s\n' 60710b5aae1dbe69bdac8920028fb05882d4314fd09031922b4b61ee9e7aadbd "$MODEL_DIR/model.pt" | sha256sum --check
   python -m pip freeze > "$BENCH_DIR/dependencies.txt"
   ```

## 离线验证

将 SAMPLE_WAV 设为一段有权处理的录音尾部或短句。转成 16 kHz 单声道 WAV。阻止推理进程访问网络，再从本地绝对路径加载并验证输出。离线环境变量用于提示依赖库，仍需在断网环境中验收。

```bash
ffmpeg -v error -i "$SAMPLE_WAV" -ac 1 -ar 16000 -c:a pcm_s16le "$BENCH_DIR/smoke.wav"
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python - "$MODEL_DIR" "$BENCH_DIR/smoke.wav" <<'PY'
import sys
from pathlib import Path
import numpy as np
import torch
from funasr import AutoModel

model_dir, wav = [str(Path(s).resolve(strict=True)) for s in sys.argv[1:]]
torch.set_num_threads(4)
model = AutoModel(model=model_dir, device="cpu", ncpu=4,
                  disable_update=True, disable_pbar=True, trust_remote_code=False)
with torch.inference_mode():
    result, = model.generate(input=wav, granularity="utterance", extract_embedding=True)
features = np.asarray(result["feats"])
scores = np.asarray(result["scores"])
assert features.ndim == 1 and features.size and np.isfinite(features).all()
assert scores.size == len(result["labels"]) and scores.size and np.isfinite(scores).all()
print("CPU features:", features.shape, "labels:", scores.size)
PY
```

复跑同一 WAV，核对维度与数值稳定性。比较时记录模型 revision、音频哈希、CPU 线程数、热推理耗时和峰值 RSS，并按台词划分人工参考和留出集。保留误报、漏报和弃判。
