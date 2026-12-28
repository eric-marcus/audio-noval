"""Local compatibility helper. Inventory only, never extract or run archive members."""
import argparse
import json
import re
from zipfile import ZipFile

parser = argparse.ArgumentParser()
parser.add_argument("zip")
parser.add_argument("--match", default=".")
parser.add_argument("--limit", type=int, default=40)
args = parser.parse_args()
try:
    pattern = re.compile(args.match, re.I)
    with ZipFile(args.zip) as archive:
        files = [x for x in archive.infolist() if not x.is_dir()]
except (OSError, re.error) as exc:
    parser.error(str(exc))
hits = [x for x in files if pattern.search(x.filename)]
shown = hits[:max(0, min(args.limit, 100))]
print(json.dumps(dict(files=len(files), bytes=sum(x.file_size for x in files),
                      matches=len(hits), matched_bytes=sum(x.file_size for x in hits),
                      truncated=len(shown) < len(hits),
                      entries=[dict(name=x.filename[:300], bytes=x.file_size,
                                    index=x.header_offset) for x in shown]), ensure_ascii=False))
