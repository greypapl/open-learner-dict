"""Validate the optional pronunciation bundle shared by MDX and Anki."""

import json
import re
from collections import defaultdict


ACCENTS = ('us', 'uk')
MANIFEST_NAME = 'audio-manifest.json'
MDD_NAME = 'open-learner-dict.mdd'
RESOURCE = re.compile(r'(us|uk)/[a-z0-9%._-]+\.mp3\Z')
RECORD_ID = re.compile(r'(?:w\d{6}(?:\.\d+)?|ph_[a-z0-9_-]+)\Z')


def mdd_key(resource):
    return '\\' + resource.replace('/', '\\')


def media_name(resource):
    return 'open-learner-dict-' + resource.replace('/', '-')


def load_audio(path, version, *, mdd=False):
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if manifest.get('format') != 1 or manifest.get('release') != version:
        raise ValueError(f'{path}: 音频清单格式或发布版本不匹配')
    audio = defaultdict(dict)
    for row in manifest['clips']:
        accent, resource, ids = row['accent'], row['resource'], row['ids']
        if (accent not in ACCENTS or not RESOURCE.fullmatch(resource)
                or resource.split('/')[0] != accent or not ids):
            raise ValueError(f'{path}: 无效的资源记录 {row!r}')
        for record_id in ids:
            if not RECORD_ID.fullmatch(record_id) or accent in audio[record_id]:
                raise ValueError(f'{path}: 无效或重复的音频目标 {record_id!r} ({accent})')
            audio[record_id][accent] = resource
    resources = {resource for clips in audio.values() for resource in clips.values()}
    if not resources:
        raise ValueError(f'{path}: 音频清单没有可用片段')
    if mdd:
        from mdict_utils.base.readmdict import MDD

        keys = set(MDD(str(path.with_name(MDD_NAME))).keys())
        missing = {mdd_key(resource).encode('utf-8') for resource in resources} - keys
    else:
        missing = {name for resource in resources if not (name := path.parent / media_name(resource)).is_file()
                   or name.stat().st_size == 0}
    if missing:
        raise ValueError(f'{path}: 缺少 {len(missing)} 个音频资源，例如 {min(missing)!r}')
    return dict(audio)
