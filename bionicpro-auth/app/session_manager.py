import secrets
import time
import httpx
from typing import Dict, Any, Optional
from fastapi import Response, Request, HTTPException, status
from app.config import settings
from app.redis_client import redis_client
from app.keycloak_client import keycloak_client


class SessionManager:
    """
    Менеджер сессий.
    Создает, валидирует, обновляет и удаляет сессии.
    Реализует ротацию session ID для защиты от session fixation attack.
    """

    COOKIE_NAME = "bionicpro_session"

    def create_session(
        self,
        response: Response,
        access_token: str,
        refresh_token: str,
        user_info: Dict[str, Any]
    ) -> str:
        """
        Создает новую сессию и устанавливает HTTP-only Secure cookie.

        Args:
            response: FastAPI Response для установки cookie
            access_token: Access token от Keycloak
            refresh_token: Refresh token от Keycloak
            user_info: Информация о пользователе

        Returns:
            session_id: Созданный идентификатор сессии
        """
        session_id = self._generate_session_id()

        session_data = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user_info": user_info,
            "created_at": int(time.time()),
            "last_rotated": int(time.time())
        }

        # Сохраняем в Redis
        redis_client.set_session(
            session_id=session_id,
            data=session_data,
            ttl=settings.session_max_age
        )

        # Устанавливаем HTTP-only Secure cookie
        response.set_cookie(
            key=self.COOKIE_NAME,
            value=session_id,
            max_age=settings.session_max_age,
            httponly=True,  # Защита от XSS
            secure=settings.secure_cookies,  # HTTPS only в production
            samesite="lax",  # Защита от CSRF
            path="/"
        )

        return session_id

    def get_session(self, request: Request) -> Optional[Dict[str, Any]]:
        """
        Получает данные сессии из cookie.

        Args:
            request: FastAPI Request

        Returns:
            Данные сессии или None если сессия не найдена
        """
        session_id = request.cookies.get(self.COOKIE_NAME)
        if not session_id:
            return None

        return redis_client.get_session(session_id)

    def delete_session(self, request: Request, response: Response) -> None:
        """
        Удаляет сессию и cookie.

        Args:
            request: FastAPI Request
            response: FastAPI Response
        """
        session_id = request.cookies.get(self.COOKIE_NAME)
        if session_id:
            redis_client.delete_session(session_id)

        # Удаляем cookie
        response.delete_cookie(
            key=self.COOKIE_NAME,
            path="/"
        )

    def rotate_session(
        self,
        request: Request,
        response: Response,
        old_session_data: Dict[str, Any]
    ) -> str:
        """
        Ротация session ID для защиты от session fixation attack.
        Создает новый session_id, переносит данные, удаляет старую сессию.

        Вызывается при каждом запросе к защищенному ресурсу после проверки сессии.

        Args:
            request: FastAPI Request
            response: FastAPI Response
            old_session_data: Данные текущей сессии

        Returns:
            new_session_id: Новый идентификатор сессии
        """
        # Удаляем старую сессию
        old_session_id = request.cookies.get(self.COOKIE_NAME)
        if old_session_id:
            redis_client.delete_session(old_session_id)

        # Создаем новую сессию с теми же данными
        new_session_id = self._generate_session_id()

        # Обновляем метку ротации
        old_session_data["last_rotated"] = int(time.time())

        redis_client.set_session(
            session_id=new_session_id,
            data=old_session_data,
            ttl=settings.session_max_age
        )

        # Устанавливаем новую cookie
        response.set_cookie(
            key=self.COOKIE_NAME,
            value=new_session_id,
            max_age=settings.session_max_age,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            path="/"
        )

        return new_session_id

    async def ensure_valid_access_token(
        self,
        session_data: Dict[str, Any]
    ) -> str:
        """
        Проверяет валидность access_token.
        Если истек - автоматически обновляет через refresh_token.

        Args:
            session_data: Данные сессии

        Returns:
            Валидный access_token

        Raises:
            HTTPException: Если не удалось обновить токен
        """
        access_token = session_data.get("access_token")

        # Проверяем, нужно ли обновить токен
        # Простая проверка: пробуем получить user info
        try:
            await keycloak_client.get_user_info(access_token)
            return access_token
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                # Access token истек, обновляем
                return await self._refresh_tokens(session_data)
            raise

    async def _refresh_tokens(self, session_data: Dict[str, Any]) -> str:
        """
        Обновляет access и refresh токены.

        Args:
            session_data: Данные сессии с refresh_token

        Returns:
            Новый access_token

        Raises:
            HTTPException: Если refresh_token невалиден
        """
        refresh_token = session_data.get("refresh_token")

        try:
            tokens = await keycloak_client.refresh_access_token(refresh_token)

            # Обновляем токены в session_data
            session_data["access_token"] = tokens["access_token"]
            session_data["refresh_token"] = tokens["refresh_token"]

            return tokens["access_token"]

        except httpx.HTTPStatusError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token expired or invalid"
            )

    def _generate_session_id(self) -> str:
        """
        Генерирует криптографически безопасный session ID.

        Returns:
            Случайный session ID (hex строка)
        """
        return secrets.token_hex(32)


# Singleton instance
session_manager = SessionManager()
