/**
 * PKCE Utility
 * Генерация code_verifier и code_challenge для PKCE flow
 */

/**
 * Генерирует случайную строку для code_verifier
 */
function generateRandomString(length: number): string {
  const charset = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~';
  const randomValues = new Uint8Array(length);
  crypto.getRandomValues(randomValues);
  return Array.from(randomValues)
    .map(v => charset[v % charset.length])
    .join('');
}

/**
 * Создает SHA-256 hash и кодирует в base64url
 */
async function sha256(plain: string): Promise<string> {
  const encoder = new TextEncoder();
  const data = encoder.encode(plain);
  const hash = await crypto.subtle.digest('SHA-256', data);

  // Конвертируем в base64url
  return base64UrlEncode(hash);
}

/**
 * Кодирует ArrayBuffer в base64url формат
 */
function base64UrlEncode(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary)
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=/g, '');
}

/**
 * Генерирует PKCE параметры
 */
export async function generatePKCE(): Promise<{
  codeVerifier: string;
  codeChallenge: string;
}> {
  const codeVerifier = generateRandomString(128);
  const codeChallenge = await sha256(codeVerifier);

  return {
    codeVerifier,
    codeChallenge
  };
}

/**
 * Сохраняет code_verifier в sessionStorage
 */
export function saveCodeVerifier(codeVerifier: string): void {
  sessionStorage.setItem('pkce_code_verifier', codeVerifier);
}

/**
 * Получает code_verifier из sessionStorage
 */
export function getCodeVerifier(): string | null {
  return sessionStorage.getItem('pkce_code_verifier');
}

/**
 * Удаляет code_verifier из sessionStorage
 */
export function clearCodeVerifier(): void {
  sessionStorage.removeItem('pkce_code_verifier');
}

/**
 * Генерирует случайный state для защиты от CSRF
 */
export function generateState(): string {
  return generateRandomString(32);
}

/**
 * Сохраняет state в sessionStorage
 */
export function saveState(state: string): void {
  sessionStorage.setItem('oauth_state', state);
}

/**
 * Получает и проверяет state
 */
export function validateState(receivedState: string): boolean {
  const savedState = sessionStorage.getItem('oauth_state');
  sessionStorage.removeItem('oauth_state');
  return savedState === receivedState;
}
