import base64, hashlib, hmac, secrets, time
import jwt
from cryptography.fernet import Fernet
from .config import settings

_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest()))


def encrypt(text: str) -> str:
    return _fernet.encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    return _fernet.decrypt(text.encode()).decode()


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${h}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$")
    except ValueError:
        return False
    cand = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return hmac.compare_digest(cand, h)


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def new_token(prefix: str) -> str:
    return f"{prefix}{secrets.token_urlsafe(32)}"


def make_jwt(payload: dict, minutes: int) -> str:
    return jwt.encode({**payload, "exp": int(time.time()) + minutes * 60}, settings.secret_key, "HS256")


def read_jwt(token: str) -> dict:
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])


def sign_webhook(secret: str, body: str, ts: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()
