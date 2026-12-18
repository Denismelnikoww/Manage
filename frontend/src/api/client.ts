const BASE_URL = 'http://localhost:8000/api/v1';

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const token = localStorage.getItem('token');

    const headers = {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
    };

    const response = await fetch(`${BASE_URL}${path}`, { ...options, headers });

    if (!response.ok) {
        // Ошибки приходят в двух форматах: {detail} (старые эндпоинты)
        // и {code, message, details} (новые). Поддерживаем оба.
        const errorData = await response.json().catch(() => ({}));
        const rawMessage = errorData.detail ?? errorData.message;
        const message = typeof rawMessage === 'string' && rawMessage
            ? rawMessage
            : `Ошибка: ${response.status}`;

        // Просроченный или невалидный токен: сбрасываем сессию и уводим на вход
        if (response.status === 401) {
            const pathname = window.location.pathname;
            if (!pathname.startsWith('/login') && !pathname.startsWith('/register')) {
                localStorage.removeItem('token');
                localStorage.removeItem('user');
                window.location.href = '/login';
            }
        }

        throw new Error(message);
    }

    if (response.status === 204) return undefined as T;
    return response.json();
}
