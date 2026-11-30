"""Application preferences and explicit Keychain secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import uuid
from filelock import FileLock

from .exceptions import InterviewError, ValidationError
from .services import CloudService, ConnectionRequiredError, CredentialRejectedError

DEFAULTS = {
    "theme": "light",
    "endpoint": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "asr_model": "",
    "vad_model": "",
    "microphone_id": "",
    "listening_mode": "headphones",
    "live_suggestions": False,
    "coverage_reminders": False,
    "time_reminders": False,
}


def app_root() -> Path:
    return Path(
        os.environ.get("IRIS_INTERVIEW_DATA_DIR", "~/Library/Application Support/Iris-interview")
    ).expanduser()


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Preferences:
    def __init__(self, root: Path | None = None, *, vault=None, service_factory=None):
        self.vault = vault if vault is not None else _SystemVault()
        self.service_factory = service_factory or CloudService
        self.root = root or app_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "preferences.json"
        self.lock = FileLock(str(self.root / "preferences.lock"))

    def load(self) -> dict:
        with self.lock:
            value = json.loads(self.path.read_text()) if self.path.exists() else {}
            return {**DEFAULTS, **value}

    def update(self, **values) -> dict:
        if any(name not in DEFAULTS for name in values):
            raise ValidationError('仅允许已声明的偏好字段；密钥只能保存到钥匙串。')
        if any(type(value) is not type(DEFAULTS[name]) for name, value in values.items()):
            raise ValidationError('设置值格式无效。')
        if 'endpoint' in values:
            CloudService({'endpoint': values['endpoint']}, '')
        with self.lock:
            current = json.loads(self.path.read_text()) if self.path.exists() else {}
            if 'endpoint' in values and values['endpoint'] != current.get('endpoint', DEFAULTS['endpoint']):
                current.setdefault('connection', {'endpoint': current.get('endpoint', DEFAULTS['endpoint']),
                                                  'account': 'cloud-api', 'state': 'ready'})
            current.update(values)
            atomic_json(self.path, current)
            return {**DEFAULTS, **current}

    def _credentials(self):
        settings = self.load()
        profile = settings.get('connection', {})
        # Existing installations use one legacy Keychain account. Bind its original
        # endpoint before any settings change; never forward it to a different host.
        endpoint = settings['endpoint'].rstrip('/')
        if profile and profile['endpoint'] != endpoint:
            return settings, 'missing', ''
        if profile.get('state') == 'rejected':
            return settings, 'rejected', ''
        key = self.vault.get(profile.get('account', 'cloud-api')) or ''
        return settings, 'ready' if key else 'missing', key

    def connection_status(self) -> str:
        """Local-only check on explicit model use, never a per-interview network probe."""
        with self.lock:
            return self._credentials()[1]

    def cloud_service(self) -> CloudService:
        with self.lock:
            settings, state, key = self._credentials()
        if state == 'missing':
            raise ConnectionRequiredError('尚未连接模型。')
        if state == 'rejected':
            raise CredentialRejectedError('服务已拒绝此密钥，请在连接设置中更新。')
        account = settings.get('connection', {}).get('account', 'cloud-api')
        endpoint = settings['endpoint'].rstrip('/')

        def rejected():
            with self.lock:
                current = self.load()
                active = current.get('connection', {})
                if (current['endpoint'].rstrip('/') == endpoint and active.get('account', 'cloud-api') == account
                        and self.vault.get(account) == key):
                    self._store_connection({'endpoint': endpoint, 'account': account, 'state': 'rejected'})

        return self.service_factory(settings, key, on_rejected=rejected)

    def _store_connection(self, profile, **values):
        current = json.loads(self.path.read_text()) if self.path.exists() else {}
        current.update(values, connection=profile)
        atomic_json(self.path, current)

    def connect(self, endpoint: str, model: str, key: str = '') -> None:
        """Verify before committing. Failure leaves last usable profile untouched.

        A blank key may reuse an existing credential only for its bound endpoint.
        Uses a fresh Keychain entry then atomically switches the preference pointer.
        """
        endpoint, model, key = endpoint.strip().rstrip('/'), model.strip(), key.strip()
        with self.lock:
            before = self.load()
            previous = before.get('connection', {})
            old_account = previous.get('account', 'cloud-api')
            if not key:
                if endpoint != previous.get('endpoint', before['endpoint'].rstrip('/')):
                    raise ValidationError('更换接口地址时须输入对应的密钥。')
                key = self.vault.get(old_account) or ''
        if not key:
            raise ConnectionRequiredError('请输入 API 密钥。')
        self.service_factory({'endpoint': endpoint, 'model': model}, key).probe()
        with self.lock:
            current = self.load()
            if any(current.get(k) != before.get(k) for k in ('connection', 'endpoint', 'model')):
                raise ValidationError('连接配置已改变，请重试。')
            account = 'connection-' + uuid.uuid4().hex
            self.vault.set(account, key)
            try:
                self._store_connection({'state': 'ready', 'endpoint': endpoint, 'account': account},
                                       endpoint=endpoint, model=model)
            except Exception:
                self.vault.remove(account)
                raise
            if previous and old_account != 'cloud-api':
                # A failed cleanup cannot invalidate a successfully committed profile.
                try:
                    self.vault.remove(old_account)
                except InterviewError:
                    pass


class _SystemVault:
    def get(self, account):
        import keyring
        try:
            return keyring.get_password('Iris-interview', account)
        except keyring.errors.KeyringError:
            raise InterviewError('无法读取钥匙串，请解锁后重试；连接配置未删除。') from None

    def set(self, account, value):
        import keyring
        try:
            keyring.set_password('Iris-interview', account, value)
        except keyring.errors.KeyringError:
            raise InterviewError('无法将密钥保存至钥匙串，旧连接未改变。') from None

    def remove(self, account):
        import keyring
        try:
            keyring.delete_password('Iris-interview', account)
        except keyring.errors.KeyringError:
            raise InterviewError('无法清理闲置的钥匙串条目。') from None


def get_api_key() -> str:
    import keyring

    return keyring.get_password("Iris-interview", "cloud-api") or ""


def set_api_key(value: str) -> None:
    import keyring

    if value:
        keyring.set_password("Iris-interview", "cloud-api", value)
    elif keyring.get_password("Iris-interview", "cloud-api"):
        keyring.delete_password("Iris-interview", "cloud-api")
