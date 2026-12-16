from fastapi import Request, HTTPException, status, Depends
from typing import Dict, Any
from app.session_manager import session_manager


async def get_current_session(request: Request) -> Dict[str, Any]:
    """
    FastAPI Dependency для получения текущей сессии.
    Проверяет наличие валидной сессии.

    Args:
        request: FastAPI Request

    Returns:
        Данные сессии

    Raises:
        HTTPException 401: Если сессия не найдена или невалидна
    """
    session_data = session_manager.get_session(request)

    if not session_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated"
        )

    return session_data


async def get_current_user(
    session_data: Dict[str, Any] = Depends(get_current_session)
) -> Dict[str, Any]:
    """
    FastAPI Dependency для получения информации о текущем пользователе.

    Args:
        session_data: Данные сессии

    Returns:
        User info
    """
    return session_data.get("user_info", {})


async def get_access_token(
    request: Request,
    session_data: Dict[str, Any] = Depends(get_current_session)
) -> str:
    """
    FastAPI Dependency для получения валидного access_token.
    Автоматически обновляет токен если он истек.

    Args:
        request: FastAPI Request
        session_data: Данные сессии

    Returns:
        Валидный access_token

    Raises:
        HTTPException 401: Если не удалось получить валидный токен
    """
    # Проверяем и при необходимости обновляем access_token
    access_token = await session_manager.ensure_valid_access_token(session_data)

    # Обновляем сессию в Redis если токен был обновлен
    session_id = request.cookies.get(session_manager.COOKIE_NAME)
    if session_id:
        from app.redis_client import redis_client
        from app.config import settings
        redis_client.update_session(session_id, session_data, settings.session_max_age)

    return access_token
