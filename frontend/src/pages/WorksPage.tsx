import { useEffect, useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { worksApi } from '../api/worksApi';
import type { WorkResponse, CreateWorkRequest } from '../api/worksApi';
import { submissionsApi, STATUS_LABELS } from '../api/submissionsApi';
import type { SubmissionStatus } from '../api/submissionsApi';
import { reportsApi } from '../api/reportsApi';
import type { CommentResponse, ReportResponse, SubmissionResponse, StatusHistoryItem } from '../api/reportsApi';
import './Works.scss';

export function WorksPage() {
    const navigate = useNavigate();
    const [works, setWorks] = useState<WorkResponse[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');

    // Модалка
    const [selectedWork, setSelectedWork] = useState<WorkResponse | null>(null);
    const [submissionDetails, setSubmissionDetails] = useState<SubmissionResponse | null>(null);
    const [allSubmissions, setAllSubmissions] = useState<SubmissionResponse[]>([]);
    const [activeTab, setActiveTab] = useState<'details' | 'history'>('details');

    // Данные
    const [comments, setComments] = useState<CommentResponse[]>([]);
    const [reports, setReports] = useState<ReportResponse[]>([]);
    const [history, setHistory] = useState<StatusHistoryItem[]>([]);
    const [newComment, setNewComment] = useState('');

    // Форма создания/редактирования
    const [showForm, setShowForm] = useState(false);
    const [editingWorkId, setEditingWorkId] = useState<number | null>(null);
    const [formData, setFormData] = useState<CreateWorkRequest>({
        order_num: 1,
        title: '',
        description: '',
        deadline: '',
        group_name: 'ВПР42'
    });

    const [uploading, setUploading] = useState(false);
    const [uploadError, setUploadError] = useState('');
    const fileInputRef = useRef<HTMLInputElement>(null);

    const userStr = localStorage.getItem('user');
    const user = userStr ? JSON.parse(userStr) : null;
    const isTeacher = user?.role?.code === 'teacher';

    // 1. Перенесли loadWorks ВЫШЕ useEffect, чтобы не было ошибки "Access before declared"
    const loadWorks = async () => {
        try {
            const data = await worksApi.getWorks();
            setWorks(data.items);
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Неизвестная ошибка загрузки');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        const token = localStorage.getItem('token');
        if (!token) {
            navigate('/login');
            return;
        }


        const fetchWorks = async () => {
            await loadWorks();
        };

        fetchWorks();
    }, [navigate]);


    const openCreateForm = () => {
        setEditingWorkId(null);
        setFormData({ order_num: 1, title: '', description: '', deadline: '', group_name: 'ВПР42' });
        setShowForm(true);
    };

    const openEditForm = (work: WorkResponse) => {
        setEditingWorkId(work.id);
        const dateStr = new Date(work.deadline).toISOString().slice(0, 16);
        setFormData({
            order_num: work.order_num,
            title: work.title,
            description: work.description,
            deadline: dateStr,
            group_name: work.group_name
        });
        setShowForm(true);
    };

    const handleSubmitForm = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            const payload = {
                ...formData,
                deadline: new Date(formData.deadline).toISOString()
            };

            if (editingWorkId) {
                await worksApi.updateWork(editingWorkId, payload);
            } else {
                await worksApi.createWork(payload);
            }

            setShowForm(false);
            await loadWorks();
        } catch (err) {
            alert(`Ошибка сохранения: ${err instanceof Error ? err.message : 'Неизвестная ошибка'}`);
        }
    };

    const handleDeleteWork = async (workId: number) => {
        if (!confirm('Вы уверены, что хотите удалить эту лабораторную работу? (Это скроет ее из списка)')) return;
        try {
            await worksApi.deleteWork(workId);
            await loadWorks();
        } catch (err) {
            alert(`Ошибка удаления: ${err instanceof Error ? err.message : 'Неизвестная ошибка'}`);
        }
    };

    // --- ВЗЯТЬ В РАБОТУ (СТУДЕНТ) ---
    const handleTakeToWork = async (submissionId: number) => {
        try {
            await submissionsApi.updateStatus(submissionId, 'in_progress');
            await loadWorks();
        } catch (err) {
            alert(`Ошибка: ${err instanceof Error ? err.message : 'Неизвестная ошибка'}`);
        }
    };

    const loadSubmissionData = async (subId: number) => {
        try {
            const [commentsData, reportsData, historyData] = await Promise.all([
                reportsApi.getComments(subId),
                reportsApi.getReports(subId),
                reportsApi.getStatusHistory(subId)
            ]);
            setComments(commentsData);
            setReports(reportsData.items);
            setHistory(historyData.items);
        } catch (err) {
            console.error('Ошибка деталей', err);
        }
    };

    const openStudentModal = async (work: WorkResponse) => {
        setSelectedWork(work);
        setActiveTab('details');
        setUploadError('');
        if (work.student_submission) {
            const sub: SubmissionResponse = {
                id: work.student_submission.id,
                lab_work_id: work.id,
                lab_work_title: work.title,
                student_id: user.id,
                student_name: user.full_name,
                group_name: work.group_name,
                status: work.student_submission.status,
                file_name: null,
                file_size_bytes: null,
                submitted_at: work.student_submission.submitted_at,
                updated_at: ''
            };
            setSubmissionDetails(sub);
            await loadSubmissionData(sub.id);
        } else {
            // У студента нет карточки сдачи по этой работе: сбрасываем
            // данные предыдущей сдачи, иначе модалка показывает чужие детали.
            setSubmissionDetails(null);
            setReports([]);
            setComments([]);
            setHistory([]);
        }
    };

    const openTeacherModal = async (work: WorkResponse) => {
        setSelectedWork(work);
        setSubmissionDetails(null);
        try {
            const subs = await reportsApi.getAllSubmissions(work.id);
            setAllSubmissions(subs);
        } catch (err) {
            console.error(err);
        }
    };

    const selectStudentSubmission = async (sub: SubmissionResponse) => {
        setSubmissionDetails(sub);
        setActiveTab('details');
        await loadSubmissionData(sub.id);
    };

    const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
        if (!e.target.files || !e.target.files[0] || !submissionDetails) return;
        const file = e.target.files[0];
        if (file.size > 20 * 1024 * 1024) { setUploadError('Файл > 20 МБ'); return; }
        setUploading(true); setUploadError('');
        try {
            await reportsApi.uploadReport(submissionDetails.id, file);
            await loadWorks();
            if (isTeacher) {
                const subs = await reportsApi.getAllSubmissions(selectedWork!.id);
                setAllSubmissions(subs);
                const updatedSub = subs.find(s => s.id === submissionDetails.id);
                if (updatedSub) setSubmissionDetails(updatedSub);
            } else {
                const updatedWorks = await worksApi.getWorks();
                const updatedWork = updatedWorks.items.find(w => w.id === selectedWork?.id);
                if (updatedWork && updatedWork.student_submission) {
                    setSubmissionDetails({ ...submissionDetails, status: updatedWork.student_submission.status });
                }
            }
            await loadSubmissionData(submissionDetails.id);
        } catch (err) {
            setUploadError(err instanceof Error ? err.message : 'Ошибка загрузки');
        } finally {
            setUploading(false);
            if (fileInputRef.current) fileInputRef.current.value = '';
        }
    };

    const handleStatusChange = async (newStatus: SubmissionStatus, comment?: string) => {
        if (!submissionDetails) return;
        try {
            await submissionsApi.updateStatus(submissionDetails.id, newStatus, comment);
            await loadWorks();
            setSubmissionDetails({ ...submissionDetails, status: newStatus });
            await loadSubmissionData(submissionDetails.id);
            if (isTeacher) {
                const subs = await reportsApi.getAllSubmissions(selectedWork!.id);
                setAllSubmissions(subs);
            }
        } catch (err) {
            alert(err instanceof Error ? err.message : 'Ошибка смены статуса');
        }
    };

    const handleAddComment = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!newComment.trim() || !submissionDetails) return;
        try {
            await reportsApi.addComment(submissionDetails.id, newComment);
            setNewComment('');
            await loadSubmissionData(submissionDetails.id);
        } catch (err) {
            alert(err instanceof Error ? err.message : 'Ошибка добавления комментария');
        }
    };

    const handleDownload = async (versionId?: number) => {
        if (!submissionDetails) return;
        try {
            const { download_url } = await reportsApi.getDownloadUrl(submissionDetails.id, versionId);
            window.open(download_url, '_blank');
        } catch (err) {
            alert(err instanceof Error ? err.message : 'Ошибка скачивания');
        }
    };

    if (loading) return <div className="loading">Загрузка...</div>;
    // 2. Добавили вывод ошибки, чтобы линтер не ругался на неиспользуемую переменную
    if (error) return <div className="error-message" style={{ margin: 40, textAlign: 'center' }}>Ошибка: {error}</div>;

    return (
        <div className="works-container">
            <div className="works-header">
                <div>
                    <h2>Лабораторные работы</h2>
                    <span className="user-role">{user?.full_name} ({isTeacher ? 'Преподаватель' : 'Студент'})</span>
                </div>
                <div style={{ display: 'flex', gap: '10px' }}>
                    <button onClick={() => navigate('/profile')} className="secondary">Профиль</button>
                    <button onClick={() => { localStorage.clear(); navigate('/login'); }} className="secondary">Выйти</button>
                </div>
            </div>

            {/* Панель управления для препода */}
            {isTeacher && (
                <div style={{ marginBottom: '20px' }}>
                    <button className="btn-action student" onClick={openCreateForm}>+ Создать работу</button>
                </div>
            )}

            {/* Форма (создание/редактирование) */}
            {showForm && isTeacher && (
                <div className="create-work-panel">
                    <h3>{editingWorkId ? 'Редактировать работу' : 'Новая лабораторная работа'}</h3>
                    <form onSubmit={handleSubmitForm}>
                        <input type="number" placeholder="Номер" value={formData.order_num} onChange={e => setFormData({...formData, order_num: Number(e.target.value)})} required />
                        <input type="text" placeholder="Название" value={formData.title} onChange={e => setFormData({...formData, title: e.target.value})} required />
                        <input type="text" placeholder="Описание" value={formData.description} onChange={e => setFormData({...formData, description: e.target.value})} required />
                        <input type="datetime-local" value={formData.deadline} onChange={e => setFormData({...formData, deadline: e.target.value})} required />
                        <div style={{ display: 'flex', gap: '10px', marginTop: '10px' }}>
                            <button type="submit" className="btn-action accept" style={{ flex: 1 }}>
                                {editingWorkId ? 'Сохранить' : 'Создать'}
                            </button>
                            <button type="button" className="btn-action rework" onClick={() => setShowForm(false)} style={{ flex: 1 }}>
                                Отмена
                            </button>
                        </div>
                    </form>
                </div>
            )}

            <div className="works-grid">
                {works.map(w => (
                    <div key={w.id} className="work-card">
                        <div className="work-card-header">
                            <h3>ЛР №{w.order_num}: {w.title}</h3>
                        </div>
                        <p>{w.description}</p>
                        <div className="work-footer">
                            <strong>До: {new Date(w.deadline).toLocaleDateString('ru-RU')}</strong>
                            {!isTeacher && w.student_submission && (
                                <span className="status-badge">{STATUS_LABELS[w.student_submission.status]}</span>
                            )}
                        </div>

                        <div style={{ marginTop: '12px', display: 'flex', gap: '8px', flexDirection: 'column' }}>
                            {!isTeacher && w.student_submission?.status === 'not_started' && (
                                <button className="btn-action student" style={{backgroundColor: '#8b5cf6'}} onClick={() => handleTakeToWork(w.student_submission!.id)}>
                                    Взять в работу
                                </button>
                            )}

                            {isTeacher ? (
                                <>
                                    <button className="btn-action student" onClick={() => openTeacherModal(w)}>Открыть ведомость</button>
                                    <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
                                        <button className="btn-action secondary" style={{ flex: 1, padding: '6px', fontSize: '12px', marginTop: 0 }} onClick={() => openEditForm(w)}>Изменить</button>
                                        <button className="btn-action rework" style={{ flex: 1, padding: '6px', fontSize: '12px', marginTop: 0 }} onClick={() => handleDeleteWork(w.id)}>Удалить</button>
                                    </div>
                                </>
                            ) : (
                                <button className="btn-action student" onClick={() => openStudentModal(w)}>Открыть карточку сдачи</button>
                            )}
                        </div>
                    </div>
                ))}
            </div>

            {/* --- МОДАЛЬНОЕ ОКНО --- */}
            {selectedWork && (
                <div className="modal-overlay" onClick={() => setSelectedWork(null)}>
                    <div className={`modal-content ${isTeacher ? 'teacher-modal' : ''}`} onClick={e => e.stopPropagation()}>
                        <div className="modal-header">
                            <h3>{selectedWork.title} {submissionDetails ? `— ${submissionDetails.student_name}` : ''}</h3>
                            <button className="close-btn" onClick={() => setSelectedWork(null)}>×</button>
                        </div>

                        <div className="modal-body split-view">
                            {isTeacher && (
                                <div className="students-list">
                                    {allSubmissions.length === 0 ? <p>Нет сдач</p> : allSubmissions.map(s => (
                                        <div key={s.id} className={`student-item ${submissionDetails?.id === s.id ? 'active' : ''}`} onClick={() => selectStudentSubmission(s)}>
                                            <div>{s.student_name}</div>
                                            <span className={`status-badge status-${s.status}`}>{STATUS_LABELS[s.status as SubmissionStatus] || s.status}</span>
                                        </div>
                                    ))}
                                </div>
                            )}

                            {(submissionDetails || !isTeacher) ? (
                                <div className="submission-details">
                                    {submissionDetails ? (
                                        <>
                                            <div className="tabs">
                                                <button className={activeTab === 'details' ? 'active' : ''} onClick={() => setActiveTab('details')}>Детали и Файлы</button>
                                                <button className={activeTab === 'history' ? 'active' : ''} onClick={() => setActiveTab('history')}>История статусов</button>
                                            </div>

                                            {activeTab === 'details' && (
                                                <>
                                                    <div className="submission-info">
                                                        <p><strong>Статус:</strong> {STATUS_LABELS[submissionDetails.status as SubmissionStatus]}</p>
                                                        {isTeacher && submissionDetails.status === 'submitted' && (
                                                            <div className="teacher-actions">
                                                                <button className="btn-action accept" onClick={() => handleStatusChange('accepted')}>Принять</button>
                                                                <button className="btn-action rework" onClick={() => {
                                                                    const comment = prompt('Введите комментарий (мин 5 символов):');
                                                                    if (comment && comment.trim().length >= 5) handleStatusChange('needs_work', comment);
                                                                    else alert('Комментарий слишком короткий');
                                                                }}>На доработку</button>
                                                            </div>
                                                        )}
                                                        {!isTeacher && (submissionDetails.status === 'in_progress' || submissionDetails.status === 'not_started' || submissionDetails.status === 'needs_work') && (
                                                            <div className="upload-section">
                                                                <input type="file" ref={fileInputRef} onChange={handleFileUpload} accept=".pdf,.docx,.zip" style={{ display: 'none' }} />
                                                                <button className="btn-action student" onClick={() => fileInputRef.current?.click()} disabled={uploading}>
                                                                    {uploading ? 'Загрузка...' : 'Загрузить файл'}
                                                                </button>
                                                                {uploadError && <span className="error-message">{uploadError}</span>}
                                                            </div>
                                                        )}
                                                    </div>

                                                    <div className="reports-section">
                                                        <h4>Файлы отчетов</h4>
                                                        {reports.length === 0 ? <p>Файлы не загружены</p> : reports.map(rep => (
                                                            <div key={rep.id} className="report-item">
                                                                <div>
                                                                    <strong>Версия {rep.version_number}</strong> ({rep.file_name})
                                                                    <small>{new Date(rep.uploaded_at).toLocaleString('ru-RU')}</small>
                                                                </div>
                                                                <button className="btn-action" onClick={() => handleDownload(rep.id)}>Скачать</button>
                                                            </div>
                                                        ))}
                                                    </div>

                                                    <div className="comments-section">
                                                        <h4>Комментарии</h4>
                                                        {comments.map(c => (
                                                            <div key={c.id} className="comment-item">
                                                                <strong>{c.author_name}:</strong> <p>{c.text}</p>
                                                            </div>
                                                        ))}
                                                        {isTeacher && (
                                                            <form onSubmit={handleAddComment} className="comment-form">
                                                                <textarea value={newComment} onChange={e => setNewComment(e.target.value)} placeholder="Оставьте комментарий..." required minLength={5} />
                                                                <button type="submit" className="btn-action accept">Отправить</button>
                                                            </form>
                                                        )}
                                                    </div>
                                                </>
                                            )}

                                            {activeTab === 'history' && (
                                                <div className="history-section">
                                                    {history.map(h => (
                                                        <div key={h.id} className="history-item">
                                                            <div><strong>{h.changed_by_name}</strong> сменил статус на <em>{STATUS_LABELS[h.to_status as SubmissionStatus]}</em></div>
                                                            <small>{new Date(h.created_at).toLocaleString('ru-RU')}</small>
                                                            {h.comment_text && <p className="history-comment">{h.comment_text}</p>}
                                                        </div>
                                                    ))}
                                                </div>
                                            )}
                                        </>
                                    ) : (
                                        <p style={{ textAlign: 'center', color: '#666' }}>{isTeacher ? 'Выберите студента из списка слева' : 'По этой работе у вас пока нет сдачи'}</p>
                                    )}
                                </div>
                            ) : null}
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}