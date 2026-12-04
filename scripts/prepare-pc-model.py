"""Explicit one-time model download. Does not open or accept audio files."""
import argparse
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--model', type=Path, required=True)
options = parser.parse_args()
files = ['config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt']
if all((options.model / name).is_file() for name in files):
    print('Existing local model is ready; no download needed.')
else:
    os.environ.update(HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    from huggingface_hub import snapshot_download
    snapshot_download('Systran/faster-whisper-small', local_dir=str(options.model), allow_patterns=files)
    print('Local model downloaded. No audio was read or transmitted.')
