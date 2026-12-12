from fastapi import APIRouter, Request, Response, HTTPException, status, Depends
from pydantic import BaseModel
from typing import Dict, Any
from app.keycloak_client import keycloak_client
from app.session_manager import session_manager
from app.dependencies import get_current_session, get_current_user, get_access_token


router = APIRouter(prefix="/auth", tags=["Authentication"])


class TokenExchangeRequest(BaseModel):
    """
    Запрос на обмен authorization code на сессию.
    """
    code: str
    code_verifier: str  # PKCE
    redirect_uri: str


class SessionResponse(BaseModel):
    """
    Ответ с информацией о сессии.
    """
    session_id: str
    user_info: Dict[str, Any]


@router.post("/callback", response_model=SessionResponse)
async def auth_callback(
    request: TokenExchangeRequest,
    response: Response
):
    """
    Callback endpoint для PKCE flow.

    1. Получает authorization code и code_verifier от фронтенда
    2. Обменивает их на access и refresh токены в Keycloak (с PKCE проверкой)
    3. Получает информацию о пользователе
    4. Создает сессию и возвращает HTTP-only Secure cookie

    Args:
        request: Authorization code, code_verifier и redirect_uri
        response: FastAPI Response для установки cookie

    Returns:
        SessionResponse с session_id и user_info

    Raises:
        HTTPException 400: Если код невалиден
    """
    try:
        # Обмениваем code на токены (PKCE)
        tokens = await keycloak_client.exchange_code_for_tokens(
            code=request.code,
            code_verifier=request.code_verifier,
            redirect_uri=request.redirect_uri
        )

        access_token = tokens["access_token"]
        refresh_token = tokens["refresh_token"]

        # Получаем информацию о пользователе
        user_info = await keycloak_client.get_user_info(access_token)

        # Создаем сессию
        session_id = session_manager.create_session(
            response=response,
            access_token=access_token,
            refresh_token=refresh_token,
            user_info=user_info
        )

        return SessionResponse(
            session_id=session_id,
            user_info=user_info
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to exchange code for tokens: {str(e)}"
        )


@router.get("/session")
async def get_session_info(
    request: Request,
    response: Response,
    session_data: Dict[str, Any] = Depends(get_current_session)
):
    """
    Получает информацию о текущей сессии.
    Выполняет ротацию session ID для защиты от session fixation attack.

    Args:
        request: FastAPI Request
        response: FastAPI Response
        session_data: Данные сессии (через dependency)

    Returns:
        User info и новый session_id
    """
    # Ротация session ID
    new_session_id = session_manager.rotate_session(request, response, session_data)

    return {
        "session_id": new_session_id,
        "user_info": session_data.get("user_info", {})
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    session_data: Dict[str, Any] = Depends(get_current_session)
):
    """
    Logout: удаляет сессию и инвалидирует refresh token в Keycloak.

    Args:
        request: FastAPI Request
        response: FastAPI Response
        session_data: Данные сессии

    Returns:
        Success message
    """
    refresh_token = session_data.get("refresh_token")

    # Logout в Keycloak
    if refresh_token:
        try:
            await keycloak_client.logout(refresh_token)
        except Exception:
            pass  # Игнорируем ошибки logout в Keycloak

    # Удаляем сессию
    session_manager.delete_session(request, response)

    return {"message": "Logged out successfully"}


@router.get("/me")
async def get_current_user_info(
    user_info: Dict[str, Any] = Depends(get_current_user)
):
    """
    Получает информацию о текущем пользователе.

    Args:
        user_info: Информация о пользователе (через dependency)

    Returns:
        User info
    """
    return user_info


@router.get("/token")
async def get_valid_token(
    access_token: str = Depends(get_access_token)
):
    """
    Получает валидный access_token для использования другими сервисами.
    Автоматически обновляет токен если он истек.

    Этот endpoint используется API сервисом для получения токена
    для авторизации запросов к защищенным ресурсам.

    Args:
        access_token: Валидный access_token (через dependency)

    Returns:
        Access token
    """
    return {"access_token": access_token}


@router.get("/health")
async def health_check():
    """
    Health check endpoint.
    """
    return {"status": "healthy"}
