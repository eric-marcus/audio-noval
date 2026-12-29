"""Immutable voice-lock shards: load names for matching, details only by role."""
import json
import copy
from collections.abc import Mapping

from pipeline_contract import local_path, sha256, validate_schema, write_json


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def create_catalog(project, voices, aliases):
    for voice in voices.values():
        validate_schema(voice, "voice-lock")
        from voice_stages import validate_lock
        validate_lock(project, voice)
        if not voice["id"].strip():
            raise ValueError("voice catalog requires nonblank manually selected IDs")
    for alias, name in aliases.items():
        if name not in voices or (alias in voices and alias != name):
            raise ValueError(f"ambiguous or unknown voice alias: {alias}")
    digest = sha256(encode({"voices": voices, "aliases": aliases}))
    folder = project.output / "preproduction" / "voice-locks" / digest
    index = {"schema_version": "1.0", "project_id": project.id, "voices": {}, "aliases": aliases}
    for name, voice in voices.items():
        path = folder / (sha256(name.encode()) + ".json")
        data = encode(voice)
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"voice lock shard was modified: {name}")
        if not path.exists():
            write_json(path, voice)
        index["voices"][name] = {"path": path.relative_to(project.root).as_posix(), "sha256": sha256(data)}
    validate_schema(index, "voice-catalog")
    path = folder / "index.json"
    if path.exists() and path.read_bytes() != encode(index):
        raise ValueError("voice catalog index was modified")
    if not path.exists():
        write_json(path, index)
    return {"path": path.relative_to(project.root).as_posix(), "sha256": sha256(path.read_bytes())}


class VoiceCatalog(Mapping):
    """Membership and iteration access names only; get/item loads one shard."""
    def __init__(self, project, reference):
        self.project = project
        path = local_path(project.root, reference["path"])
        raw = path.read_bytes()
        if sha256(raw) != reference["sha256"]:
            raise ValueError("voice catalog index differs from approved SHA")
        self.index = json.loads(raw)
        validate_schema(self.index, "voice-catalog")
        if self.index["project_id"] != project.id:
            raise ValueError("voice catalog belongs to another project")
        self.loaded = {}

    def __len__(self):
        return len(self.index["voices"])

    def __iter__(self):
        return iter(self.index["voices"])

    def __contains__(self, key):
        return key in self.index["voices"]

    def __getitem__(self, key):
        reference = self.index["voices"][key]
        path = local_path(self.project.root, reference["path"])
        raw = path.read_bytes()
        if sha256(raw) != reference["sha256"]:
            raise ValueError(f"voice lock differs from approved SHA: {key}")
        if key not in self.loaded:
            voice = json.loads(raw)
            validate_schema(voice, "voice-lock")
            if not voice["id"].strip():
                raise ValueError(f"invalid locked voice: {key}")
            self.loaded[key] = voice
        from voice_stages import validate_lock
        validate_lock(self.project,self.loaded[key])
        return copy.deepcopy(self.loaded[key])

    @property
    def aliases(self):
        return self.index["aliases"]
