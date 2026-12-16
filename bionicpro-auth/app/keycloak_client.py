import httpx
from typing import Dict, Any, Optional
from jose import jwt
from app.config import settings


class KeycloakClient:
    """
    Клиент для взаимодействия с Keycloak.
    Обмен authorization code на токены, refresh токенов, получение user info.
    """

    def __init__(self):
        self.server_url = settings.keycloak_server_url
        self.realm = settings.keycloak_realm
        self.client_id = settings.keycloak_client_id

        self.token_endpoint = (
            f"{self.server_url}/realms/{self.realm}/protocol/openid-connect/token"
        )
        self.userinfo_endpoint = (
            f"{self.server_url}/realms/{self.realm}/protocol/openid-connect/userinfo"
        )
        self.logout_endpoint = (
            f"{self.server_url}/realms/{self.realm}/protocol/openid-connect/logout"
        )

    async def exchange_code_for_tokens(
        self,
        code: str,
        code_verifier: str,
        redirect_uri: str
    ) -> Dict[str, Any]:
        """
        Обменивает authorization code на access и refresh токены.
        PKCE: передает code_verifier для проверки.

        Args:
            code: Authorization code от Keycloak
            code_verifier: PKCE code verifier
            redirect_uri: Redirect URI, использованный при получении code

        Returns:
            Dict с access_token, refresh_token, expires_in и другими данными

        Raises:
            httpx.HTTPStatusError: Если Keycloak вернул ошибку
        """
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self.client_id,
                    "code_verifier": code_verifier,  # PKCE
                    "scope": "openid profile email",  # Важно для получения user info
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
            response.raise_for_status()
            return response.json()

    async def refresh_access_token(self, refresh_token: str) -> Dict[str, Any]:
        """
        Обновляет access_token используя refresh_token.

        Args:
            refresh_token: Refresh token

        Returns:
            Dict с новым access_token, refresh_token, expires_in

        Raises:
            httpx.HTTPStatusError: Если refresh token невалиден или истек
        """
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_endpoint,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": self.client_id,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
            response.raise_for_status()
            return response.json()

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """
        Получает информацию о пользователе из access_token (JWT).
        Декодирует токен без верификации подписи для получения claims.

        Args:
            access_token: Access token (JWT)

        Returns:
            Dict с user info (sub, email, preferred_username и т.д.)
        """
        # Декодируем JWT без верификации подписи
        decoded = jwt.get_unverified_claims(access_token)

        # Извлекаем основные поля
        user_info = {
            "sub": decoded.get("sub"),
            "email": decoded.get("email"),
            "preferred_username": decoded.get("preferred_username"),
            "name": decoded.get("name"),
            "given_name": decoded.get("given_name"),
            "family_name": decoded.get("family_name"),
        }

        # Убираем None значения
        return {k: v for k, v in user_info.items() if v is not None}

    async def logout(self, refresh_token: str) -> None:
        """
        Logout из Keycloak (инвалидирует refresh token).

        Args:
            refresh_token: Refresh token для инвалидации
        """
        async with httpx.AsyncClient() as client:
            await client.post(
                self.logout_endpoint,
                data={
                    "client_id": self.client_id,
                    "refresh_token": refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )


# Singleton instance
keycloak_client = KeycloakClient()
