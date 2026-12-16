import { generatePKCE, saveCodeVerifier, getCodeVerifier, clearCodeVerifier, generateState, saveState, validateState } from './pkce';

const AUTH_SERVICE_URL = process.env.REACT_APP_AUTH_URL || 'http://localhost:8000';
const KEYCLOAK_URL = process.env.REACT_APP_KEYCLOAK_URL || 'http://localhost:8080';
const KEYCLOAK_REALM = process.env.REACT_APP_KEYCLOAK_REALM || 'reports-realm';
const KEYCLOAK_CLIENT_ID = process.env.REACT_APP_KEYCLOAK_CLIENT_ID || 'reports-frontend';
const REDIRECT_URI = `${window.location.origin}/callback`;

export interface UserInfo {
  sub: string;
  email?: string;
  name?: string;
  preferred_username?: string;
}

export interface SessionInfo {
  session_id: string;
  user_info: UserInfo;
}

class AuthService {
  /**
   * Инициирует PKCE authorization flow
   */
  async initiateLogin(): Promise<void> {
    // Генерируем PKCE параметры
    const { codeVerifier, codeChallenge } = await generatePKCE();

    // Сохраняем code_verifier для последующего использования
    saveCodeVerifier(codeVerifier);

    // Генерируем state для защиты от CSRF
    const state = generateState();
    saveState(state);

    // Формируем URL для authorization endpoint
    const authUrl = new URL(
      `${KEYCLOAK_URL}/realms/${KEYCLOAK_REALM}/protocol/openid-connect/auth`
    );

    authUrl.searchParams.set('client_id', KEYCLOAK_CLIENT_ID);
    authUrl.searchParams.set('redirect_uri', REDIRECT_URI);
    authUrl.searchParams.set('response_type', 'code');
    authUrl.searchParams.set('scope', 'openid profile email');
    authUrl.searchParams.set('code_challenge', codeChallenge);
    authUrl.searchParams.set('code_challenge_method', 'S256');
    authUrl.searchParams.set('state', state);

    // Редиректим на Keycloak
    window.location.href = authUrl.toString();
  }

  /**
   * Обрабатывает callback с authorization code
   */
  async handleCallback(code: string, state: string): Promise<SessionInfo> {
    // Проверяем state
    if (!validateState(state)) {
      throw new Error('Invalid state parameter');
    }

    // Получаем code_verifier
    const codeVerifier = getCodeVerifier();
    if (!codeVerifier) {
      throw new Error('Code verifier not found');
    }

    // Очищаем code_verifier
    clearCodeVerifier();

    // Отправляем code и code_verifier на bionicpro-auth
    const response = await fetch(`${AUTH_SERVICE_URL}/auth/callback`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      credentials: 'include', // Важно! Для получения cookie
      body: JSON.stringify({
        code,
        code_verifier: codeVerifier,
        redirect_uri: REDIRECT_URI
      })
    });

    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || 'Failed to authenticate');
    }

    return await response.json();
  }

  /**
   * Получает информацию о текущей сессии
   */
  async getSession(): Promise<SessionInfo | null> {
    try {
      const response = await fetch(`${AUTH_SERVICE_URL}/auth/session`, {
        credentials: 'include' // Отправляем cookie
      });

      if (!response.ok) {
        if (response.status === 401) {
          return null; // Не авторизован
        }
        throw new Error('Failed to get session');
      }

      return await response.json();
    } catch (error) {
      console.error('Error getting session:', error);
      return null;
    }
  }

  /**
   * Получает информацию о текущем пользователе
   */
  async getCurrentUser(): Promise<UserInfo | null> {
    try {
      const response = await fetch(`${AUTH_SERVICE_URL}/auth/me`, {
        credentials: 'include'
      });

      if (!response.ok) {
        return null;
      }

      return await response.json();
    } catch (error) {
      console.error('Error getting user info:', error);
      return null;
    }
  }

  /**
   * Logout
   */
  async logout(): Promise<void> {
    try {
      await fetch(`${AUTH_SERVICE_URL}/auth/logout`, {
        method: 'POST',
        credentials: 'include'
      });
    } catch (error) {
      console.error('Error during logout:', error);
    }
  }

  /**
   * Проверяет, авторизован ли пользователь
   */
  async isAuthenticated(): Promise<boolean> {
    const session = await this.getSession();
    return session !== null;
  }
}

export const authService = new AuthService();
