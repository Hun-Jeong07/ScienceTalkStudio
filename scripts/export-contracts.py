"""Export the actual FastAPI contract without starting workers or using Firebase."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def contract():
    with tempfile.TemporaryDirectory(prefix='sciencetalk-contract-') as temporary:
        os.environ.update(AUTH_MODE='mock',ASR_MODE='mock',APP_ENV='test',LOCAL_DATA_DIR=temporary,ACCESS_AUDIT_ENABLED='false')
        sys.path.insert(0,str(ROOT/'backend'))
        from app.config import Settings
        from app.main import create_app
        app=create_app(Settings(_env_file=None,auth_mode='mock',asr_mode='mock',app_env='test',local_data_dir=Path(temporary)))
        return app.openapi()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    options=parser.parse_args()
    value=contract();text=json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
    destination=ROOT/'docs'/'api-schema.json'
    if options.check:
        if not destination.is_file() or destination.read_text(encoding='utf-8')!=text:
            raise SystemExit('API contract differs. Run python scripts/export-contracts.py and review the diff.')
    else: destination.write_text(text,encoding='utf-8')
    print(f"API contract {'verified' if options.check else 'exported'}: {len(value['paths'])} paths, version {value['info']['version']}; no workers or external calls")


if __name__=='__main__': main()
