"""Microsoft -> Xbox Live -> Minecraft authentication chain."""
from __future__ import annotations

import hashlib
import threading
import time
import uuid as uuid_lib
from dataclasses import dataclass
from typing import Callable

import requests

from .config import (
    DEVICE_CODE_URL,
    DEVICE_TOKEN_URL,
    MC_LOGIN_URL,
    MC_PROFILE_URL,
    MS_SCOPE,
    XBL_URL,
    XSTS_URL,
)

_JSON_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}


class AuthError(Exception):
    """Human-readable authentication problem."""


class AuthCancelled(AuthError):
    """The user cancelled sign-in."""


@dataclass
class Account:
    username: str
    uuid: str
    access_token: str
    refresh_token: str
    expires_at: float
    kind: str = "microsoft"  # "microsoft" или "offline"

    def to_dict(self) -> dict:
        return {
            "username": self.username,
            "uuid": self.uuid,
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Account":
        return cls(
            username=str(data.get("username", "Игрок")),
            uuid=str(data.get("uuid", "")),
            access_token=str(data.get("access_token", "")),
            refresh_token=str(data.get("refresh_token", "")),
            expires_at=float(data.get("expires_at", 0)),
            kind=str(data.get("kind") or "microsoft"),
        )

    @property
    def valid(self) -> bool:
        return bool(self.access_token) and self.expires_at > time.time() + 120


def _error_text(response: requests.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:300]
    return str(data.get("error_description") or data.get("error") or data.get("message") or response.text[:300])


def request_device_code(client_id: str, mkt: str = "ru-RU") -> dict:
    """Step 1 of the OAuth device flow: ask Microsoft for a user code."""
    try:
        response = requests.post(
            DEVICE_CODE_URL,
            params={"mkt": mkt},
            data={"client_id": client_id, "scope": MS_SCOPE},
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось связаться с Microsoft: {exc}") from exc
    if not response.ok:
        raise AuthError(f"Microsoft отказал в запросе кода: {_error_text(response)}")
    data = response.json()
    if not data.get("device_code") or not data.get("user_code"):
        raise AuthError("Microsoft вернул пустой код подтверждения")
    return data


def poll_device_code(
    info: dict,
    client_id: str,
    cancel: threading.Event,
    status_cb: Callable[[str], None] | None = None,
) -> dict:
    """Poll the token endpoint until the user confirms sign-in in the browser."""
    deadline = time.time() + int(info.get("expires_in", 900) or 900)
    interval = max(1, int(info.get("interval", 5) or 5))
    form = {
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        "client_id": client_id,
        "device_code": info["device_code"],
    }

    def say(text: str) -> None:
        if status_cb:
            status_cb(text)

    while time.time() < deadline:
        if cancel.is_set():
            raise AuthCancelled()
        say("Ожидаем подтверждения в браузере...")
        # Interruptible sleep so cancelling is instant.
        until = time.time() + interval
        while time.time() < until:
            if cancel.is_set():
                raise AuthCancelled()
            time.sleep(0.2)

        try:
            response = requests.post(DEVICE_TOKEN_URL, data=form, timeout=25)
        except requests.RequestException as exc:
            say(f"Сеть недоступна, повторяем: {exc}")
            continue

        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.ok and data.get("access_token"):
            return data

        error = data.get("error", "")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        if error == "expired_token":
            raise AuthError("Код подтверждения устарел. Нажмите «Войти» ещё раз.")
        if error in ("authorization_declined", "access_denied"):
            raise AuthCancelled("Вход отменён в браузере.")
        raise AuthError(f"Не удалось войти: {_error_text(response)}")

    raise AuthError("Время подтверждения истекло. Попробуйте войти снова.")


def refresh_ms(refresh_token: str, client_id: str) -> dict:
    """Exchange a Microsoft refresh token for a fresh access token."""
    try:
        response = requests.post(
            DEVICE_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": refresh_token,
                "scope": MS_SCOPE,
            },
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось обновить сессию Microsoft: {exc}") from exc
    if not response.ok:
        text = _error_text(response)
        if "invalid_grant" in text.lower():
            raise AuthError("Сессия Microsoft истекла. Войдите в аккаунт заново.")
        raise AuthError(f"Не удалось обновить сессию Microsoft: {text}")
    data = response.json()
    if not data.get("access_token"):
        raise AuthError("Microsoft не вернул токен доступа")
    return data


def _xbl_auth(ms_token: str) -> tuple[str, str]:
    """Exchange a Microsoft token for an Xbox Live token and user hash."""
    last_error = "неизвестная ошибка"
    # OAuth 2.0 (v2 endpoint) tokens normally need the "d=" prefix, but some
    # accounts are the opposite, so try both.
    for ticket in (f"d={ms_token}", ms_token):
        payload = {
            "Properties": {
                "AuthMethod": "RPS",
                "SiteName": "user.auth.xboxlive.com",
                "RpsTicket": ticket,
            },
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
        }
        try:
            response = requests.post(XBL_URL, json=payload, headers=_JSON_HEADERS, timeout=25)
        except requests.RequestException as exc:
            raise AuthError(f"Не удалось связаться с Xbox Live: {exc}") from exc
        if response.ok:
            try:
                data = response.json()
                token = data["Token"]
                uhs = data["DisplayClaims"]["xui"][0]["uhs"]
                return token, uhs
            except (KeyError, IndexError, ValueError) as exc:
                raise AuthError("Xbox Live вернул повреждённый ответ") from exc
        last_error = _error_text(response)
    raise AuthError(f"Ошибка входа в Xbox Live: {last_error}")


def _xsts_auth(xbl_token: str) -> tuple[str, str]:
    """Exchange an Xbox Live token for an XSTS token for Minecraft services."""
    payload = {
        "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
        "RelyingParty": "rp://api.minecraftservices.com/",
        "TokenType": "JWT",
    }
    try:
        response = requests.post(XSTS_URL, json=payload, headers=_JSON_HEADERS, timeout=25)
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось связаться с XSTS: {exc}") from exc
    if response.ok:
        try:
            data = response.json()
            return data["Token"], data["DisplayClaims"]["xui"][0]["uhs"]
        except (KeyError, IndexError, ValueError) as exc:
            raise AuthError("XSTS вернул повреждённый ответ") from exc

    try:
        data = response.json()
    except ValueError:
        data = {}
    xerr = data.get("XErr")
    messages = {
        2148916233: "У этого Microsoft-аккаунта нет Xbox-профиля. Создайте его на xbox.com.",
        2148916235: "Xbox Live недоступна в вашем регионе.",
        2148916238: "Аккаунт принадлежит несовершеннолетнему — добавьте его в семейную группу Xbox.",
    }
    if xerr in messages:
        raise AuthError(messages[xerr])
    raise AuthError(f"Ошибка авторизации Xbox (код {xerr}): {_error_text(response)}")


def ms_to_minecraft(ms_token: str) -> dict:
    """Full exchange: Microsoft token -> Xbox -> Minecraft token + game profile."""
    xbl_token, _uhs = _xbl_auth(ms_token)
    xsts_token, uhs = _xsts_auth(xbl_token)

    try:
        response = requests.post(
            MC_LOGIN_URL,
            json={"identityToken": f"XBL3.0 x={uhs};{xsts_token}"},
            headers=_JSON_HEADERS,
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось войти в Minecraft: {exc}") from exc
    if not response.ok:
        raise AuthError(f"Не удалось войти в Minecraft: {_error_text(response)}")
    data = response.json()
    mc_token = data.get("access_token")
    if not mc_token:
        raise AuthError("Minecraft не вернул токен доступа")

    try:
        profile_response = requests.get(
            MC_PROFILE_URL,
            headers={"Authorization": f"Bearer {mc_token}"},
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось получить профиль игрока: {exc}") from exc
    if profile_response.status_code == 404:
        raise AuthError("У этого аккаунта нет Minecraft Java Edition")
    if not profile_response.ok:
        raise AuthError(f"Не удалось получить профиль игрока: {_error_text(profile_response)}")
    profile = profile_response.json()
    uuid = str(profile.get("id", ""))
    if len(uuid) == 32:
        uuid = f"{uuid[:8]}-{uuid[8:12]}-{uuid[12:16]}-{uuid[16:20]}-{uuid[20:]}"
    return {
        "username": str(profile.get("name", "Игрок")),
        "uuid": uuid,
        "access_token": mc_token,
        "expires_at": time.time() + int(data.get("expires_in", 86400) or 86400),
    }


def build_account(ms_tokens: dict, client_id: str) -> Account:
    """Turn a successful Microsoft token response into a saved account."""
    mc = ms_to_minecraft(ms_tokens["access_token"])
    return Account(
        username=mc["username"],
        uuid=mc["uuid"],
        access_token=mc["access_token"],
        refresh_token=str(ms_tokens.get("refresh_token", "")),
        expires_at=mc["expires_at"],
    )


def restore_account(saved: dict, client_id: str) -> Account:
    """Load a saved account, refreshing the Minecraft token if necessary."""
    account = Account.from_dict(saved)
    if account.valid:
        return account
    if account.kind == "elyby":
        return elyby_refresh(account)
    if not account.refresh_token:
        raise AuthError("Сохранённая сессия не содержит токен обновления")
    ms = refresh_ms(account.refresh_token, client_id)
    mc = ms_to_minecraft(ms["access_token"])
    return Account(
        username=mc["username"],
        uuid=mc["uuid"],
        access_token=mc["access_token"],
        refresh_token=str(ms.get("refresh_token") or account.refresh_token),
        expires_at=mc["expires_at"],
    )


ELY_AUTH_URL = "https://authserver.ely.by/auth/authenticate"
ELY_REFRESH_URL = "https://authserver.ely.by/auth/refresh"
ELY_SKINS_URL = "https://skinsystem.ely.by"


def _format_uuid(value: str) -> str:
    value = str(value or "").replace("-", "")
    if len(value) != 32:
        return value
    return f"{value[:8]}-{value[8:12]}-{value[12:16]}-{value[16:20]}-{value[20:]}"


def _elyby_error(response: requests.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    message = str(data.get("errorMessage") or data.get("error") or "неизвестная ошибка")
    if "two factor" in message.lower():
        return "Аккаунт защищён двухфакторной авторизацией: укажите код из приложения."
    if "invalid credentials" in message.lower():
        return "Неверная почта или пароль Ely.by."
    return message


def elyby_login(email: str, password: str, totp: str = "") -> Account:
    """Sign in to Ely.by with an email (or nickname) and password."""
    email = str(email).strip()
    if not email or not password:
        raise AuthError("Введите почту и пароль Ely.by")
    secret = password + (f":{totp.strip()}" if totp.strip() else "")
    client_token = uuid_lib.uuid4().hex
    try:
        response = requests.post(
            ELY_AUTH_URL,
            json={
                "username": email,
                "password": secret,
                "clientToken": client_token,
                "requestUser": True,
            },
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось связаться с Ely.by: {exc}") from exc
    if response.status_code == 401:
        raise AuthError(_elyby_error(response))
    if not response.ok:
        raise AuthError(f"Ely.by отклонил вход: {_elyby_error(response)}")
    data = response.json()
    profile = data.get("selectedProfile") or {}
    if not data.get("accessToken") or not profile.get("name"):
        raise AuthError("Ely.by не вернул профиль игрока")
    return Account(
        username=str(profile["name"]),
        uuid=_format_uuid(str(profile.get("id", ""))),
        access_token=str(data["accessToken"]),
        refresh_token=client_token,  # for Ely.by this stores clientToken
        expires_at=time.time() + 12 * 3600,
        kind="elyby",
    )


def elyby_refresh(account: Account) -> Account:
    """Renew an Ely.by access token using the saved client token."""
    try:
        response = requests.post(
            ELY_REFRESH_URL,
            json={
                "accessToken": account.access_token,
                "clientToken": account.refresh_token,
                "requestUser": True,
            },
            timeout=25,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Не удалось связаться с Ely.by: {exc}") from exc
    if not response.ok:
        raise AuthError("Сессия Ely.by истекла. Войдите в Ely.by заново.")
    data = response.json()
    profile = data.get("selectedProfile") or {}
    if not data.get("accessToken"):
        raise AuthError("Ely.by не вернул новый токен")
    return Account(
        username=str(profile.get("name") or account.username),
        uuid=_format_uuid(str(profile.get("id") or account.uuid)),
        access_token=str(data["accessToken"]),
        refresh_token=str(data.get("clientToken") or account.refresh_token),
        expires_at=time.time() + 12 * 3600,
        kind="elyby",
    )


def elyby_skin(username: str) -> bytes | None:
    """Fetch a player's current skin texture from the Ely.by skin system."""
    name = str(username).strip()
    if not name:
        return None
    try:
        response = requests.get(f"{ELY_SKINS_URL}/skins/{name}.png", timeout=20)
    except requests.RequestException:
        return None
    if response.ok and response.content.startswith(b"\x89PNG"):
        return response.content
    return None


def offline_account(username: str) -> Account:
    """Create a local account with an arbitrary nickname, no Microsoft login."""
    name = str(username).strip()
    if not name:
        raise AuthError("Введите ник игрока")
    if len(name) > 16:
        raise AuthError("Ник игрока не может быть длиннее 16 символов")

    digest = bytearray(hashlib.md5(f"OfflinePlayer:{name}".encode("utf-8")).digest())
    digest[6] = (digest[6] & 0x0F) | 0x30  # version 3 (UUID v3)
    digest[8] = (digest[8] & 0x3F) | 0x80  # variant
    uuid = str(uuid_lib.UUID(bytes=bytes(digest)))

    return Account(
        username=name,
        uuid=uuid,
        access_token=uuid.replace("-", ""),
        refresh_token="",
        expires_at=time.time() + 10 * 365 * 24 * 3600,
        kind="offline",
    )
