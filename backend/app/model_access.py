"""Shared gates for the single, protected Tongji deployment."""

import os
import re
from collections.abc import Callable
from unicodedata import normalize

from app.config import GoalProvider, Settings
from app.goal_provider import ProviderFailure
from app.writes import fingerprint

_PRIVATE = re.compile(
    # Match common host suffixes without treating Python attributes or // as URLs.
    r"@|://|www\.|(?:\?|&)[\w-]+=|"
    r"[a-z0-9-]{1,63}\.(?:com|net|org|cn|edu|gov|dev|ai|app|xyz|test|invalid|"
    r"co|ly|cc|me|biz|top|site|link|online|io(?!\.[a-z])|info(?!\s*\())(?![a-z0-9_-])|"
    # Absolute home directories can expose the login name. Keep data/home/ and ./Users/ relative.
    r"[a-z]:[\\/]+(?:users|用户|documents and settings)[\\/]|"
    r"(?<![a-z0-9_./\\-])/(?:users|home)/|"
    r"姓名|我叫|学号|工号|身份证|证件号|护照号|银行卡号|[账帐][号户]|用户(?:名|ID|编号)|"
    r"住址|我住在|(?:家庭|居住|通讯|联系|收货|邮寄)地址|邮箱|电邮|手机号码?|电话|微信|QQ号|联系方式|"
    r"(?:\d[\s().-]*){7,}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|"
    # Require an assigned value for labels that can also be ordinary column names.
    r"(?<![a-z0-9])(?:地址|QQ|uid|pwd|username|(?:user|student|employee|account|session|open)[_ -]?id)"
    r"['\"]?\s*(?:[:是为]|=(?!=))|"
    r"密码|密钥|秘钥|私钥|口令|令牌|验证码|"
    r"(?:token|secret|password|passwd|(?:api|access|secret)[_. -]?key(?:[_ -]?id)?|bearer|authorization|cookie)"
    r"(?![a-z0-9_])|(?<![a-z0-9])sk[-_][\w-]+",
    re.IGNORECASE,
)


def private(text: str) -> bool:
    return bool(_PRIVATE.search(normalize("NFKC", text)))


def credential_mark(settings: Settings) -> str | None:
    """Opaque local file identity for rotation handoff. Never hash or expose the credential."""
    if settings.environment != "demo":
        return None
    path = settings.directory / "tongji_api_key"
    try:
        stat = path.stat(follow_symlinks=False)
        if path.is_symlink() or not path.is_file() or not 16 <= stat.st_size <= 4096:
            return None
        return fingerprint([stat.st_dev, stat.st_ino, stat.st_mtime_ns])
    except OSError:
        return None


def key_loader(
    settings: Settings, config: GoalProvider | None, flag: str
) -> Callable[[], str] | None:
    # The Web process and worker have separate opt-ins. Test and dev never read credentials.
    if settings.environment != "demo" or os.getenv(flag) != "1" or not config:
        return None
    filename = "tongji_api_key"
    key_file = settings.directory / filename

    def load_key() -> str:
        try:
            if (
                os.getenv(flag) != "1"
                or settings.goal_provider() != config
                or key_file.is_symlink()
                or key_file.stat().st_size > 4096
            ):
                raise ProviderFailure("AI_NOT_SENT")
            value = settings.secret(filename)
            if not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", value):
                raise ProviderFailure("AI_NOT_SENT")
            return value
        except (OSError, ValueError):
            raise ProviderFailure("AI_NOT_SENT") from None

    try:
        load_key()
    except ProviderFailure:
        return None
    return load_key
