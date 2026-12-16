import React, { useEffect, useState } from 'react';
import { authService } from '../utils/authService';

const CallbackPage: React.FC = () => {
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const handleCallback = async () => {
      try {
        // Получаем параметры из URL
        const params = new URLSearchParams(window.location.search);
        const code = params.get('code');
        const state = params.get('state');
        const error = params.get('error');
        const errorDescription = params.get('error_description');

        // Проверяем на ошибки от Keycloak
        if (error) {
          setError(errorDescription || error);
          setLoading(false);
          return;
        }

        // Проверяем наличие code и state
        if (!code || !state) {
          setError('Missing authorization code or state');
          setLoading(false);
          return;
        }

        // Обмениваем code на сессию
        await authService.handleCallback(code, state);

        // Редиректим на главную страницу
        window.location.href = '/';
      } catch (err) {
        console.error('Callback error:', err);
        setError(err instanceof Error ? err.message : 'Authentication failed');
        setLoading(false);
      }
    };

    handleCallback();
  }, []);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
        <div className="text-xl">Completing authentication...</div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100">
        <div className="p-8 bg-white rounded-lg shadow-md max-w-md">
          <h1 className="text-2xl font-bold mb-4 text-red-600">Authentication Error</h1>
          <p className="text-gray-700 mb-4">{error}</p>
          <button
            onClick={() => window.location.href = '/'}
            className="px-4 py-2 bg-blue-500 text-white rounded hover:bg-blue-600"
          >
            Go to Home
          </button>
        </div>
      </div>
    );
  }

  return null;
};

export default CallbackPage;
