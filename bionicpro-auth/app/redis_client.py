import json
import redis
from typing import Optional, Dict, Any
from app.config import settings


class RedisClient:
    """
    Клиент для работы с Redis.
    Хранит сессии, access_token и refresh_token.
    """

    def __init__(self):
        self.client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password,
            decode_responses=True
        )

    def set_session(self, session_id: str, data: Dict[str, Any], ttl: int) -> None:
        """
        Сохраняет данные сессии в Redis.

        Args:
            session_id: Уникальный идентификатор сессии
            data: Данные для сохранения (access_token, refresh_token, user_info)
            ttl: Время жизни в секундах
        """
        key = f"session:{session_id}"
        self.client.setex(key, ttl, json.dumps(data))

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Получает данные сессии из Redis.

        Args:
            session_id: Идентификатор сессии

        Returns:
            Данные сессии или None если сессия не найдена/истекла
        """
        key = f"session:{session_id}"
        data = self.client.get(key)
        if data:
            return json.loads(data)
        return None

    def delete_session(self, session_id: str) -> None:
        """
        Удаляет сессию из Redis.

        Args:
            session_id: Идентификатор сессии
        """
        key = f"session:{session_id}"
        self.client.delete(key)

    def update_session(self, session_id: str, data: Dict[str, Any], ttl: int) -> None:
        """
        Обновляет данные сессии (например, новые токены после refresh).

        Args:
            session_id: Идентификатор сессии
            data: Обновленные данные
            ttl: Новое время жизни
        """
        self.set_session(session_id, data, ttl)

    def extend_session_ttl(self, session_id: str, ttl: int) -> bool:
        """
        Продлевает время жизни сессии.

        Args:
            session_id: Идентификатор сессии
            ttl: Новое время жизни в секундах

        Returns:
            True если успешно, False если сессия не существует
        """
        key = f"session:{session_id}"
        return bool(self.client.expire(key, ttl))


# Singleton instance
redis_client = RedisClient()
