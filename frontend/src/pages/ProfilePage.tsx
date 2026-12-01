import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { authApi } from '../api/authApi';
import type { UserResponse } from '../api/authApi';
import { telegramApi } from '../api/telegramApi';
import './Auth.scss'; // Или создай Profile.scss

export function ProfilePage() {
    const navigate = useNavigate();
    const [user, setUser] = useState<UserResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [linkLoading, setLinkLoading] = useState(false);

    useEffect(() => {
        const token = localStorage.getItem('token');
        if (!token) { navigate('/login'); return; }

        authApi.me()
            .then(data => setUser(data))
            .catch(err => {
                if (err.message.includes('401') || err.message.includes('Unauthorized')) {
                    localStorage.clear();
                    navigate('/login');
                } else {
                    setError(err.message);
                }
            })
            .finally(() => setLoading(false));
    }, [navigate]);

    const handleLinkTelegram = async () => {
        setLinkLoading(true);
        try {
            const { link_url } = await telegramApi.getLinkToken();
            // Открываем ссылку в новой вкладке, чтобы пользователь нажал /start в боте
            window.open(link_url, '_blank');
        } catch (err: any) {
            alert(`Ошибка: ${err.message}`);
        } finally {
            setLinkLoading(false);
        }
    };

    const handleUnlinkTelegram = async () => {
        if (!confirm('Вы уверены, что хотите отвязать Telegram?')) return;
        try {
            await telegramApi.unlink();
            // Обновляем данные профиля
            const updatedUser = await authApi.me();
            setUser(updatedUser);
        } catch (err: any) {
            alert(`Ошибка: ${err.message}`);
        }
    };

    if (loading) return <div style={{ padding: 40, textAlign: 'center' }}>Загрузка профиля...</div>;
    if (error) return <div style={{ padding: 40, textAlign: 'center', color: 'red' }}>{error}</div>;

    return (
        <div className="auth-container" style={{ maxWidth: 600 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
                <h2 style={{ margin: 0 }}>Профиль</h2>
                <button className="secondary" onClick={() => navigate('/works')}>На главную</button>
            </div>

            {user && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '15px' }}>
                    <p><strong>ФИО:</strong> {user.full_name || 'Не указано'}</p>
                    <p><strong>Email:</strong> {user.email}</p>
                    <p><strong>Роль:</strong> {user.role.code === 'teacher' ? 'Преподаватель' : 'Студент'}</p>
                    {user.group_name && <p><strong>Группа:</strong> {user.group_name}</p>}

                    <hr style={{ margin: '20px 0', border: 'none', borderTop: '1px solid var(--border-color)' }} />

                    <h3 style={{ marginBottom: '8px' }}>Telegram-уведомления</h3>
                    {user.is_telegram_linked ? (
                        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', background: '#f0fdf4', padding: '12px', borderRadius: '8px', border: '1px solid #bbf7d0' }}>
                            <span style={{ fontSize: '20px' }}>✅</span>
                            <div>
                                <strong style={{ display: 'block' }}>Telegram подключен</strong>
                                {user.telegram_username && <span style={{ fontSize: '13px', color: '#666' }}>@{user.telegram_username}</span>}
                            </div>
                            <button onClick={handleUnlinkTelegram} className="btn-action rework" style={{ marginLeft: 'auto', width: 'auto', marginTop: 0 }}>
                                Отвязать
                            </button>
                        </div>
                    ) : (
                        <div>
                            <p style={{ fontSize: '14px', color: 'var(--text-muted)', marginBottom: '10px' }}>
                                Привяжите Telegram, чтобы получать уведомления о проверке работ и новых комментариях.
                            </p>
                            <button onClick={handleLinkTelegram} disabled={linkLoading} className="btn-action student">
                                {linkLoading ? 'Генерация ссылки...' : 'Привязать Telegram'}
                            </button>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}