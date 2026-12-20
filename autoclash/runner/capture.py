import json
import re
from datetime import datetime
from pathlib import Path

import cv2


_SAFE_PART = re.compile(r'[^A-Za-z0-9_-]+')
_DEDUP_STATES = frozenset({'SEARCHING', 'UNKNOWN'})


def read_manifest(folder):
    try:
        with (folder / 'manifest.jsonl').open(encoding='utf-8') as manifest:
            for line in manifest:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get('file'), str):
                    yield entry
    except (OSError, UnicodeError):
        return


def _slug(value, fallback='item'):
    cleaned = _SAFE_PART.sub('_', str(value or '')).strip('_')
    return cleaned[:32] or fallback


def _json_safe(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


class CaptureRecorder:
    """Save workflow screenshots and manifest entries to a run capture directory."""

    def __init__(self, directory, *, errors_only=False):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.errors_only = errors_only
        self.index = 0
        self._last_key = None

    def save(self, frame, *, account=None, task=None, phase=None, state='FRAME', details=None):
        if frame is None or (self.errors_only and state != 'ERROR'):
            return None
        state_name = str(state or 'FRAME')
        dedup_key = (account, task, phase, state_name)
        if state_name in _DEDUP_STATES and dedup_key == self._last_key:
            return None
        self._last_key = dedup_key
        self.index += 1
        parts = [f'{self.index:04d}']
        if task:
            parts.append(_slug(task, 'task'))
        if phase and str(phase).upper() != state_name.upper():
            parts.append(_slug(phase, 'phase'))
        parts.append(_slug(state_name, 'frame'))
        filename = '_'.join(parts) + '.png'
        path = self.directory / filename
        if not cv2.imwrite(str(path), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            return None
        entry = {
            'seq': self.index,
            'file': filename,
            'time': datetime.now().isoformat(timespec='seconds'),
            'account': account,
            'task': task,
            'phase': phase,
            'state': state_name,
        }
        if details:
            entry['details'] = _json_safe(details)
        with (self.directory / 'manifest.jsonl').open('a', encoding='utf-8') as manifest:
            manifest.write(json.dumps(entry, ensure_ascii=False) + '\n')
        return filename

    def screen_recorder(self, *, account=None, task=None):
        if self.errors_only:
            return None

        def record(screen, frame):
            state = screen.get('state', 'SCREEN') if isinstance(screen, dict) else 'SCREEN'
            details = {k: v for k, v in screen.items() if k != 'accounts'} if isinstance(screen, dict) else None
            if isinstance(screen, dict) and 'accounts' in screen:
                details['account_count'] = len(screen['accounts'])
            self.save(frame, account=account, task=task, state=state, details=details)

        return record

    def opponent_recorder(self, *, account=None, task='home'):
        if self.errors_only:
            return None

        def record(phase, observation, frame):
            state = observation.get('state', phase) if isinstance(observation, dict) else phase
            self.save(frame, account=account, task=task, phase=phase, state=state, details=observation)

        return record
